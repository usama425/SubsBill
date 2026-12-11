import frappe
from frappe import _

from subs_bill.portal import pay_context
from subs_bill.utils.settings import run_as

no_cache = 1


def get_context(context):
	context.no_cache = 1
	invoice, key = frappe.form_dict.get("invoice"), frappe.form_dict.get("key")
	with run_as():
		context.update(pay_context(invoice, key))
	context.invoice_name = invoice
	context.key = key
	context.paid_now = frappe.form_dict.get("paid")
	context.title = _("Pay Invoice")
