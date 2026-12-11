from urllib.parse import quote

import frappe
from frappe import _

from subs_bill.portal import subscribe_context

no_cache = 1


def get_context(context):
	context.no_cache = 1
	plan = frappe.form_dict.get("plan")
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=" + quote(f"/subscribe?plan={plan or ''}")
		raise frappe.Redirect
	if not plan:
		frappe.local.flags.redirect_location = "/pricing"
		raise frappe.Redirect
	context.update(subscribe_context(plan))
	context.title = _("Subscribe")
