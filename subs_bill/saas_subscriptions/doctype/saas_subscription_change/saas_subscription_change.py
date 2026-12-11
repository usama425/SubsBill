# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from subs_bill.utils import changes
from subs_bill.utils.settings import today


class SaaSSubscriptionChange(Document):
	def validate(self):
		if self.docstatus == 0:
			self.status = "Draft"
			changes.prepare(self)

	def before_submit(self):
		changes.prepare(self)

	def on_submit(self):
		if getdate(self.effective_date) <= today():
			changes.apply(self)
		else:
			self.db_set("status", "Scheduled")

	def on_cancel(self):
		if self.status == "Applied":
			frappe.throw(_("Change {0} is already applied: make a new change to undo it.").format(self.name))
		self.db_set("status", "Cancelled")
