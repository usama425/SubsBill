# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class SaaSBillingRun(Document):
	def on_trash(self):
		if self.status == "Running":
			frappe.throw(_("The run is still going."))
