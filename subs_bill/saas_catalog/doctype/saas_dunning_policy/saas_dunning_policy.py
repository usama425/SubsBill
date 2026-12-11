# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class SaaSDunningPolicy(Document):
	def validate(self):
		if not self.steps:
			frappe.throw(_("Add at least one step."))
		for step in self.steps:
			if int(step.day_offset or 0) < 0:
				frappe.throw(_("Row {0}: days cannot be negative.").format(step.idx))
		ends = [s for s in self.steps if s.action == "Cancel Subscription"]
		if len(ends) > 1:
			frappe.throw(_("Only one step can cancel the subscription."))
		if ends and any(int(s.day_offset or 0) > int(ends[0].day_offset or 0) for s in self.steps):
			frappe.throw(_("Steps after the cancellation would never run."))

	def on_update(self):
		if self.is_default:
			frappe.db.sql(
				"update `tabSaaS Dunning Policy` set is_default = 0 where name != %s and is_default = 1",
				self.name,
			)
