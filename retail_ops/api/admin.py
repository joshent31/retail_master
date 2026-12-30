"""Online-only Retail POS administration. Every endpoint is role and permission gated.

Use normal Frappe documents, not direct database writes, for all mutations.
The explicit resource allowlist prevents this API from becoming a generic Desk proxy.
"""
import frappe
from frappe import _
from frappe.utils import cint

from retail_ops.utils import is_retail_admin

# key: (doctype, display label, category, useful list fields, editable)
RESOURCES = {
    "products": ("Retail Product", "Products", "Catalog", ("product_name", "item_code", "rate", "is_active"), True),
    "suppliers": ("Retail Supplier", "Suppliers", "Purchasing", ("supplier_name", "mobile", "is_active"), True),
    "purchases": ("Retail Purchase Receipt", "Purchase receipts", "Purchasing", ("receipt_date", "supplier", "branch", "total_amount"), True),
    "purchase_returns": ("Retail Purchase Return", "Purchase returns", "Purchasing", ("return_date", "supplier", "branch", "total_amount"), True),
    "supplier_payments": ("Retail Supplier Payment", "Supplier payments", "Purchasing", ("payment_date", "supplier", "amount", "mode"), True),
    "stock": ("Retail Stock Balance", "Stock balances", "Inventory", ("product", "warehouse", "qty"), False),
    "batches": ("Retail Stock Batch", "Stock batches", "Inventory", ("product", "warehouse", "batch_no", "expiry_date", "qty"), False),
    "transfers": ("Retail Stock Transfer", "Stock transfers", "Inventory", ("transfer_date", "from_warehouse", "to_warehouse", "total_qty"), True),
    "adjustments": ("Retail Stock Adjustment", "Stock adjustments", "Inventory", ("posting_datetime", "branch", "reason", "total_qty"), True),
    "customers": ("Retail Customer", "Customers", "Catalog", ("customer_name", "mobile", "loyalty_points", "is_active"), True),
    "offers": ("Retail Offer", "Offers", "Catalog", ("title", "apply_on", "value", "enabled"), True),
    "branches": ("Retail Branch", "Branches", "Setup", ("branch_name", "branch_code", "is_active"), True),
    "warehouses": ("Retail Warehouse", "Warehouses", "Setup", ("warehouse_name", "branch", "is_active"), True),
    "receipts": ("Retail Customer Receipt", "Customer receipts", "Sales", ("posting_datetime", "customer", "amount", "mode"), True),
    "invoices": ("Retail Invoice", "Invoices", "Sales", ("posting_datetime", "customer_name", "grand_total", "status"), False),
    "sessions": ("Retail Day Session", "Day sessions", "Sales", ("session_date", "branch", "warehouse", "status"), False),
    "logs": ("Retail Sync Log", "Sync logs", "Setup", ("user", "branch", "direction", "status"), False),
    "whatsapp": ("Retail WhatsApp Settings", "WhatsApp settings", "Setup", (), True),
}
FIELD_TYPES = {"Data", "Small Text", "Long Text", "Text", "Int", "Float", "Currency", "Percent",
               "Check", "Select", "Date", "Datetime", "Link", "Attach Image", "Table"}
LINK_TARGETS = {r[0] for r in RESOURCES.values()} | {"User"}
PAGE_SIZE = 30


def _require_admin():
    if frappe.session.user == "Guest" or not is_retail_admin():
        frappe.throw(_("Only a Retail Admin can access POS administration"), frappe.PermissionError)


def _resource(resource, action="read"):
    _require_admin()
    if resource not in RESOURCES:
        frappe.throw(_("Unknown retail resource"), frappe.PermissionError)
    entry = RESOURCES[resource]
    if not frappe.has_permission(entry[0], action):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    if action != "read" and (not entry[4] or (resource == "whatsapp" and action not in {"write"})):
        frappe.throw(_("This resource is managed by its original workflow"), frappe.PermissionError)
    return entry


def _fields(doctype, depth=0):
    fields = []
    for field in frappe.get_meta(doctype).fields:
        if field.fieldtype not in FIELD_TYPES or field.hidden or cint(field.permlevel):
            continue
        if field.fieldtype == "Table" and (depth or not frappe.get_meta(field.options).istable):
            continue
        if field.fieldtype == "Link" and field.options not in LINK_TARGETS:
            continue
        row = {"name": field.fieldname, "label": field.label or field.fieldname,
               "translated_label": _(field.label or field.fieldname),
               "type": field.fieldtype, "required": bool(field.reqd),
               "readonly": bool(field.read_only or field.set_only_once),
               "once": bool(field.set_only_once and not field.read_only),
               "options": field.options or ""}
        if field.fieldtype == "Table":
            row["fields"] = _fields(field.options, depth + 1)
        fields.append(row)
    return fields


