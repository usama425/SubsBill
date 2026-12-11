# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from subs_bill.utils import subscriptions


class SaaSSubscription(Document):
	def validate(self):
		subscriptions.validate(self)

	def on_update(self):
		subscriptions.after_save(self)

	def on_trash(self):
		if self.status not in ("Draft", "Incomplete", "Ended"):
			frappe.throw(_("Cancel the subscription instead of deleting it."))
		if frappe.db.exists("Sales Invoice", {"saas_subscription": self.name, "docstatus": 1}):
			frappe.throw(_("Subscription {0} has submitted invoices.").format(self.name))
		for doctype in ("SaaS MRR Movement", "SaaS Usage Record", "SaaS Pending Charge"):
			frappe.db.delete(doctype, {"subscription": self.name})
