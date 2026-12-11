"""Plan and quantity changes with proration.

A change credits the unused part of what the old line cost this period and charges the rest of the
period at the new price. Upgrades apply at once; downgrades wait for the period end unless the
settings (or the change) say otherwise.
"""

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

from subs_bill.utils import calculations as calc
from subs_bill.utils.catalog import get_plan, line_amount, line_mrr, recurring_coupon_discount
from subs_bill.utils.settings import setting
from subs_bill.utils.settings import today as get_today
from subs_bill.utils.subscriptions import COUNTS_MRR, LIVE


def _row(sub, plan):
	return next((r for r in sub.items if r.plan == plan), None)


def target(change, sub):
	"""(plan, quantity, price override) of the line after the change; None for a removal."""
	row = _row(sub, change.current_plan) if change.change_type != "Add Plan" else None
	if change.change_type == "Remove Plan":
		return None
	if change.change_type == "Change Quantity":
		return row.plan, flt(change.new_quantity), flt(row.unit_price)
	if change.change_type == "Change Plan":
		return change.new_plan, flt(change.new_quantity) or flt(row.quantity), 0.0
	return change.new_plan, flt(change.new_quantity) or 1.0, 0.0


def _mrr_after(sub, change) -> float:
	lines = {r.plan: (flt(r.quantity), flt(r.unit_price)) for r in sub.items}
	if change.change_type != "Add Plan":
		lines.pop(change.current_plan, None)
	new = target(change, sub)
	if new:
		lines[new[0]] = (new[1], new[2])
	subtotal = calc.money(sum(line_mrr(p, line_amount(p, q, u)) for p, (q, u) in lines.items()))
	return calc.money(subtotal - recurring_coupon_discount(sub.coupon, sub.coupon_cycles_used, subtotal))


def prepare(change):
	"""Check a change and work out its date, proration and MRR effect (runs on every save of a draft)."""
	from subs_bill.utils.billing import period_invoice
	from subs_bill.utils.subscriptions import monthly_recurring

	sub = frappe.get_doc("SaaS Subscription", change.subscription)
	if sub.status not in LIVE:
		frappe.throw(
			_("Subscription {0} is {1}: only running subscriptions can change.").format(
				sub.name, _(sub.status)
			)
		)
	row = None
	if change.change_type != "Add Plan":
		row = _row(sub, change.current_plan)
		if not row:
			frappe.throw(_("Plan {0} is not on subscription {1}.").format(change.current_plan, sub.name))
		change.current_quantity = row.quantity
	if change.change_type == "Remove Plan" and len(sub.items) == 1:
		frappe.throw(_("This is the only plan: cancel the subscription instead."))
	if change.change_type == "Add Plan" and _row(sub, change.new_plan):
		frappe.throw(_("Plan {0} is already on the subscription.").format(change.new_plan))
	if change.change_type == "Change Plan" and change.new_plan == change.current_plan:
		frappe.throw(_("Pick a different plan, or change the quantity instead."))
	if change.change_type == "Change Quantity":
		if get_plan(change.current_plan).usage_type == "Metered":
			frappe.throw(_("Metered plans bill the usage, not a quantity."))
		if flt(change.new_quantity) <= 0 or flt(change.new_quantity) == flt(row.quantity):
			frappe.throw(_("Enter the new quantity."))
	new = target(change, sub)
	if new:
		p = get_plan(new[0])
		if p.currency != sub.currency or (p.billing_interval, p.interval_count) != (
			sub.billing_interval,
			sub.interval_count,
		):
			frappe.throw(
				_("Plan {0} bills in another currency or interval than the subscription.").format(new[0])
			)
		if not p.is_active:
			frappe.throw(_("Plan {0} is not active.").format(new[0]))
	old_amount = flt(row.amount) if row else 0.0
	new_amount = line_amount(*new) if new else 0.0
	upgrade = new_amount > old_amount

	today = get_today()
	effective = change.effective
	if sub.status == "Trialing":
		effective = "Immediately"
	elif not effective:
		effective = (
			"Immediately" if upgrade or setting("downgrade_timing") == "Immediately" else "At Period End"
		)
	change.effective = effective
	change.period_start, change.period_end = sub.current_period_start, sub.current_period_end
	change.effective_date = today if effective == "Immediately" else add_days(sub.current_period_end, 1)

	factor = 0.0
	if (
		effective == "Immediately"
		and sub.status in COUNTS_MRR
		and period_invoice(sub.name, sub.current_period_start)
	):
		factor = calc.proration_factor(
			getdate(sub.current_period_start), getdate(sub.current_period_end), today
		)
	prorated = calc.prorate(old_amount, new_amount, factor)
	change.proration_factor = round(factor, 4)
	change.credit_amount = prorated["credit"]
	change.charge_amount = prorated["charge"]
	change.net_amount = prorated["net"]
	change.old_mrr = monthly_recurring(sub) if sub.status in COUNTS_MRR else 0
	change.new_mrr = _mrr_after(sub, change) if sub.status in COUNTS_MRR else 0
	change.mrr_change = calc.money(flt(change.new_mrr) - flt(change.old_mrr))


