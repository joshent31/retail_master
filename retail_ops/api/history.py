"""Bill history for the POS: sales, credit notes, reorder, reprint and return.

The History tab lists the branch's submitted bills with the customer name,
mobile number and the products bought on each bill. From a bill the cashier
can reprint it or start a return, using the same return flow as the "Return"
link on the current bill.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from retail_ops.utils import accessible_branch_names, assert_branch_access, get_branch

DOC_TYPE_FILTERS = {
	"All": None,
	"Sales": "i.is_return = 0",
	"Returns": "i.is_return = 1",
}


@frappe.whitelist()
def list_bills(branch=None, warehouse=None, query=None, doc_type="All", limit=50):
	"""Recent bills of the user's branches, newest first.

	``query`` matches the bill number, customer name, customer mobile or a
	product name on the bill. ``doc_type`` is ``All``, ``Sales`` or ``Returns``.
	"""
	if frappe.session.user == "Guest":
		frappe.throw(_("Please sign in to use the POS"), frappe.PermissionError)

	allowed = accessible_branch_names()
	if not allowed:
		return {"bills": []}

	branches = allowed
	if branch:
		assert_branch_access(branch)
		branches = [branch]

	query = (query or "").strip()
	doc_type = (doc_type or "All").strip()
	if doc_type not in DOC_TYPE_FILTERS:
		doc_type = "All"
	limit = max(1, min(cint(limit) or 50, 100))

	conditions = ["i.docstatus = 1", "i.branch in %(branches)s"]
	params = {"branches": branches, "limit": limit}
	if warehouse:
		conditions.append("i.warehouse = %(warehouse)s")
		params["warehouse"] = warehouse
	if DOC_TYPE_FILTERS[doc_type]:
		conditions.append(DOC_TYPE_FILTERS[doc_type])
	if query:
		params["like"] = "%" + query + "%"
		conditions.append(
			"(i.name like %(like)s"
			" or coalesce(i.customer_name, '') like %(like)s"
			" or coalesce(i.customer_mobile, '') like %(like)s"
			" or exists (select 1 from `tabRetail Invoice Item` x"
			" where x.parent = i.name and x.item_name like %(like)s))"
		)

	rows = frappe.db.sql(
		"""
		select
			i.name,
			i.is_return,
			i.return_against,
			i.customer_name,
			i.customer_mobile,
			i.branch,
			i.warehouse,
			i.posting_datetime,
			i.grand_total,
			i.paid_amount,
			i.status,
			coalesce((
				select sum(it.qty) from `tabRetail Invoice Item` it
				where it.parent = i.name
			), 0) as sold_qty,
			coalesce((
				select -sum(r.qty) from `tabRetail Invoice Item` r
				inner join `tabRetail Invoice` cn on cn.name = r.parent
				where cn.return_against = i.name and cn.docstatus = 1
			), 0) as returned_qty
		from `tabRetail Invoice` i
		where {conditions}
		order by i.posting_datetime desc, i.creation desc
		limit %(limit)s
		""".format(
			conditions=" and ".join(conditions)
		),
		params,
		as_dict=True,
	)

	names = [row.name for row in rows]
	items_by_bill = {}
	payments_by_bill = {}
	reminded_bills = set()
	if names:
		for comment in frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": "Retail Invoice",
				"reference_name": ["in", names],
				"comment_type": "Info",
				"content": ["like", "Reorder reminder sent%"],
			},
			fields=["reference_name"],
		):
			reminded_bills.add(comment.reference_name)
	if names:
		for item in frappe.get_all(
			"Retail Invoice Item",
			filters={"parent": ["in", names], "parenttype": "Retail Invoice"},
			fields=["parent", "product", "item_code", "item_name", "qty", "rate", "amount", "total_amount"],
			order_by="idx asc",
		):
			items_by_bill.setdefault(item.parent, []).append(
				{
					"product": item.product,
					"item_code": item.item_code,
					"item_name": item.item_name,
					"qty": flt(item.qty),
					"rate": flt(item.rate),
					"amount": flt(item.amount),
					"total_amount": flt(item.total_amount),
				}
			)
		for payment in frappe.get_all(
			"Retail Invoice Payment",
			filters={"parent": ["in", names], "parenttype": "Retail Invoice"},
			fields=["parent", "mode", "amount"],
		):
			payments_by_bill.setdefault(payment.parent, []).append(
				{"mode": payment.mode, "amount": flt(payment.amount)}
			)

	bills = []
	for row in rows:
		is_return = cint(row.is_return)
		returned = flt(row.returned_qty)
		remaining = flt(row.sold_qty) - returned if not is_return else 0
		modes = payments_by_bill.get(row.name, [])
		mode = ""
		if len(modes) == 1:
			mode = modes[0]["mode"]
		elif modes:
			mode = "Split"
		bills.append(
			{
				"name": row.name,
				"is_return": is_return,
				"return_against": row.return_against or "",
				"customer_name": row.customer_name or "",
				"customer_mobile": row.customer_mobile or "",
				"branch": row.branch,
				"warehouse": row.warehouse,
				"posting_datetime": str(row.posting_datetime or ""),
				"grand_total": flt(row.grand_total),
				"paid_amount": flt(row.paid_amount),
				"status": row.status,
				"payment_mode": mode,
				"items": items_by_bill.get(row.name, []),
				"can_return": bool(not is_return and remaining > 0.0005),
				"partly_returned": bool(not is_return and returned > 0.0005),
				"reminded": bool(row.name in reminded_bills),
			}
		)
	return {"bills": bills}


@frappe.whitelist()
def get_bill(invoice):
	"""Full bill data for a reprint (items, payments, customer and store)."""
	if frappe.session.user == "Guest":
		frappe.throw(_("Please sign in to use the POS"), frappe.PermissionError)
	if not invoice:
		frappe.throw(_("Bill number is required"), frappe.ValidationError)
	if not frappe.db.exists("Retail Invoice", invoice):
		frappe.throw(_("Invoice {0} not found").format(invoice), frappe.DoesNotExistError)

	doc = frappe.get_doc("Retail Invoice", invoice)
	if not frappe.has_permission("Retail Invoice", "read", doc):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	assert_branch_access(doc.branch)

	branch = get_branch(doc.branch)
	branch_row = frappe.db.get_value(
		"Retail Branch", doc.branch, ["address_line", "phone"], as_dict=True
	) or frappe._dict()

	return {
		"invoice": doc.name,
		"branch": doc.branch,
		"branch_name": branch.get("branch_name") or doc.branch,
		"branch_code": branch.get("branch_code") or "",
		"warehouse": doc.warehouse,
		"address": branch_row.get("address_line") or "",
		"phone": branch_row.get("phone") or "",
		"gstin": branch.get("gstin") or "",
		"receipt_footer": branch.get("receipt_footer") or "",
		"currency": branch.get("currency") or "INR",
		"customer_name": doc.customer_name or "",
		"customer_mobile": doc.customer_mobile or "",
		"customer_gstin": doc.customer_gstin or "",
		"posting_datetime": str(doc.posting_datetime or ""),
		"is_return": cint(doc.is_return),
		"return_against": doc.return_against or "",
		"items": [
			{
				"product": row.product,
				"item_code": row.item_code,
				"item_name": row.item_name,
				"qty": flt(row.qty),
				"rate": flt(row.rate),
				"amount": flt(row.amount),
				"total_amount": flt(row.total_amount),
			}
			for row in doc.items
		],
		"payments": [{"mode": row.mode, "amount": flt(row.amount)} for row in doc.payments],
		"net_total": flt(doc.net_total),
		"discount_total": flt(doc.discount_total),
		"tax_total": flt(doc.tax_total),
		"grand_total": flt(doc.grand_total),
		"paid_amount": flt(doc.paid_amount),
		"change_amount": flt(doc.change_amount),
		"status": doc.status,
		"cashier": frappe.db.get_value("User", doc.owner, "full_name") or doc.owner,
		"cashier_user": doc.owner,
	}
