"""Lightweight server contract tests. No Frappe database is needed."""
import importlib.util
import sys
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class NotAllowed(Exception):
    pass


class Validation(Exception):
    pass


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestAccounting(unittest.TestCase):
    def setUp(self):
        frappe = ModuleType("frappe")
        frappe._ = lambda x: x
        frappe.throw = lambda text, kind=Validation: (_ for _ in ()).throw(kind(text))
        frappe.PermissionError = NotAllowed
        frappe.ValidationError = Validation
        frappe.whitelist = lambda **kwargs: lambda fn: fn
        frappe.session = SimpleNamespace(user="accountant")
        frappe.get_roles = Mock(return_value=["Retail Accountant"])
        frappe.has_permission = Mock(return_value=True)
        frappe.db = SimpleNamespace(get_value=Mock(),sql=Mock(return_value=[]),exists=Mock(return_value=None))
        frappe.get_all = Mock(return_value=[])
        frappe.get_doc = Mock()
        self.frappe = frappe
        utils=ModuleType("frappe.utils")
        utils.flt = lambda value, precision=None: round(float(value or 0),precision) if precision is not None else float(value or 0)
        utils.getdate = lambda value=None: date.fromisoformat(str(value)) if value else date(2026,12,30)
        utils.nowdate=lambda: "2026-12-30"
        utils.add_days=lambda value, days: value + timedelta(days=days)
        utils.cint=lambda value: int(value or 0)
        retail=ModuleType("retail_ops.utils")
        retail.is_retail_admin=Mock(return_value=False)
        retail.user_branches=Mock(return_value=["B1"])
        retail.assert_branch_access=Mock(side_effect=lambda branch: None if branch=="B1" else (_ for _ in ()).throw(NotAllowed()))
        retail.get_branch=Mock(return_value={"gstin":"29ABCDE1234F1Z5"})
        retail.report_branch_filter=lambda filters:[filters["branch"]]
        modules=patch.dict(sys.modules,{"frappe":frappe,"frappe.utils":utils,"retail_ops.utils":retail})
        modules.start();self.addCleanup(modules.stop)
        self.accounting=load_module("accounting_under_test","retail_ops/api/accounting.py")
        self.tax=load_module("purchase_tax_under_test","retail_ops/purchase_tax.py")
        self.gstr=load_module("gstr1_under_test","retail_ops/gstr1.py")
        self.frappe.db.get_value.return_value=SimpleNamespace(name="B1",branch_name="Shop",gstin="29ABCDE1234F1Z5",currency="INR")

    def test_cashier_guest_denied_and_accountant_branch_restricted(self):
        for user,roles in [("Guest",[]),("cashier",["Retail Cashier"]),("manager",["Retail Manager"])]:
            self.frappe.session.user=user;self.frappe.get_roles.return_value=roles
            with self.assertRaises(NotAllowed):self.accounting.get_access()
            with self.assertRaises(NotAllowed):self.accounting.get_period("B1","2026-12-01","2026-12-31")
            with self.assertRaises(NotAllowed):self.accounting.add_expense("B1","2026-12-01","Other","Shop",100,"Cash","00000000-0000-4000-8000-000000000001")
            with self.assertRaises(NotAllowed):self.accounting.cancel_expense("EXP-1")
        self.frappe.session.user="accountant";self.frappe.get_roles.return_value=["Retail Accountant"]
        with self.assertRaises(NotAllowed):self.accounting.get_period("B2","2026-12-01","2026-12-31")
        self.frappe.db.sql.assert_not_called()

    def test_purchase_tax_uses_entered_rate_and_additive_split(self):
        self.assertEqual(tuple(map(float,self.tax.line_tax(10000,18,"CGST + SGST"))),(900,900,0))
        self.assertEqual(tuple(map(float,self.tax.line_tax(10000,18,"IGST"))),(0,0,1800))
        odd=self.tax.line_tax(0.05,18,"CGST + SGST")
        self.assertEqual(float(sum(odd)),0.01)
        self.assertEqual(tuple(map(float,self.tax.line_tax(100,0,"Not recorded"))),(0,0,0))
        for rate,treatment in [(18,"Not recorded"),(-1,"IGST"),(101,"IGST"),(18,"wrong")]:
            with self.assertRaises(Validation):self.tax.line_tax(100,rate,treatment)

    def test_money_movements_exclude_non_money_and_net_refunds(self):
        movements=[{"mode":"Cash","amount":100},{"mode":"Cash","amount":-20},
                   {"mode":"Cash","amount":-10},{"mode":"UPI","amount":200},
                   {"mode":"Credit","amount":400},{"mode":"Loyalty","amount":100}]
        t=self.accounting.money_totals(movements)
        self.assertEqual(t["Cash"],{"in":100.0,"out":30.0,"net":70.0})
        self.assertEqual(t["UPI"]["net"],200.0)
        self.assertNotIn("Credit",t)

    def test_tax_summary_keeps_hsn_distinct_and_returns_negative(self):
        rows=[{"hsn_code":"1001","tax_rate":5,"net":100,"gst":5,"total":105},
              {"hsn_code":"1002","tax_rate":5,"net":200,"gst":10,"total":210},
              {"hsn_code":"1001","tax_rate":5,"net":-20,"gst":-1,"total":-21}]
        buckets=self.accounting.tax_summary(rows,[])
        self.assertEqual(len(buckets),2)
        self.assertEqual(buckets[0]["net"],80)
        self.assertEqual(buckets[0]["gst"],4)
        self.assertEqual(self.accounting.totals(rows)["total"],294)
        legacy=self.accounting.tax_summary([], [{"gst_treatment":"Not recorded","net":100}])[0]
        self.assertEqual(legacy["gst_treatment"],"Not recorded")

    def test_legacy_gstr1_draft_requires_branch_and_keeps_hsn_distinct(self):
        with self.assertRaises(Validation):
            self.gstr.build_gstr1("2026-12-01","2026-12-31")
        common = dict(name="RI-1",posting_datetime=date(2026,12,1),customer_gstin="",customer_name="Walk in",
                      grand_total=315,place_of_supply="29",is_return=0,tax_rate=5,qty=1,igst_amount=0)
        rows=[SimpleNamespace(**common,hsn_code="1001",amount=100,tax_amount=5,cgst_amount=2.5,sgst_amount=2.5),
              SimpleNamespace(**common,hsn_code="1002",amount=200,tax_amount=10,cgst_amount=5,sgst_amount=5)]
        self.gstr._invoice_rows=Mock(return_value=rows)
        self.gstr._gstin=Mock(return_value="29ABCDE1234F1Z5")
        draft=self.gstr.build_gstr1("2026-12-01","2026-12-31","B1")
        self.assertEqual([row["hsn_sc"] for row in draft["hsn"]["data"]],["1001","1002"])
        self.assertEqual(draft["b2cs"][0]["txval"],300)

    def test_period_is_bounded_and_queries_scope_submitted_records(self):
        with self.assertRaises(Validation):self.accounting.get_period("B1","2025-01-01","2026-12-31")
        result=self.accounting.get_period("B1","2026-12-01","2026-12-31")
        self.assertEqual(result["sales_totals"]["total"],0)
        for call in self.frappe.db.sql.call_args_list:
            sql,args=call.args
            self.assertIn("docstatus",sql);self.assertIn("%(branch)s",sql)
            self.assertEqual(args["branch"],"B1")
            self.assertEqual(args["end"],date(2027,1,1))

    def test_expense_is_submitted_through_document_and_request_is_idempotent(self):
        doc=Mock(name="expense");doc.name="EXP-1"
        self.frappe.get_doc.return_value=doc
        self.frappe.db.get_value.side_effect=[SimpleNamespace(name="B1"),None]
        args=("B1","2026-12-01","Other","Shop",100,"Cash","00000000-0000-4000-8000-000000000001")
        self.assertEqual(self.accounting.add_expense(*args)["name"],"EXP-1")
        doc.insert.assert_called_once();doc.submit.assert_called_once()
        self.frappe.db.get_value.side_effect=[SimpleNamespace(name="B1"),SimpleNamespace(name="EXP-1",branch="B1",docstatus=1,expense_date="2026-12-01",category="Other",payee="Shop",amount=100,mode="Cash",reference_no="",remarks="")]
        self.assertEqual(self.accounting.add_expense(*args)["name"],"EXP-1")
        doc.insert.assert_called_once()


if __name__=="__main__":unittest.main()
