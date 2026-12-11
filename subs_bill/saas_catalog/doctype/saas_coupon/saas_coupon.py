# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate


class SaaSCoupon(Document):
	def validate(self):
		self.coupon_code = (self.coupon_code or "").strip().upper()
		if self.discount_type == "Percent":
			if not 0 < flt(self.percent_off) <= 100:
				frappe.throw(_("The percentage must be between 0 and 100."))
			self.amount_off = 0
			self.currency = None
		elif flt(self.amount_off) <= 0:
			frappe.throw(_("Set the amount off."))
		if self.duration == "Repeating" and int(self.duration_cycles or 0) < 1:
			frappe.throw(_("Set for how many invoices the coupon applies."))
		if self.valid_from and self.valid_until and getdate(self.valid_until) < getdate(self.valid_from):
			frappe.throw(_("Valid Until is before Valid From."))

	def autoname(self):
		self.coupon_code = (self.coupon_code or "").strip().upper()
		self.name = self.coupon_code
