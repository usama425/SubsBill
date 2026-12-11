"""ERPNext custom fields, and the Sales Invoice / Payment Entry hooks that keep SubsBill in step."""

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import flt

LINE_TYPES = "\nRecurring\nUsage\nSetup Fee\nProration\nOne-off"
REASONS = "\nSubscription Start\nRenewal\nTrial Ended\nResumed\nPlan Change\nFinal Usage\nManual"


def get_custom_fields() -> dict:
	return {
		"Sales Invoice": [
			{
				"fieldname": "saas_section",
				"fieldtype": "Section Break",
				"label": "Subscription",
				"insert_after": "remarks",
				"collapsible": 1,
				"depends_on": "eval:doc.saas_subscription",
			},
			{
				"fieldname": "saas_subscription",
				"fieldtype": "Link",
				"label": "Subscription",
				"options": "SaaS Subscription",
				"insert_after": "saas_section",
				"read_only": 1,
				"no_copy": 1,
				"search_index": 1,
			},
			{
				"fieldname": "saas_billing_reason",
				"fieldtype": "Select",
				"label": "Billing Reason",
				"options": REASONS,
				"insert_after": "saas_subscription",
				"read_only": 1,
				"no_copy": 1,
			},
			{"fieldname": "saas_cb", "fieldtype": "Column Break", "insert_after": "saas_billing_reason"},
			{
				"fieldname": "saas_period_start",
				"fieldtype": "Date",
				"label": "Period Start",
				"insert_after": "saas_cb",
				"read_only": 1,
				"no_copy": 1,
			},
			{
				"fieldname": "saas_period_end",
				"fieldtype": "Date",
				"label": "Period End",
				"insert_after": "saas_period_start",
				"read_only": 1,
				"no_copy": 1,
			},
		],
		"Sales Invoice Item": [
			{
				"fieldname": "saas_plan",
				"fieldtype": "Link",
				"label": "Subscription Plan",
				"options": "SaaS Plan",
				"insert_after": "description",
				"read_only": 1,
				"no_copy": 1,
			},
			{
				"fieldname": "saas_line_type",
				"fieldtype": "Select",
				"label": "Subscription Line",
				"options": LINE_TYPES,
				"insert_after": "saas_plan",
				"read_only": 1,
				"no_copy": 1,
			},
		],
		"Customer": [
			{
				"fieldname": "saas_stripe_customer",
				"fieldtype": "Data",
				"label": "Stripe Customer ID",
				"insert_after": "customer_group",
				"read_only": 1,
				"no_copy": 1,
				"depends_on": "eval:doc.saas_stripe_customer",
			}
		],
	}


def sync_custom_fields():
	create_custom_fields(get_custom_fields(), ignore_validate=True)


# ---------------------------------------------------------------- Sales Invoice
def on_invoice_cancel(doc, method=None):
	if not doc.get("saas_subscription"):
		return
	# the subscription documents that point at the invoice must not block its cancellation
	doc.ignore_linked_doctypes = (
		*tuple(doc.get("ignore_linked_doctypes") or ()),
		"SaaS Usage Record",
		"SaaS Pending Charge",
		"SaaS Credit Entry",
		"SaaS Payment Attempt",
		"SaaS Dunning Case",
		"SaaS Subscription Change",
	)
	_release(doc)


def on_invoice_trash(doc, method=None):
	if doc.get("saas_subscription"):
		_release(doc)


def _release(doc):
	"""Put the usage and pending charges of a cancelled invoice back in line for the next one, return its credit."""
	from subs_bill.utils.credits import reverse_for_invoice

	frappe.db.sql(
		"update `tabSaaS Usage Record` set invoiced = 0, sales_invoice = null where sales_invoice = %s",
		doc.name,
	)
	frappe.db.sql(
		"""update `tabSaaS Pending Charge` set status = 'Pending', sales_invoice = null
		where sales_invoice = %s""",
		doc.name,
	)
	reverse_for_invoice(doc.name)
	for case in frappe.get_all(
		"SaaS Dunning Case", {"sales_invoice": doc.name, "status": "Open"}, pluck="name"
	):
		frappe.db.set_value(
			"SaaS Dunning Case", case, {"status": "Closed", "outcome_note": _("Invoice cancelled")}
		)
	frappe.db.sql(
		"update `tabSaaS Subscription Change` set sales_invoice = null where sales_invoice = %s", doc.name
	)


def on_invoice_submit(doc, method=None):
	"""Drafts reviewed and submitted by hand are charged like the ones the billing run submits."""
	if doc.get("saas_subscription"):
		from subs_bill.utils.payments import collect

		if not frappe.db.exists("SaaS Payment Attempt", {"sales_invoice": doc.name}):
			collect(doc.name)


# ---------------------------------------------------------------- Payment Entry
def on_payment_submit(doc, method=None):
	"""A paid subscription invoice closes its dunning case and lifts Past Due."""
	from subs_bill.utils.dunning import invoice_settled

	for ref in doc.references:
		if ref.reference_doctype == "Sales Invoice":
			sub = frappe.db.get_value("Sales Invoice", ref.reference_name, "saas_subscription")
			if (
				sub
				and flt(frappe.db.get_value("Sales Invoice", ref.reference_name, "outstanding_amount")) <= 0
			):
				invoice_settled(ref.reference_name)
