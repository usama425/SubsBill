# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class SaaSPendingCharge(Document):
	def validate(self):
		if flt(self.amount) <= 0:
			frappe.throw(_("The amount must be above zero."))
		before = self.get_doc_before_save()
		if (
			before
			and before.status != "Pending"
			and (before.amount != self.amount or before.item != self.item)
		):
			frappe.throw(_("Charge {0} is already {1}.").format(self.name, _(before.status)))
		if self.is_new():
			status = frappe.db.get_value("SaaS Subscription", self.subscription, "status")
			if status in ("Cancelled", "Ended"):
				frappe.throw(_("Subscription {0} is {1}.").format(self.subscription, _(status)))

	def on_trash(self):
		if self.status == "Invoiced":
			frappe.throw(_("Charge {0} is on invoice {1}.").format(self.name, self.sales_invoice))
