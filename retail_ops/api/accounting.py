"""Small branch-scoped retail accounting reports and paid expenses.

No shadow ERP ledger: submitted operational documents are the source of truth.
Input GST is recorded tax, NOT eligible/claimed credit. No statutory filing.
"""
from datetime import timedelta
import re

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from retail_ops.utils import assert_branch_access, is_retail_admin, user_branches

MAX_ROWS = 10000
MODES = ("Cash", "Bank", "UPI", "Card")


def can_access_accounting():
    return frappe.session.user != "Guest" and (
        is_retail_admin() or "Retail Accountant" in frappe.get_roles()
    )


def _require():
    if not can_access_accounting():
        frappe.throw(_("Only Retail Admins and Retail Accountants can use accounting"), frappe.PermissionError)


def _branch(branch):
    _require()
    assert_branch_access(branch)
    data = frappe.db.get_value("Retail Branch", branch, ["name", "branch_name", "gstin", "currency"], as_dict=True)
    if not data:
        frappe.throw(_("Branch not found"))
    return data


def _period(branch, from_date, to_date):
    data = _branch(branch)
    first, last = getdate(from_date), getdate(to_date)
    if not from_date or not to_date or last < first or (last - first).days > 365:
        frappe.throw(_("Choose a valid period of up to 366 days"))
    return data, {"branch": branch, "start": first, "end": last + timedelta(days=1)}


def _rows(query, args):
    # Every report has an explicit branch predicate and a bounded result. Refuse
    # oversize periods rather than silently truncating a filing workpaper.
    rows = frappe.db.sql(query + f" limit {MAX_ROWS + 1}", args, as_dict=True)
    if len(rows) > MAX_ROWS:
        frappe.throw(_("Too many records. Choose a shorter reporting period."))
    return rows


@frappe.whitelist()
def get_access():
    _require()
    allowed = user_branches()
    filters = {} if allowed is None else {"name": ["in", allowed or [""]]}
    branches = frappe.get_all("Retail Branch", filters=filters,
                             fields=["name", "branch_name", "gstin", "currency"], order_by="branch_name asc")
    return {"branches": branches, "can_expense": bool(frappe.has_permission("Retail Expense", "create")),
            "can_cancel_expense": bool(frappe.has_permission("Retail Expense", "cancel"))}


def sales_register(args):
    return _rows("""
        select i.name as document, date(i.posting_datetime) as date, i.branch,
            i.customer_name as party, i.customer_gstin as gstin, i.place_of_supply,
            case when i.is_return = 1 then 'Credit note' else 'Sale' end as document_type,
            i.return_against, it.item_code, it.item_name, it.hsn_code, it.uom, it.qty,
            it.tax_rate, it.amount as net, it.cgst_amount as cgst,
            it.sgst_amount as sgst, it.igst_amount as igst, it.tax_amount as gst,
            it.total_amount as total
        from `tabRetail Invoice` i
        inner join `tabRetail Invoice Item` it on it.parent = i.name and it.parenttype = 'Retail Invoice'
        where i.docstatus = 1 and i.branch = %(branch)s
          and i.posting_datetime >= %(start)s and i.posting_datetime < %(end)s
        order by i.posting_datetime, i.name, it.idx
    """, args)