def apply(change, day=None):
	"""Change the subscription's lines, then charge or credit the proration."""
	from subs_bill.utils.billing import invoice_lines, proration_line
	from subs_bill.utils.credits import add_entry
	from subs_bill.utils.payments import collect
	from subs_bill.utils.subscriptions import _save

	day = getdate(day or get_today())
	sub = frappe.get_doc("SaaS Subscription", change.subscription)
	new = target(change, sub)
	if change.change_type == "Add Plan":
		sub.append("items", {"plan": new[0], "quantity": new[1], "added_on": day})
	elif change.change_type == "Remove Plan":
		sub.items = [r for r in sub.items if r.plan != change.current_plan]
	else:
		row = _row(sub, change.current_plan)
		if not row:
			frappe.throw(_("Plan {0} is no longer on the subscription.").format(change.current_plan))
		row.plan, row.quantity, row.unit_price = new
		row.added_on = day
	sub.flags.via_change = True
	_save(sub, day, source=("SaaS Subscription Change", change.name))

	updates = {"status": "Applied", "applied_on": day}
	handling = change.proration_handling or setting("proration_behavior") or "Invoice Immediately"
	net = flt(change.net_amount)
	if net > 0 and handling == "Invoice Immediately":
		line = proration_line(sub, change, net, day)
		invoice = invoice_lines(sub, [line], "Plan Change", day, getdate(sub.current_period_end))
		updates["sales_invoice"] = invoice
		if invoice:
			collect(invoice)
	elif net > 0 and handling == "Add to Next Invoice":
		charge = frappe.get_doc(
			{
				"doctype": "SaaS Pending Charge",
				"subscription": sub.name,
				"charge_type": "Proration",
				"description": proration_line(sub, change, net, day)["description"],
				"amount": net,
				"item": setting("proration_item"),
				"subscription_change": change.name,
			}
		).insert(ignore_permissions=True)
		updates["pending_charge"] = charge.name
	elif net < 0 and setting("credit_unused_time"):
		updates["credit_entry"] = add_entry(
			sub.customer,
			sub.currency,
			-net,
			"Proration",
			subscription=sub.name,
			subscription_change=change.name,
			remarks=_("Unused time after change {0}").format(change.name),
			posting_date=day,
		)
	change.db_set(updates)


def apply_scheduled(subscription: str, day) -> int:
	"""Apply the changes waiting for the period end of a subscription. Returns how many ran."""
	names = frappe.get_all(
		"SaaS Subscription Change",
		filters={
			"subscription": subscription,
			"docstatus": 1,
			"status": "Scheduled",
			"effective_date": ("<=", getdate(day)),
		},
		order_by="effective_date, creation",
		pluck="name",
	)
	for name in names:
		change = frappe.get_doc("SaaS Subscription Change", name)
		change.net_amount = 0  # nothing to prorate at a period boundary
		apply(change, change.effective_date)
	return len(names)
