"""Subscription lifecycle: Draft → (Incomplete) → Trialing → Active ⇄ Past Due → Paused / Cancelled / Ended.

Every transition saves the document, so the controller recomputes the MRR and logs the movement.
"""

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

from subs_bill.utils import calculations as calc
from subs_bill.utils.catalog import (
	check_coupon,
	coupon_discount,
	get_plan,
	line_amount,
	line_mrr,
	recurring_coupon_discount,
	redeem_coupon,
	refresh_plan_counts,
)
from subs_bill.utils.settings import setting
from subs_bill.utils.settings import today as get_today

LIVE = ("Trialing", "Active", "Past Due")
COUNTS_MRR = ("Active", "Past Due")
CLOSED = ("Cancelled", "Ended")


# ---------------------------------------------------------------- validation and amounts
def validate(sub):
	before = sub.get_doc_before_save()
	if not sub.items:
		frappe.throw(_("Add at least one plan."))
	_check_items(sub, before)
	_compute(sub)
	if not sub.billing_email:
		sub.billing_email = frappe.db.get_value("Customer", sub.customer, "email_id")
	if sub.collection_method == "Charge Card":
		if sub.payment_method:
			owner, status = frappe.db.get_value(
				"SaaS Payment Method", sub.payment_method, ["customer", "status"]
			) or (None, None)
			if owner != sub.customer:
				frappe.throw(_("Card {0} belongs to another customer.").format(sub.payment_method))
			if status != "Active":
				frappe.throw(_("Card {0} is {1}.").format(sub.payment_method, _(status)))
		elif sub.status not in ("Draft", "Incomplete"):
			frappe.throw(_("Pick the card to charge, or send invoices instead."))
	else:
		sub.payment_method = None
	if sub.coupon and (sub.is_new() or (before and before.coupon != sub.coupon)):
		sub.coupon = sub.coupon.strip().upper()
		check_coupon(sub.coupon, [r.plan for r in sub.items], sub.currency, sub.start_date)
		sub.coupon_cycles_used = 0
	if sub.resume_on and sub.status == "Paused" and getdate(sub.resume_on) <= getdate(sub.paused_on):
		frappe.throw(_("Resume after the pause starts."))
	from subs_bill.utils.credits import balance

	sub.credit_balance = balance(sub.customer, sub.currency)
	if sub.mrr > 0:
		sub.had_mrr = 1


def _signature(doc) -> list[tuple]:
	return sorted((r.plan, flt(r.quantity), flt(r.unit_price)) for r in doc.items) if doc else []


def _check_items(sub, before):
	live = before and before.status not in ("Draft", "Incomplete")
	if live and _signature(sub) != _signature(before) and not sub.flags.via_change:
		frappe.throw(_("Use Change Plan to change the plans of a running subscription, so it is prorated."))
	if live and before.currency != sub.currency:
		frappe.throw(_("The currency of a running subscription cannot change."))
	seen, intervals = set(), set()
	old_plans = {r.plan for r in before.items} if before else set()
	for row in sub.items:
		p = get_plan(row.plan)
		if row.plan in seen:
			frappe.throw(
				_("Plan {0} is on the subscription twice: raise the quantity instead.").format(row.plan)
			)
		seen.add(row.plan)
		if not p.is_active and row.plan not in old_plans:
			frappe.throw(_("Plan {0} is not active.").format(row.plan))
		if p.currency != sub.currency:
			frappe.throw(
				_("Plan {0} is priced in {1}, the subscription in {2}.").format(
					row.plan, p.currency, sub.currency
				)
			)
		intervals.add((p.billing_interval, p.interval_count))
		if p.usage_type == "Metered":
			row.quantity = 1
		else:
			if flt(row.quantity) <= 0:
				frappe.throw(_("Row {0}: the quantity must be above zero.").format(row.idx))
			if p.min_quantity and flt(row.quantity) < p.min_quantity:
				frappe.throw(_("Plan {0} needs at least {1} units.").format(row.plan, p.min_quantity))
			if p.max_quantity and flt(row.quantity) > p.max_quantity:
				frappe.throw(_("Plan {0} allows at most {1} units.").format(row.plan, p.max_quantity))
		if flt(row.unit_price) < 0:
			frappe.throw(_("Row {0}: the price cannot be negative.").format(row.idx))
	if len(intervals) > 1:
		frappe.throw(_("All plans of a subscription must bill on the same interval."))
	sub.billing_interval, sub.interval_count = next(iter(intervals))


def _compute(sub):
	today = get_today()
	for row in sub.items:
		row.amount = line_amount(row.plan, row.quantity, row.unit_price)
		row.mrr = line_mrr(row.plan, row.amount)
		row.added_on = row.added_on or today
	sub.plan_summary = ", ".join(
		get_plan(r.plan).plan_name + (f" × {flt(r.quantity):g}" if flt(r.quantity) != 1 else "")
		for r in sub.items
	)[:140]
	sub.mrr = monthly_recurring(sub) if sub.status in COUNTS_MRR else 0


