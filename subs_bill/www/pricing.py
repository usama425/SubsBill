import frappe

from subs_bill.portal import pricing_context

no_cache = 1


def get_context(context):
	context.no_cache = 1
	context.update(pricing_context(frappe.form_dict.get("interval")))
	context.show_sidebar = False
