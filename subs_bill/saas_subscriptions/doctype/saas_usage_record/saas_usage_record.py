# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from subs_bill.utils.usage import validate_record


class SaaSUsageRecord(Document):
	def validate(self):
		validate_record(self)

	def on_trash(self):
		if self.invoiced:
			frappe.throw(_("Usage {0} is already invoiced.").format(self.name))