def purchase_register(args):
    # Supplier invoice/credit note date defines the document period; use the
    # stock date for legacy records with no supplier-document date.
    return _rows("""
        select * from (
            select p.name as document, coalesce(p.supplier_invoice_date, p.receipt_date) as date,
                p.receipt_date as stock_date, p.branch, p.supplier as party, p.supplier_gstin as gstin,
                p.buyer_gstin, p.supplier_invoice_no as supplier_document, p.supplier_invoice_date as supplier_date,
                'Purchase' as document_type, '' as return_against,
                coalesce(nullif(p.gst_treatment,''),'Not recorded') as gst_treatment,
                it.item_code, it.item_name, it.hsn_code, it.uom, it.qty,
                coalesce(it.gst_rate,0) as tax_rate, it.amount as net, coalesce(it.cgst_amount,0) as cgst,
                coalesce(it.sgst_amount,0) as sgst, coalesce(it.igst_amount,0) as igst,
                coalesce(it.gst_amount,0) as gst, it.amount + coalesce(it.gst_amount,0) as total, it.idx
            from `tabRetail Purchase Receipt` p
            inner join `tabRetail Purchase Receipt Item` it on it.parent = p.name and it.parenttype = 'Retail Purchase Receipt'
            where p.docstatus = 1 and p.branch = %(branch)s
              and coalesce(p.supplier_invoice_date,p.receipt_date) >= %(start)s
              and coalesce(p.supplier_invoice_date,p.receipt_date) < %(end)s
            union all
            select p.name, coalesce(p.supplier_credit_note_date,p.return_date), p.return_date,
                p.branch, p.supplier, p.supplier_gstin, p.buyer_gstin, p.supplier_credit_note_no,
                p.supplier_credit_note_date, 'Purchase return', p.against_receipt,
                coalesce(nullif(p.gst_treatment,''),'Not recorded'),
                it.item_code, it.item_name, it.hsn_code, it.uom, -it.qty,
                coalesce(it.gst_rate,0), -it.amount, -coalesce(it.cgst_amount,0),
                -coalesce(it.sgst_amount,0), -coalesce(it.igst_amount,0),
                -coalesce(it.gst_amount,0), -(it.amount+coalesce(it.gst_amount,0)), it.idx
            from `tabRetail Purchase Return` p
            inner join `tabRetail Purchase Return Item` it on it.parent = p.name and it.parenttype = 'Retail Purchase Return'
            where p.docstatus = 1 and p.branch = %(branch)s
              and coalesce(p.supplier_credit_note_date,p.return_date) >= %(start)s
              and coalesce(p.supplier_credit_note_date,p.return_date) < %(end)s
        ) purchases order by date, document, idx
    """, args)


def money_register(args):
    # One change row per bill, negative returns, exclude credit/loyalty/adjustments.
    # Due collection is the receipt itself, not the invoice's collected_amount.
    return _rows("""
        select * from (
            select date(i.posting_datetime) as date, i.name as document,
                case when i.is_return=1 then 'Sales refund' else 'Sales payment' end as category,
                p.mode, i.customer_name as party, p.reference_no, p.amount as amount
            from `tabRetail Invoice` i
            inner join `tabRetail Invoice Payment` p on p.parent=i.name and p.parenttype='Retail Invoice'
            where i.docstatus=1 and i.branch=%(branch)s and i.posting_datetime >= %(start)s and i.posting_datetime < %(end)s
              and p.mode in ('Cash','Bank','Card','UPI')
            union all
            select date(i.posting_datetime), i.name, 'Change given', 'Cash', i.customer_name, '', -i.change_amount
            from `tabRetail Invoice` i
            where i.docstatus=1 and i.branch=%(branch)s and i.posting_datetime >= %(start)s and i.posting_datetime < %(end)s
              and i.change_amount > 0
            union all
            select date(r.posting_datetime), r.name, 'Customer collection', r.mode, r.customer_name, r.reference_no, r.amount
            from `tabRetail Customer Receipt` r
            where r.docstatus=1 and r.branch=%(branch)s and r.posting_datetime >= %(start)s and r.posting_datetime < %(end)s
              and r.mode in ('Cash','Bank','Card','UPI')
            union all
            select p.payment_date, p.name, 'Supplier payment', p.mode, p.supplier, p.reference_no, -p.amount
            from `tabRetail Supplier Payment` p
            where p.docstatus=1 and p.branch=%(branch)s and p.payment_date >= %(start)s and p.payment_date < %(end)s
              and p.mode in ('Cash','Bank','Card','UPI')
            union all
            select e.expense_date, e.name, 'Expense', e.mode, e.payee, e.reference_no, -e.amount
            from `tabRetail Expense` e
            where e.docstatus=1 and e.branch=%(branch)s and e.expense_date >= %(start)s and e.expense_date < %(end)s
        ) movements order by date, document, category
    """, args)


def expense_register(args):
    return _rows("""
        select name as document, expense_date as date, category, payee, amount, mode, reference_no, remarks
        from `tabRetail Expense` where docstatus=1 and branch=%(branch)s
          and expense_date >= %(start)s and expense_date < %(end)s
        order by expense_date, name
    """, args)