def recurring_subtotal(sub) -> float:
	"""Licensed amount for one period before discounts."""
	return calc.money(sum(flt(r.amount) for r in sub.items))


def recurring_after_coupon(sub) -> float:
	subtotal = recurring_subtotal(sub)
	return calc.money(subtotal - coupon_discount(sub.coupon, sub.coupon_cycles_used, subtotal))


def monthly_recurring(sub) -> float:
	"""MRR of the plans, net of a recurring coupon that still applies (metered usage and one-time coupons excluded)."""
	subtotal = calc.money(sum(flt(r.mrr) for r in sub.items))
	return calc.money(subtotal - recurring_coupon_discount(sub.coupon, sub.coupon_cycles_used, subtotal))


def after_save(sub):
	from subs_bill.utils.metrics import record_mrr_change

	before = sub.get_doc_before_save()
	record_mrr_change(
		sub,
		flt(before.mrr) if before else 0.0,
		flt(sub.mrr),
		bool(before and before.had_mrr),
	)
	if not before or before.status != sub.status or _signature(before) != _signature(sub):
		refresh_plan_counts([r.plan for r in sub.items] + ([r.plan for r in before.items] if before else []))


# ---------------------------------------------------------------- transitions
def _save(sub, day, source=None, note=None):
	sub.flags.mrr_date = day
	sub.flags.mrr_source = source
	sub.flags.mrr_note = note
	sub.flags.ignore_permissions = True
	sub.save()


def trial_days(sub) -> int:
	return max((get_plan(r.plan).trial_days for r in sub.items), default=0)


def activate(sub, today=None, skip_trial: bool = False) -> str | None:
	"""Start the subscription: a trial, or the first period with its invoice. Returns the invoice."""
	from subs_bill.utils.billing import invoice_period

	if sub.status not in ("Draft", "Incomplete"):
		frappe.throw(_("Subscription {0} is already {1}.").format(sub.name, _(sub.status)))
	today = getdate(today or get_today())
	start = getdate(sub.start_date)
	if start > today:
		frappe.throw(
			_("The subscription starts on {0}: activate it on that day.").format(frappe.format(start, "Date"))
		)
	if sub.collection_method == "Charge Card" and not sub.payment_method:
		frappe.throw(_("Add a card first, or send invoices instead."))
	sub.anchor_day = start.day
	end_of_trial = None
	if not skip_trial:
		if sub.trial_end and getdate(sub.trial_end) >= start:
			end_of_trial = getdate(sub.trial_end)
		else:
			end_of_trial = calc.trial_end(start, trial_days(sub))
	if end_of_trial:
		sub.status = "Trialing"
		sub.trial_end = end_of_trial
		sub.current_period_start, sub.current_period_end = start, end_of_trial
	else:
		sub.status = "Active"
		sub.trial_end = None
		sub.current_period_start = start
		sub.current_period_end = calc.period_end(
			start, sub.billing_interval, sub.interval_count, sub.anchor_day
		)
	sub.next_invoice_date = add_days(sub.current_period_end, 1)
	if sub.coupon:
		redeem_coupon(sub.coupon)
	_save(sub, start)
	if sub.status == "Trialing":
		return None
	return invoice_period(
		sub, "Subscription Start", sub.current_period_start, sub.current_period_end, setup_fees=True
	)


def renew(sub, day=None) -> dict:
	"""Close the current period on its next invoice date: end, or roll the period and bill it."""
	from subs_bill.utils.billing import invoice_period, invoice_usage
	from subs_bill.utils.changes import apply_scheduled

	day = getdate(day or sub.next_invoice_date)
	closing = (getdate(sub.current_period_start), getdate(sub.current_period_end))
	was_trial = sub.status == "Trialing"
	if apply_scheduled(sub.name, day):
		sub.reload()
	if sub.cancel_at_period_end:
		invoice = None if was_trial else invoice_usage(sub, *closing, reason="Final Usage")
		end(sub, day, "Cancelled")
		return {"result": "Ended", "invoice": invoice}
	sub.current_period_start = day
	sub.current_period_end = calc.period_end(day, sub.billing_interval, sub.interval_count, sub.anchor_day)
	sub.next_invoice_date = add_days(sub.current_period_end, 1)
	if was_trial:
		sub.status = "Active"
	_save(sub, day)
	invoice = invoice_period(
		sub,
		"Trial Ended" if was_trial else "Renewal",
		sub.current_period_start,
		sub.current_period_end,
		usage_period=None if was_trial else closing,
		setup_fees=was_trial,
	)
	return {"result": "Started" if was_trial else "Renewed", "invoice": invoice}


