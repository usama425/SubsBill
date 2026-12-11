import frappe
from frappe import _

from subs_bill.portal import my_subscriptions_context

no_cache = 1


def get_context(context):
	context.no_cache = 1
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/my-subscriptions"
		raise frappe.Redirect
	context.update(my_subscriptions_context())
	context.welcome = frappe.form_dict.get("welcome")
	context.card_saved = frappe.form_dict.get("card")
	context.title = _("My Subscriptions")
	context.show_sidebar = True