def money_totals(rows):
    totals = {mode: {"in": 0.0, "out": 0.0, "net": 0.0} for mode in MODES}
    for row in rows:
        mode, amount = row["mode"], flt(row["amount"])
        if mode not in totals:
            continue
        totals[mode]["in"] += max(amount, 0)
        totals[mode]["out"] += max(-amount, 0)
    for bucket in totals.values():
        bucket["in"] = flt(bucket["in"], 2)
        bucket["out"] = flt(bucket["out"], 2)
        bucket["net"] = flt(bucket["in"]-bucket["out"], 2)
    return totals


def tax_summary(sales, purchases):
    """HSN + rate (never collapse distinct HSNs sharing a rate)."""
    grouped = {}
    for kind, rows in (("Sales", sales), ("Purchases", purchases)):
        for row in rows:
            # Unknown legacy GST treatment remains visible and separate.
            treatment = row.get("gst_treatment") or "Sales"
            key = (kind, treatment, row.get("hsn_code") or "", flt(row.get("tax_rate")))
            bucket = grouped.setdefault(key, {"register": kind, "gst_treatment": treatment,
                                      "hsn_code": key[2], "tax_rate": key[3],
                                      **{f: 0.0 for f in ("net","cgst","sgst","igst","gst","total")}})
            for field in ("net","cgst","sgst","igst","gst","total"):
                bucket[field] += flt(row.get(field))
    for bucket in grouped.values():
        for key in ("net","cgst","sgst","igst","gst","total"):
            bucket[key] = flt(bucket[key], 2)
    return sorted(grouped.values(), key=lambda row: (row["register"], row["gst_treatment"], row["hsn_code"], row["tax_rate"]))


def totals(rows):
    return {field: flt(sum(flt(row.get(field)) for row in rows), 2)
            for field in ("net", "cgst", "sgst", "igst", "gst", "total")}


@frappe.whitelist()
def get_period(branch, from_date, to_date):
    branch_data, args = _period(branch, from_date, to_date)
    sales, purchases = sales_register(args), purchase_register(args)
    movements, expenses = money_register(args), expense_register(args)
    unresolved = len({row["document"] for row in purchases if row["gst_treatment"] == "Not recorded"})
    missing_hsn = len({row["document"] for row in sales + purchases if not row.get("hsn_code")})
    return {
        "branch": branch_data, "sales": sales, "purchases": purchases, "money": movements, "expenses": expenses,
        "tax": tax_summary(sales, purchases), "sales_totals": totals(sales), "purchase_totals": totals(purchases),
        "money_totals": money_totals(movements), "expense_total": flt(sum(flt(row.get("amount")) for row in expenses),2),
        "unrecorded_purchase_documents": unresolved, "missing_hsn_documents": missing_hsn,
    }


@frappe.whitelist(methods=["POST"])
def add_expense(branch, expense_date, category, payee, amount, mode, request_id, reference_no=None, remarks=None):
    _branch(branch)
    if not frappe.has_permission("Retail Expense", "create") or not frappe.has_permission("Retail Expense", "submit"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(request_id or "")):
        frappe.throw(_("Invalid expense request ID"))
    existing = frappe.db.get_value("Retail Expense", {"request_id": request_id}, ["name", "branch", "docstatus", "expense_date", "category", "payee", "amount", "mode", "reference_no", "remarks"], as_dict=True)
    if existing:
        if (existing.branch != branch or existing.docstatus != 1
            or getdate(existing.expense_date) != getdate(expense_date)
            or existing.category != category or existing.payee != str(payee or "").strip()
            or flt(existing.amount,2) != flt(amount,2) or existing.mode != mode
            or (existing.reference_no or "") != (reference_no or "")
            or (existing.remarks or "") != (remarks or "")):
            frappe.throw(_("Expense request already used. Refresh the report."))
        return {"name": existing.name}
    doc = frappe.get_doc({"doctype":"Retail Expense", "branch":branch, "expense_date":expense_date,
                          "category":category, "payee":payee, "amount":amount, "mode":mode,
                          "reference_no":reference_no, "remarks":remarks, "request_id":request_id})
    doc.insert()
    doc.submit()
    return {"name":doc.name}


@frappe.whitelist(methods=["POST"])
def cancel_expense(name):
    _require()
    doc = frappe.get_doc("Retail Expense", name)
    _branch(doc.branch)
    doc.check_permission("cancel")
    if doc.docstatus != 1:
        frappe.throw(_("Only a submitted expense can be cancelled"))
    doc.cancel()
    return {"name":doc.name}
