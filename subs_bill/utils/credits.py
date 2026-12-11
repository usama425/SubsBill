"""Customer credit: unused time from downgrades and cancellations, goodwill credit, and its use on invoices.

The balance per customer and currency is the sum of SaaS Credit Entry amounts. Credit is used as an
additional discount on the next invoices, which reverses the revenue billed for time not used.
"""

import frappe
from frappe import _
from frappe.utils import flt, nowdate

from subs_bill.utils import calculations as calc


def balance(customer: str, currency: str) -> float:
	return calc.money(
		frappe.db.sql(
			"""select coalesce(sum(amount), 0) from `tabSaaS Credit Entry`
			where customer = %s and currency = %s""",
			(customer, currency),
		)[0][0]
	)


def add_entry(
	customer: str,
	currency: str,
	amount: float,
	entry_type: str,
	subscription: str | None = None,
	sales_invoice: str | None = None,
	subscription_change: str | None = None,
	remarks: str | None = None,
	posting_date=None,
) -> str | None:
	amount = calc.money(amount)
	if not amount:
		return None
	doc = frappe.get_doc(
		{
			"doctype": "SaaS Credit Entry",
			"customer": customer,
			"currency": currency,
			"amount": amount,
			"entry_type": entry_type,
			"subscription": subscription,
			"sales_invoice": sales_invoice,
			"subscription_change": subscription_change,
			"remarks": remarks,
			"posting_date": posting_date or nowdate(),
		}
	)
	doc.flags.ignore_permissions = True
	doc.flags.from_billing = True
	doc.insert()
	refresh_subscriptions(customer, currency)
	return doc.name


def reverse_for_invoice(sales_invoice: str):
	"""Give back the credit an invoice used (when the invoice is cancelled or deleted)."""
	used = frappe.get_all(
		"SaaS Credit Entry",
		filters={"sales_invoice": sales_invoice, "entry_type": "Applied to Invoice"},
		fields=["customer", "currency", "amount", "subscription"],
	)
	for row in used:
		add_entry(
			row.customer,
			row.currency,
			-flt(row.amount),
			"Reversal",
			subscription=row.subscription,
			remarks=_("Invoice {0} was cancelled.").format(sales_invoice),
		)
	frappe.db.sql(
		"update `tabSaaS Credit Entry` set sales_invoice = null where sales_invoice = %s", sales_invoice
	)


def refresh_subscriptions(customer: str, currency: str):
	value = balance(customer, currency)
	for name in frappe.get_all(
		"SaaS Subscription", filters={"customer": customer, "currency": currency}, pluck="name"
	):
		frappe.db.set_value("SaaS Subscription", name, "credit_balance", value, update_modified=False)
