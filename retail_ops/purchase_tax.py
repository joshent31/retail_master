"""Calculate purchase GST from the supplier document, not the retail selling rate.

Legacy receipts remain gross equal to their old net cost until intentionally
recorded with tax. The result is a purchase register, never an ITC claim.
"""
import re
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

import frappe
from frappe import _
from frappe.utils import flt, getdate

from retail_ops.utils import get_branch

TREATMENTS = ("Not recorded", "No GST", "CGST + SGST", "IGST")
GSTIN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")


def _money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def line_tax(net, rate, treatment):
    """Return rounded total tax and split; keep the split exactly additive."""
    try:
        net = _money(net)
        rate = Decimal(str(rate or 0))
        if not net.is_finite() or not rate.is_finite() or net < 0 or rate < 0 or rate > 100:
            raise ValueError
    except (ValueError, InvalidOperation):
        frappe.throw(_("Invalid purchase amount or GST rate"))
    if treatment not in TREATMENTS:
        frappe.throw(_("Invalid purchase GST treatment"))
    if treatment in ("Not recorded", "No GST"):
        if rate:
            frappe.throw(_("Select a GST treatment before entering a purchase GST rate"))
        return (Decimal(0),) * 3
    tax = _money(net * rate / 100)
    if treatment == "IGST":
        return Decimal(0), Decimal(0), tax
    cgst = _money(tax / 2)
    return cgst, tax - cgst, Decimal(0)


def calculate_purchase_tax(doc, is_return=False):
    treatment = doc.gst_treatment or "Not recorded"
    if treatment not in TREATMENTS:
        frappe.throw(_("Invalid purchase GST treatment"))
    doc.gst_treatment = treatment
    doc.supplier_gstin = (doc.supplier_gstin or "").strip().upper() or None
    doc.buyer_gstin = (get_branch(doc.branch).get("gstin") or "").strip().upper() or None
    gst_invoice = treatment in ("CGST + SGST", "IGST")
    number_field = "supplier_credit_note_no" if is_return else "supplier_invoice_no"
    date_field = "supplier_credit_note_date" if is_return else "supplier_invoice_date"
    if gst_invoice:
        if not GSTIN.fullmatch(doc.supplier_gstin or "") or not GSTIN.fullmatch(doc.buyer_gstin or ""):
            frappe.throw(_("Enter valid supplier and branch GSTINs before recording purchase GST"))
        number = str(doc.get(number_field) or "").strip()
        if not number or not doc.get(date_field):
            frappe.throw(_("Enter the supplier invoice or credit note number and date"))
        doc.set(number_field, number)
        # Duplicate supplier records inside the same GST registration are unsafe.
        # Compare the supplier document within its financial year, across branches.
        date = getdate(doc.get(date_field))
        start_year = date.year if date.month >= 4 else date.year - 1
        duplicate = frappe.db.exists(doc.doctype, {
            number_field: number, "supplier_gstin": doc.supplier_gstin,
            "buyer_gstin": doc.buyer_gstin, date_field: ["between", [f"{start_year}-04-01", f"{start_year+1}-03-31"]],
            "docstatus": ["!=", 2], "name": ["!=", doc.name or ""],
        })
        if duplicate:
            frappe.throw(_("A supplier document with this number already exists for this GSTIN and financial year"))
        if is_return and not doc.against_receipt:
            frappe.throw(_("Link the original purchase receipt before recording a GST credit note"))
    if is_return and doc.against_receipt:
        original = frappe.get_doc("Retail Purchase Receipt", doc.against_receipt)
        original_treatment = original.get("gst_treatment") or "Not recorded"
        if flt(original.get("gst_total")) > 0 and not gst_invoice:
            frappe.throw(_("Record the supplier GST credit note for a taxed purchase return before submitting"))
        if gst_invoice:
            if (original_treatment != treatment or original.supplier_gstin != doc.supplier_gstin
                or original.buyer_gstin != doc.buyer_gstin):
                frappe.throw(_("GST credit note treatment must match the original receipt"))
            original_items = {item.product: item for item in original.items}
            for row in doc.items:
                item = original_items.get(row.product)
                if not item or flt(row.gst_rate) != flt(item.gst_rate):
                    frappe.throw(_("Purchase return GST rate must match the original receipt"))
                row.hsn_code = item.hsn_code
    net = cgst = sgst = igst = Decimal(0)
    for row in doc.items:
        row.hsn_code = (row.hsn_code or "").strip()
        # Snapshot HSN at receiving time. Rate always comes from the supplier invoice.
        if not row.hsn_code:
            row.hsn_code = frappe.db.get_value("Retail Product", row.product, "hsn_code") or ""
        amount = _money(row.amount)
        c, s, i = line_tax(amount, row.gst_rate, treatment)
        row.cgst_amount, row.sgst_amount, row.igst_amount = float(c), float(s), float(i)
        row.gst_amount = float(c+s+i)
        row.total_amount = float(amount+c+s+i)
        net += amount; cgst += c; sgst += s; igst += i
    doc.taxable_total = float(net)
    doc.cgst_total, doc.sgst_total, doc.igst_total = float(cgst), float(sgst), float(igst)
    doc.gst_total = float(cgst+sgst+igst)
    doc.total_amount = float(net+cgst+sgst+igst)
