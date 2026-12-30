"""Send a "buy the same again" reminder one month after a bill.

A daily scheduled job picks submitted sales bills that are one month old.
When the customer gave a mobile number, did not return the whole bill and
did not buy again since, the store sends one WhatsApp message with the
items from that bill. The sent marker is an Info comment on the invoice,
so no extra table or field is needed.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, now_datetime

from retail_ops import whatsapp
from retail_ops.utils import get_branch

REMINDER_DAYS = 30
# If the scheduler did not run on the exact day, still send within this window.
CATCH_UP_DAYS = 7
MARKER = "Reorder reminder sent"


def _setting(settings, field, default=None):
	value = settings.get(field)
	return default if value is None or value == "" else value


def _reminder_days(settings):
	return max(1, cint(_setting(settings, "reorder_days", REMINDER_DAYS)) or REMINDER_DAYS)


def items_text(doc):
	"""Short item list for the message, e.g. "Rice Ponni x 2, Turmeric x 1"."""
	parts = []
	for row in doc.items:
		qty = abs(flt(row.qty))
		if not qty:
			continue
		name = row.item_name or row.product
		parts.append("{0} x {1:g}".format(name, qty))
	return ", ".join(parts)[:900]


def reminder_body(doc, items):
	branch = get_branch(doc.branch)
	store = branch.get("branch_name") or doc.branch
	name = doc.customer_name or _("Customer")
	date = str(doc.posting_datetime or "")[:10]
	return _(
		"Hello {0}, thank you for shopping at {1}. You bought on {2}: {3}. "
		"Would you like to order the same again? Reply here or visit us."
	).format(name, store, date, items)


def already_reminded(invoice):
	return bool(
		frappe.db.exists(
			"Comment",
			{
				"reference_doctype": "Retail Invoice",
				"reference_name": invoice,
				"comment_type": "Info",
				"content": ["like", MARKER + "%"],
			},
		)
	)


def mark_reminded(doc):
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Info",
			"reference_doctype": "Retail Invoice",
			"reference_name": doc.name,
			"content": "{0} on {1}".format(MARKER, now_datetime()),
		}
	).insert(ignore_permissions=True)


def _fully_returned(doc):
	sold = sum(abs(flt(row.qty)) for row in doc.items)
	if sold <= 0:
		return False
	rows = frappe.db.sql(
		"""
		select coalesce(-sum(r.qty), 0)
		from `tabRetail Invoice Item` r
		inner join `tabRetail Invoice` cn on cn.name = r.parent
		where cn.return_against = %s and cn.docstatus = 1
		""",
		doc.name,
	)
	return flt(rows[0][0] if rows else 0) >= sold - 0.0005


def send_reminder(doc, settings=None, force=False):
	"""Send one reminder for a bill. Returns the outcome."""
	if doc.docstatus != 1 or cint(doc.is_return):
		return {"status": "skipped", "reason": "not a submitted sales bill"}
	settings = settings or whatsapp.get_settings()
	if not cint(settings.get("enabled")):
		return {"status": "skipped", "reason": "WhatsApp is disabled"}
	if not cint(_setting(settings, "reorder_reminder_enabled", 1)):
		return {"status": "skipped", "reason": "reorder reminders are disabled"}
	number = whatsapp.resolve_number(doc.customer_mobile, settings)
	if not number:
		return {"status": "skipped", "reason": "no customer mobile"}
	if not force and already_reminded(doc.name):
		return {"status": "already_sent"}

	items = items_text(doc)
	if not items:
		return {"status": "skipped", "reason": "no items"}
	body = reminder_body(doc, items)

	template = _setting(settings, "reorder_template_name", "")
	if template:
		payload = {
			"messaging_product": "whatsapp",
			"recipient_type": "individual",
			"to": number,
			"type": "template",
			"template": {
				"name": template,
				"language": {
					"code": _setting(settings, "reorder_template_language", "en") or "en",
				},
				"components": [
					{
						"type": "body",
						"parameters": [
							{"type": "text", "text": (doc.customer_name or _("Customer"))[:120]},
							{"type": "text", "text": items},
						],
					}
				],
			},
		}
	else:
		payload = {
			"messaging_product": "whatsapp",
			"recipient_type": "individual",
			"to": number,
			"type": "text",
			"text": {"preview_url": False, "body": body},
		}

	try:
		whatsapp._request("POST", whatsapp._api_url(settings, "messages"), settings, json=payload)
	except Exception as exc:
		frappe.log_error(
			title=_("Reorder reminder {0}").format(doc.name),
			message="{0}\n\n{1}".format(number, exc),
		)
		return {"status": "failed", "error": str(exc), "phone": number}

	mark_reminded(doc)
	return {"status": "sent", "phone": number}


@frappe.whitelist()
def send_due_reminders():
	"""Daily job: remind customers whose bill is one month old."""
	settings = whatsapp.get_settings()
	if not cint(settings.get("enabled")):
		return {"sent": 0, "failed": 0, "skipped": 0, "reason": "WhatsApp is disabled"}
	if not cint(_setting(settings, "reorder_reminder_enabled", 1)):
		return {"sent": 0, "failed": 0, "skipped": 0, "reason": "Reorder reminders are disabled"}

	now = now_datetime()
	due_before = add_days(now, -_reminder_days(settings))
	window_start = add_days(due_before, -CATCH_UP_DAYS)

	rows = frappe.db.sql(
		"""
		select i.name
		from `tabRetail Invoice` i
		where i.docstatus = 1
			and i.is_return = 0
			and coalesce(i.customer_mobile, '') <> ''
			and i.posting_datetime <= %(due_before)s
			and i.posting_datetime >= %(window_start)s
			and not exists (
				select 1 from `tabComment` c
				where c.reference_doctype = 'Retail Invoice'
					and c.reference_name = i.name
					and c.comment_type = 'Info'
					and c.content like 'Reorder reminder sent%%'
			)
			and not exists (
				select 1 from `tabRetail Invoice` n
				where n.docstatus = 1
					and n.is_return = 0
					and n.customer_mobile = i.customer_mobile
					and n.posting_datetime > i.posting_datetime
			)
		order by i.posting_datetime asc
		""",
		{"due_before": due_before, "window_start": window_start},
		as_dict=True,
	)

	result = {"sent": 0, "failed": 0, "skipped": 0}
	for row in rows:
		try:
			doc = frappe.get_doc("Retail Invoice", row.name)
			if _fully_returned(doc):
				result["skipped"] += 1
				continue
			outcome = send_reminder(doc, settings=settings)
			status = outcome.get("status")
			if status == "sent":
				result["sent"] += 1
			elif status == "failed":
				result["failed"] += 1
			else:
				result["skipped"] += 1
		except Exception:
			result["failed"] += 1
			frappe.log_error(
				title=_("Reorder reminder {0}").format(row.name),
				message=frappe.get_traceback(),
			)
		frappe.db.commit()
	return result