def _project(doc, fields):
    result = {}
    for field in fields:
        value = doc.get(field["name"])
        if field["type"] == "Table":
            value = [_project(child, field["fields"]) for child in value or []]
        result[field["name"]] = value
    return result


def _capabilities(entry, doc=None):
    doctype = entry[0]
    status = cint(doc.docstatus) if doc else 0
    submittable = bool(frappe.get_meta(doctype).is_submittable)
    editable = entry[4] and status == 0
    def allowed(action):
        return bool(frappe.has_permission(doctype, action, doc=doc)) if doc else bool(frappe.has_permission(doctype, action))
    return {"create": entry[4] and allowed("create"), "write": editable and allowed("write"),
            "submit": bool(doc and not doc.is_new() and editable and submittable and allowed("submit")),
            "cancel": bool(doc and entry[4] and submittable and status == 1 and allowed("cancel")),
            "delete": bool(doc and not doc.is_new() and editable and allowed("delete")),
            "submittable": submittable}


def _settings_record(doc, entry):
    # The WhatsApp access token is deliberately not read or written by this portal.
    record = _record(doc, entry)
    record["name"] = entry[0]
    record["can"].update({"create": False, "delete": False, "submit": False, "cancel": False})
    return record


def _record(doc, entry):
    fields = _fields(entry[0])
    return {"name": None if doc.is_new() else doc.name, "modified": str(doc.modified or ""),
            "docstatus": cint(doc.docstatus), "fields": fields, "values": _project(doc, fields),
            "can": _capabilities(entry, doc)}


@frappe.whitelist()
def get_workspace():
    _require_admin()
    return [{"key": key, "label": entry[1], "group": entry[2], "can": _capabilities(entry)}
            for key, entry in RESOURCES.items() if frappe.has_permission(entry[0], "read")]


@frappe.whitelist()
def list_records(resource, query="", start=0):
    entry = _resource(resource)
    if resource == "whatsapp":
        frappe.throw(_("Open settings directly"), frappe.PermissionError)
    fields = ["name", "modified", "docstatus", *entry[3]]
    query = str(query or "")[:100].strip()
    or_filters = []
    if query:
        or_filters.append(["name", "like", "%" + query + "%"])
        meta = frappe.get_meta(entry[0])
        for field in entry[3]:
            if meta.get_field(field).fieldtype in {"Data", "Link", "Select"}:
                or_filters.append([field, "like", "%" + query + "%"])
    rows = frappe.get_list(entry[0], fields=fields, or_filters=or_filters,
                          order_by="modified desc, name desc", start=max(0, cint(start)),
                          page_length=PAGE_SIZE + 1)
    definitions = {field["name"]: field for field in _fields(entry[0])}
    return {"rows": rows[:PAGE_SIZE], "more": len(rows) > PAGE_SIZE, "page_size": PAGE_SIZE,
            "columns": [{"name": "name", "label": "ID"}] +
                       [{"name": key, "label": definitions.get(key, {}).get("label", key)}
                        for key in entry[3]], "can": _capabilities(entry)}


@frappe.whitelist()
def get_record(resource, name=None):
    if resource == "whatsapp":
        entry = _resource(resource)
        doc = frappe.get_single(entry[0])
        doc.check_permission("read")
        return _settings_record(doc, entry)
    entry = _resource(resource, "read" if name else "create")
    doc = frappe.get_doc(entry[0], name) if name else frappe.new_doc(entry[0])
    if name:
        doc.check_permission("read")
    return _record(doc, entry)


def _assign(doc, fields, values, creating=False):
    if not isinstance(values, dict):
        frappe.throw(_("Invalid form data"))
    allowed = {f["name"]: f for f in fields if not f["readonly"] or (creating and f["once"])}
    # Ignore no extra keys: reject injection of docstatus, owner, flags, or computed values.
    if set(values) - set(allowed):
        frappe.throw(_("Form contains a field that cannot be changed"), frappe.PermissionError)
    for key, value in values.items():
        field = allowed[key]
        if field["type"] == "Table":
            if not isinstance(value, list) or len(value) > 500:
                frappe.throw(_("Invalid item rows"))
            doc.set(key, [])
            for data in value:
                child = doc.append(key, {})
                _assign(child, field["fields"], data, creating=True)
        else:
            if isinstance(value, (dict, list)):
                frappe.throw(_("Invalid form data"))
            doc.set(key, value)


