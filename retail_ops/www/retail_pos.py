import frappe

from retail_ops.pos_languages import normalize_language, pos_translations
from retail_ops.utils import is_retail_admin
from retail_ops.api.accounting import can_access_accounting

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/retail-pos"
		raise frappe.Redirect

	context.no_cache = 1
	context.page_title = "Retail POS"
	context.pos_translations = pos_translations()
	context.pos_language = normalize_language(getattr(frappe.local, "lang", "en"))
	context.full_name = frappe.utils.get_fullname(frappe.session.user)
	context.user = frappe.session.user
	context.csrf_token = _csrf_token()
	context.roles = frappe.get_roles()
	context.pos_admin = is_retail_admin()
	context.pos_accounting = can_access_accounting()
	context.branch_count = frappe.db.count("Retail Branch", {"is_active": 1})

	if not context.branch_count:
		context.setup_hint = (
			"No branch is configured yet. Sign in to Desk and create a Retail Branch, "
			"a Retail Warehouse for it and at least one Retail Product."
		)
	else:
		context.setup_hint = ""


def _csrf_token():
	try:
		from frappe.sessions import get_csrf_token

		return get_csrf_token()
	except Exception:
		return frappe.local.session.data.csrf_token
