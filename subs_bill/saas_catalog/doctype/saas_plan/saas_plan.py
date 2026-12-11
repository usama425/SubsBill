# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from subs_bill.utils import calculations as calc


class SaaSPlan(Document):
	def validate(self):
		self.interval_count = max(int(self.interval_count or 1), 1)
		if not self.item and not frappe.db.get_value("SaaS Product", self.product, "item"):
			frappe.throw(_("Set an item on the plan or on product {0}.").format(self.product))
		if self.usage_type == "Metered" and not self.meter:
			frappe.throw(_("A metered plan needs a meter."))
		if self.usage_type == "Licensed":
			self.meter = None
			self.included_units = 0
		if self.pricing_model in ("Tiered", "Volume"):
			if not self.tiers:
				frappe.throw(_("Add the price tiers."))
			for problem in calc.validate_tiers([t.as_dict() for t in self.tiers]):
				frappe.throw(_(problem))
			self.price = 0
		else:
			self.tiers = []
		if self.pricing_model == "Package" and flt(self.package_size) <= 0:
			frappe.throw(_("Set the package size."))
		if flt(self.max_quantity) and flt(self.max_quantity) < flt(self.min_quantity):
			frappe.throw(_("The maximum quantity is below the minimum."))
		if flt(self.price) < 0 or flt(self.setup_fee) < 0:
			frappe.throw(_("Prices cannot be negative."))
		self.monthly_equivalent = calc.monthly_amount(
			self.first_unit_price(), self.billing_interval, self.interval_count
		)
		if self.has_value_changed("currency") and not self.is_new() and self.in_use():
			frappe.throw(_("Subscriptions use this plan, so its currency cannot change. Make a new plan."))
		if self.has_value_changed("billing_interval") and not self.is_new() and self.in_use():
			frappe.throw(
				_("Subscriptions use this plan, so its billing interval cannot change. Make a new plan.")
			)

	def first_unit_price(self) -> float:
		if self.pricing_model in ("Tiered", "Volume"):
			tiers = calc.sort_tiers([t.as_dict() for t in self.tiers])
			return flt(tiers[0].get("unit_price")) + flt(tiers[0].get("flat_fee")) if tiers else 0.0
		return flt(self.price)

	def in_use(self) -> bool:
		return bool(
			frappe.db.exists("SaaS Subscription Item", {"plan": self.name, "parenttype": "SaaS Subscription"})
		)

	def on_update(self):
		from subs_bill.utils.settings import clear_cache

		clear_cache()