def _unchanged(doc, modified):
    if str(doc.modified) != str(modified or ""):
        frappe.throw(_("This record changed. Reopen it before saving."))


@frappe.whitelist(methods=["POST"])
def save_record(resource, values, name=None, modified=None):
    entry = _resource(resource, "write" if name else "create")
    if isinstance(values, str):
        values = frappe.parse_json(values)
    if resource == "whatsapp":
        doc = frappe.get_single(entry[0])
        doc.check_permission("write")
        _assign(doc, _fields(entry[0]), values)
        doc.save()
        return _settings_record(doc, entry)
    doc = frappe.get_doc(entry[0], name) if name else frappe.new_doc(entry[0])
    if name:
        doc.check_permission("write")
        _unchanged(doc, modified)
        if cint(doc.docstatus) != 0:
            frappe.throw(_("Only draft records can be edited"))
    _assign(doc, _fields(entry[0]), values, creating=not name)
    if name:
        doc.save()
    else:
        doc.insert()
    return _record(doc, entry)


@frappe.whitelist(methods=["POST"])
def document_action(resource, name, modified, action):
    if action not in {"submit", "cancel", "delete"}:
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    entry = _resource(resource, action)
    doc = frappe.get_doc(entry[0], name)
    doc.check_permission(action)
    _unchanged(doc, modified)
    if not _capabilities(entry, doc).get(action):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    if action == "delete":
        frappe.delete_doc(entry[0], name)
        return {"deleted": True}
    if action == "submit":
        doc.submit()
    else:
        doc.cancel()
    return _record(doc, entry)


@frappe.whitelist()
def link_choices(doctype, query=""):
    _require_admin()
    if doctype not in LINK_TARGETS or not frappe.has_permission(doctype, "read"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    meta = frappe.get_meta(doctype)
    title = meta.title_field
    fields = ["name"]
    if title and title != "name" and meta.has_field(title) and not cint(meta.get_field(title).permlevel):
        fields.append(title)
    query = str(query or "")[:100].strip()
    or_filters = [[field, "like", "%" + query + "%"] for field in fields] if query else []
    rows = frappe.get_list(doctype, fields=fields, or_filters=or_filters, order_by="name asc", page_length=30)
    return [{"value": row.name, "label": row.get(title) or row.name} for row in rows]

REPORTS = {
    "Retail Sales Summary": ("Sales summary", ("from_date", "to_date", "branch", "warehouse")),
    "Retail Item Sales": ("Item sales", ("from_date", "to_date", "branch", "category")),
    "Retail Tax Summary": ("Tax summary", ("from_date", "to_date", "branch", "group_by")),
    "Retail Shift Reconciliation": ("Shift reconciliation", ("from_date", "to_date", "branch", "status", "only_variance")),
    "Retail Credit Outstanding": ("Credit outstanding", ("as_on", "branch", "min_days")),
    "Retail Supplier Payables": ("Supplier payables", ("branch", "supplier", "only_outstanding")),
    "Retail Stock On Hand": ("Stock on hand", ("branch", "warehouse", "category", "only_available")),
    "Retail Batch Stock": ("Batch stock", ("branch", "warehouse", "product", "batch_no", "expiry_within_days", "hide_zero")),
}


def _permitted_report(name):
    if name not in REPORTS:
        return False
    report = frappe.get_doc("Report", name)
    roles = {row.role for row in report.roles}
    return not report.disabled and bool(frappe.has_permission(report.ref_doctype, "report")) and (
        not roles or frappe.session.user == "Administrator" or bool(roles & set(frappe.get_roles()))
    )


@frappe.whitelist()
def get_reports():
    _require_admin()
    return [{"name": name, "label": label, "filters": filters} for name, (label, filters) in REPORTS.items()
            if frappe.db.exists("Report", name) and _permitted_report(name)]


@frappe.whitelist()
def run_report(name, filters=None):
    _require_admin()
    if not _permitted_report(name):
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    from frappe.desk.query_report import run
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
    if not isinstance(filters, dict) or set(filters) - set(REPORTS[name][1]):
        frappe.throw(_("Invalid report filters"))
    return run(report_name=name, filters=filters, ignore_prepared_report=True)