def end(sub, day, status: str = "Cancelled", note: str | None = None):
	sub.status = status
	sub.ended_on = getdate(day)
	sub.cancel_at_period_end = 0
	sub.next_invoice_date = None
	sub.resume_on = None
	_save(sub, day, note=note)
	for case in frappe.get_all(
		"SaaS Dunning Case", {"subscription": sub.name, "status": "Open"}, pluck="name"
	):
		frappe.db.set_value("SaaS Dunning Case", case, {"status": "Closed", "closed_on": getdate(day)})
	for change in frappe.get_all(
		"SaaS Subscription Change",
		{"subscription": sub.name, "status": "Scheduled", "docstatus": 1},
		pluck="name",
	):
		frappe.db.set_value("SaaS Subscription Change", change, "status", "Cancelled")


def unused_credit(sub, day) -> float:
	"""Credit for the paid days left in the current period (0 in a trial or an unbilled period)."""
	from subs_bill.utils.billing import period_invoice

	if sub.status not in COUNTS_MRR or not setting("credit_unused_time") or sub.flags.no_credit:
		return 0.0
	if not period_invoice(sub.name, sub.current_period_start):
		return 0.0
	factor = calc.proration_factor(
		getdate(sub.current_period_start), getdate(sub.current_period_end), getdate(day)
	)
	return calc.money(recurring_after_coupon(sub) * factor)


def _stop_now(sub, day, reason_note: str) -> str | None:
	"""Credit unused time and bill the usage so far before a subscription stops today."""
	from subs_bill.utils.billing import invoice_usage
	from subs_bill.utils.credits import add_entry

	credit = unused_credit(sub, day)
	if credit:
		add_entry(
			sub.customer,
			sub.currency,
			credit,
			"Proration",
			subscription=sub.name,
			remarks=reason_note,
			posting_date=day,
		)
	if sub.status in COUNTS_MRR:
		return invoice_usage(sub, getdate(sub.current_period_start), getdate(day), reason="Final Usage")
	return None


def cancel(sub, immediately: bool = False, reason: str | None = None, note: str | None = None, today=None):
	today = getdate(today or get_today())
	if sub.status in CLOSED:
		frappe.throw(_("Subscription {0} is already {1}.").format(sub.name, _(sub.status)))
	stop_now = immediately or sub.status in ("Trialing", "Paused")
	if stop_now and sub.status not in ("Draft", "Incomplete"):
		# the final usage invoice may reload the document, so set the cancellation fields afterwards
		_stop_now(sub, today, _("Cancelled {0} before the end of the paid period.").format(sub.name))
	sub.cancellation_reason = reason or sub.cancellation_reason
	sub.cancellation_note = note or sub.cancellation_note
	sub.cancelled_on = today
	if sub.status in ("Draft", "Incomplete"):
		end(sub, today, "Ended")
	elif stop_now:
		end(sub, today, "Cancelled")
	else:
		sub.cancel_at_period_end = 1
		_save(sub, today)


def undo_cancel(sub):
	if not sub.cancel_at_period_end or sub.status not in LIVE:
		frappe.throw(_("Subscription {0} is not set to cancel.").format(sub.name))
	sub.cancel_at_period_end = 0
	sub.cancelled_on = None
	sub.cancellation_reason = None
	sub.cancellation_note = None
	_save(sub, get_today())


def pause(sub, resume_on=None, today=None):
	today = getdate(today or get_today())
	if sub.status not in COUNTS_MRR:
		frappe.throw(_("Only active subscriptions can be paused."))
	if resume_on and getdate(resume_on) <= today:
		frappe.throw(_("Resume after today."))
	_stop_now(sub, today, _("Paused {0} before the end of the paid period.").format(sub.name))
	sub.status = "Paused"
	sub.paused_on = today
	sub.resume_on = getdate(resume_on) if resume_on else None
	sub.next_invoice_date = None
	sub.cancel_at_period_end = 0
	_save(sub, today, note=_("Paused"))


def resume(sub, today=None) -> str | None:
	"""Restart a paused subscription with a new period from today, billed now."""
	from subs_bill.utils.billing import invoice_period

	today = getdate(today or get_today())
	if sub.status != "Paused":
		frappe.throw(_("Subscription {0} is not paused.").format(sub.name))
	sub.status = "Active"
	sub.anchor_day = today.day
	sub.current_period_start = today
	sub.current_period_end = calc.period_end(today, sub.billing_interval, sub.interval_count, sub.anchor_day)
	sub.next_invoice_date = add_days(sub.current_period_end, 1)
	sub.paused_on = None
	sub.resume_on = None
	_save(sub, today, note=_("Resumed"))
	return invoice_period(sub, "Resumed", sub.current_period_start, sub.current_period_end)


def set_past_due(sub, day=None):
	if sub.status == "Active":
		sub.status = "Past Due"
		_save(sub, day or get_today())


def set_recovered(sub, day=None):
	if sub.status == "Past Due":
		sub.status = "Active"
		_save(sub, day or get_today())
