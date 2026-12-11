# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class SubsBillSettings(Document):
	def validate(self):
		if self.statement_descriptor and len(self.statement_descriptor) > 22:
			frappe.throw(_("The statement descriptor can have at most 22 characters."))
		if self.stripe_enabled:
			for field, label in (
				("stripe_publishable_key", "Stripe Publishable Key"),
				("stripe_secret_key", "Stripe Secret Key"),
				("stripe_account", "Stripe Clearing Account"),
			):
				if not self.get(field):
					frappe.throw(_("Set the {0} to take card payments.").format(_(label)))
			if self.stripe_publishable_key and not self.stripe_publishable_key.startswith("pk_"):
				frappe.throw(_("The publishable key starts with pk_."))
		if self.stripe_account and self.company:
			company = frappe.db.get_value("Account", self.stripe_account, "company")
			if company != self.company:
				frappe.throw(_("Account {0} belongs to {1}.").format(self.stripe_account, company))
		if (self.payment_terms_days or 0) < 0:
			frappe.throw(_("Days cannot be negative."))

	def on_update(self):
		from subs_bill.utils.settings import clear_cache

		clear_cache()
