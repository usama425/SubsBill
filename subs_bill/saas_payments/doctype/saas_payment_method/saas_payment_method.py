# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from subs_bill.utils import calculations as calc
from subs_bill.utils.settings import today


class SaaSPaymentMethod(Document):
	def validate(self):
		label = self.brand or (_("Card") if self.provider == "Stripe" else _("Manual"))
		self.title = f"{label} •••• {self.last4}" if self.last4 else label
		if self.exp_month and self.exp_year:
			self.title += f" ({int(self.exp_month):02d}/{str(self.exp_year)[-2:]})"
			if self.status == "Active" and calc.card_expires_within(
				self.exp_month, self.exp_year, today(), 0
			):
				self.status = "Expired"
		if self.status != "Active":
			self.is_default = 0

	def on_update(self):
		if self.is_default:
			frappe.db.sql(
				"""update `tabSaaS Payment Method` set is_default = 0
				where customer = %s and name != %s and is_default = 1""",
				(self.customer, self.name),
			)

	def on_trash(self):
		if frappe.db.exists(
			"SaaS Subscription", {"payment_method": self.name, "status": ("not in", ("Cancelled", "Ended"))}
		):
			frappe.throw(_("Subscriptions still charge this card."))
