# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from subs_bill.utils.credits import balance, refresh_subscriptions


class SaaSCreditEntry(Document):
	def validate(self):
		if not flt(self.amount):
			frappe.throw(_("The amount cannot be zero."))
		if not self.is_new():
			before = self.get_doc_before_save()
			for field in ("customer", "currency", "amount", "entry_type", "sales_invoice"):
				if before and before.get(field) != self.get(field):
					frappe.throw(_("Credit entries cannot change: add a new entry instead."))
		elif not self.flags.from_billing:
			if self.entry_type not in ("Goodwill", "Refund"):
				frappe.throw(_("Only goodwill credit and refunds are entered by hand."))
			if self.entry_type == "Refund" and flt(self.amount) > 0:
				frappe.throw(_("A refund uses credit: enter a negative amount."))
			if flt(self.amount) < 0 and balance(self.customer, self.currency) + flt(self.amount) < 0:
				frappe.throw(
					_("The customer has only {0} of credit.").format(balance(self.customer, self.currency))
				)
		if self.subscription:
			customer = frappe.db.get_value("SaaS Subscription", self.subscription, "customer")
			if customer != self.customer:
				frappe.throw(_("Subscription {0} belongs to another customer.").format(self.subscription))

	def on_update(self):
		refresh_subscriptions(self.customer, self.currency)

	def on_trash(self):
		if self.entry_type == "Applied to Invoice" and self.sales_invoice:
			frappe.throw(
				_("This credit was used on invoice {0}: cancel the invoice instead.").format(
					self.sales_invoice
				)
			)

	def after_delete(self):
		refresh_subscriptions(self.customer, self.currency)
