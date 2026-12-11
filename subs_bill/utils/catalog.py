"""Plans, prices and coupons: cached lookups and the price of a subscription line."""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from subs_bill.utils import calculations as calc
from subs_bill.utils.settings import request_cache, setting


def get_plan(plan: str) -> frappe._dict:
	"""A plan with its tiers and resolved item, cached for the request."""
	cache = request_cache("plans")
	if plan not in cache:
		doc = frappe.get_cached_doc("SaaS Plan", plan)
		item = doc.item or frappe.db.get_value("SaaS Product", doc.product, "item")
		cache[plan] = frappe._dict(
			name=doc.name,
			plan_name=doc.plan_name,
			product=doc.product,
			item=item,
			currency=doc.currency,
			billing_interval=doc.billing_interval,
			interval_count=doc.interval_count or 1,
			trial_days=doc.trial_days or 0,
			usage_type=doc.usage_type,
			pricing_model=doc.pricing_model,
			price=flt(doc.price),
			package_size=flt(doc.package_size) or 1,
			meter=doc.meter,
			included_units=flt(doc.included_units),
			setup_fee=flt(doc.setup_fee),
			min_quantity=flt(doc.min_quantity),
			max_quantity=flt(doc.max_quantity),
			is_active=doc.is_active,
			tiers=[
				{"up_to": flt(t.up_to), "unit_price": flt(t.unit_price), "flat_fee": flt(t.flat_fee)}
				for t in doc.tiers
			],
		)
	return cache[plan]


def line_amount(plan: str, quantity: float, unit_price: float = 0) -> float:
	"""Recurring amount of a licensed line for one period (metered lines are billed on usage)."""
	p = get_plan(plan)
	if p.usage_type == "Metered":
		return 0.0
	if flt(unit_price):
		# a negotiated price replaces the plan price: flat stays flat, everything else is per unit
		return calc.money(unit_price if p.pricing_model == "Flat" else unit_price * flt(quantity))
	return calc.price_for_quantity(p.pricing_model, quantity, p.price, p.tiers, p.package_size)


def usage_amount(plan: str, used: float) -> tuple[float, float]:
	"""(billable units, amount) of a metered line for the usage of one period."""
	p = get_plan(plan)
	units = calc.billable_usage(used, p.included_units)
	model = "Per Unit" if p.pricing_model == "Flat" else p.pricing_model
	return units, calc.price_for_quantity(model, units, p.price, p.tiers, p.package_size)


def line_mrr(plan: str, amount: float) -> float:
	p = get_plan(plan)
	return calc.monthly_amount(amount, p.billing_interval, p.interval_count)


def item_for(plan: str) -> str:
	item = get_plan(plan).item
	if not item:
		frappe.throw(_("Plan {0} has no item: set one on the plan or its product.").format(plan))
	return item


def one_off_item(plan: str | None = None) -> str:
	item = setting("one_off_item") or (plan and get_plan(plan).item)
	if not item:
		frappe.throw(_("Set the Item for One-off Charges in SubsBill Settings."))
	return item


def interval_label(interval: str, count: int = 1) -> str:
	count = int(count or 1)
	if count == 1:
		return {"Day": _("day"), "Week": _("week"), "Month": _("month"), "Year": _("year")}[interval]
	return _("{0} {1}s").format(count, _(interval.lower()))


# ---------------------------------------------------------------- coupons
def check_coupon(code: str, plans: list[str], currency: str, on_date=None, throw: bool = True) -> str | None:
	"""Why a coupon cannot be used (None when it can)."""
	on_date = getdate(on_date or nowdate())
	c = frappe.db.get_value(
		"SaaS Coupon",
		code,
		[
			"is_active",
			"valid_from",
			"valid_until",
			"max_redemptions",
			"times_redeemed",
			"discount_type",
			"currency",
		],
		as_dict=True,
	)
	problem = None
	if not c:
		problem = _("Coupon {0} does not exist.").format(code)
	elif not c.is_active:
		problem = _("Coupon {0} is not active.").format(code)
	elif c.valid_from and on_date < getdate(c.valid_from):
		problem = _("Coupon {0} is valid from {1}.").format(code, frappe.format(c.valid_from, "Date"))
	elif c.valid_until and on_date > getdate(c.valid_until):
		problem = _("Coupon {0} expired on {1}.").format(code, frappe.format(c.valid_until, "Date"))
	elif c.max_redemptions and c.times_redeemed >= c.max_redemptions:
		problem = _("Coupon {0} has been used up.").format(code)
	elif c.discount_type == "Amount" and c.currency and c.currency != currency:
		problem = _("Coupon {0} is in {1}, the subscription in {2}.").format(code, c.currency, currency)
	else:
		allowed = set(frappe.get_all("SaaS Coupon Plan", {"parent": code}, pluck="plan"))
		if allowed and not allowed & set(plans):
			problem = _("Coupon {0} is not valid for these plans.").format(code)
	if problem and throw:
		frappe.throw(problem)
	return problem


def coupon_discount(code: str | None, cycles_used: int, subtotal: float) -> float:
	"""Discount of the subscription's coupon on an invoice subtotal, or 0 when it no longer applies."""
	if not code:
		return 0.0
	c = frappe.get_cached_doc("SaaS Coupon", code)
	if not calc.coupon_active(c.duration, cycles_used, c.duration_cycles):
		return 0.0
	value = c.percent_off if c.discount_type == "Percent" else c.amount_off
	return calc.coupon_discount(subtotal, c.discount_type, value)


def recurring_coupon_discount(code: str | None, cycles_used: int, subtotal: float) -> float:
	"""Discount that counts against MRR: repeating and forever coupons only (a one-time coupon is not recurring)."""
	if not code or frappe.get_cached_value("SaaS Coupon", code, "duration") == "Once":
		return 0.0
	return coupon_discount(code, cycles_used, subtotal)


def redeem_coupon(code: str):
	frappe.db.sql("update `tabSaaS Coupon` set times_redeemed = times_redeemed + 1 where name = %s", code)


def refresh_plan_counts(plans):
	for plan in set(p for p in plans if p):
		count = frappe.db.sql(
			"""select count(distinct s.name) from `tabSaaS Subscription` s
			join `tabSaaS Subscription Item` i on i.parent = s.name and i.parenttype = 'SaaS Subscription'
			where i.plan = %s and s.status in ('Trialing', 'Active', 'Past Due')""",
			plan,
		)[0][0]
		frappe.db.set_value("SaaS Plan", plan, "active_subscriptions", count, update_modified=False)
