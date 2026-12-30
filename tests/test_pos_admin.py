"""Server contract smoke tests, using an explicit Frappe stub (no database).
Run: python -m unittest discover -s tests -p 'test_pos_admin.py'
"""
import importlib.util
import json
from pathlib import Path
from types import ModuleType, SimpleNamespace
import sys
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]


class PermissionDenied(Exception):
    pass


class ValidationError(Exception):
    pass


class Field(SimpleNamespace):
    def __getattr__(self, key):
        return None


class Doc:
    def __init__(self, doctype, name=None):
        self.doctype = doctype
        self.name = name
        self.docstatus = 0
        self.modified = "2026-12-30 10:00:00"
        self.values = {}
        self.events = []

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value):
        self.values[key] = value

    def append(self, key, values):
        child = Doc("child")
        self.values.setdefault(key, []).append(child)
        return child

    def is_new(self):
        return not self.name

    def check_permission(self, action):
        self.events.append(action)

    def insert(self):
        self.events.append("insert")
        self.name = "NEW-1"

    def save(self):
        self.events.append("save")

    def submit(self):
        self.events.append("submit")
        self.docstatus = 1

    def cancel(self):
        self.events.append("cancel")
        self.docstatus = 2


class TestAdmin(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType("frappe")
        self.frappe._ = lambda x: x
        self.frappe.PermissionError = PermissionDenied
        self.frappe.throw = lambda message, kind=ValidationError: (_ for _ in ()).throw(kind(message))
        self.frappe.session = SimpleNamespace(user="Administrator")
        self.frappe.whitelist = lambda **kwargs: lambda fn: fn
        self.frappe.has_permission = Mock(return_value=True)
        self.frappe.new_doc = Mock(side_effect=lambda doctype: Doc(doctype))
        self.frappe.get_doc = Mock(side_effect=lambda doctype, name: Doc(doctype, name))
        self.frappe.get_list = Mock(return_value=[])
        self.frappe.get_meta = self.meta
        self.frappe.db = SimpleNamespace(exists=lambda *a: True)
        utils = ModuleType("frappe.utils")
        utils.cint = lambda value: int(value or 0)
        retail_utils = ModuleType("retail_ops.utils")
        retail_utils.is_retail_admin = Mock(return_value=True)
        self.role_check = retail_utils.is_retail_admin
        self.modules = patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils, "retail_ops.utils": retail_utils})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        spec = importlib.util.spec_from_file_location("pos_admin_under_test", ROOT / "retail_ops/api/admin.py")
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)

    def meta(self, doctype):
        name = doctype.lower().replace(" ", "_")
        path = ROOT / "retail_ops/retail_ops/doctype" / name / (name + ".json")
        data = json.loads(path.read_text())
        fields = [Field(**d) for d in data["fields"]]
        return SimpleNamespace(fields=fields, istable=data.get("istable", 0), is_submittable=data.get("is_submittable", 0))

    def test_cashiers_and_guests_cannot_use_any_management_entrypoint(self):
        for user in ("Guest", "cashier@example.com"):
            self.frappe.session.user = user
            self.role_check.return_value = False
            for method, args in [
                ("get_workspace", ()), ("list_records", ("products",)), ("get_record", ("purchases",)),
                ("save_record", ("products", {})), ("document_action", ("purchases", "PR-1", "time", "submit")),
                ("link_choices", ("Retail Product",)), ("get_reports", ()), ("run_report", ("Retail Sales Summary",))
            ]:
                with self.subTest(user=user, method=method), self.assertRaises(PermissionDenied):
                    getattr(self.api, method)(*args)
        self.frappe.get_list.assert_not_called()
        self.frappe.new_doc.assert_not_called()

    def test_permission_and_allowlist_are_required_even_for_admin(self):
        with self.assertRaises(PermissionDenied):
            self.api.list_records("User")
        with self.assertRaises(PermissionDenied):
            self.api.save_record("stock", {"qty": 500})
        self.frappe.has_permission.return_value = False
        with self.assertRaises(PermissionDenied):
            self.api.save_record("products", {"product_name": "Item"})

    def test_purchase_creation_uses_document_insert_and_validates_child_fields(self):
        purchase = Doc("Retail Purchase Receipt")
        self.frappe.new_doc.return_value = purchase
        self.frappe.new_doc.side_effect = None
        values = {"supplier": "Vendor", "branch": "Store", "warehouse": "Warehouse", "receipt_date": "2026-12-30",
                  "items": [{"product": "SKU-1", "qty": 3, "rate": 50}]}
        result = self.api.save_record("purchases", values)
        self.assertEqual(purchase.events, ["insert"])
        self.assertEqual(result["name"], "NEW-1")
        self.assertEqual(purchase.values["items"][0].values["qty"], 3)
        self.assertEqual(result["docstatus"], 0)
        for invalid in [{"docstatus": 1}, {"total_amount": 100}, {"items": [{"product": "SKU-1", "amount": 500}]}]:
            with self.assertRaises(PermissionDenied):
                self.api.save_record("purchases", invalid)

    def test_submit_and_cancel_call_normal_document_lifecycle(self):
        doc = Doc("Retail Purchase Receipt", "PR-1")
        self.frappe.get_doc.side_effect = None
        self.frappe.get_doc.return_value = doc
        result = self.api.document_action("purchases", doc.name, doc.modified, "submit")
        self.assertEqual(result["docstatus"], 1)
        self.assertEqual(doc.events, ["submit", "submit"])
        with self.assertRaises(ValidationError):
            self.api.save_record("purchases", {}, name=doc.name, modified=doc.modified)
        result = self.api.document_action("purchases", doc.name, doc.modified, "cancel")
        self.assertEqual(result["docstatus"], 2)
        with self.assertRaises(ValidationError):
            self.api.document_action("purchases", doc.name, "stale", "cancel")

    def test_computed_fields_are_not_editable_and_product_fields_are_available(self):
        fields = {f["name"]: f for f in self.api._fields("Retail Purchase Receipt")}
        self.assertTrue(fields["total_amount"]["readonly"])
        children = {f["name"]: f for f in fields["items"]["fields"]}
        self.assertTrue(children["amount"]["readonly"])
        self.assertFalse(children["rate"]["readonly"])
        product = {f["name"]: f for f in self.api._fields("Retail Product")}
        self.assertIn("product_name", product)
        self.assertIn("image", product)


if __name__ == "__main__":
    unittest.main()
