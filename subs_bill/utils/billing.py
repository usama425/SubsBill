"""Turn subscription periods into ERPNext Sales Invoices, and the daily billing run.

Licensed plans are billed in advance for the new period, metered plans in arrears for the usage of the
period that just closed. Setup fees come with the first paid invoice, pending charges with the next one.
A coupon and the customer's credit become the invoice's additional discount.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, now_datetime

from subs_bill.utils import calculations as calc
from subs_bill.utils.catalog import coupon_discount, get_plan, item_for, one_off_item, usage_amount
from subs_bill.utils.settings import get_company, get_settings, run_as, setting, setting_int
from subs_bill.utils.settings import today as get_today

PERIOD_REASONS = ("Subscription Start", "Renewal", "Trial Ended", "Resumed")


def _fmt(day) -> str:
	return frappe.format(getdate(day), "Date")


def period_label(start, end) -> str:
	return _("{0} to {1}").format(_fmt(start), _fmt(end))


def _line(item_code, qty, rate, description, plan=None, line_type="Recurring") -> dict:
	return {
		"item_code": item_code,
		"qty": flt(qty),
		"rate": calc.money(rate),
		"description": description,
		"saas_plan": plan,
		"saas_line_type": line_type,
	}


def period_invoice(subscription: str, period_start) -> str | None:
	"""The invoice that billed the period starting on period_start (draft or submitted)."""
	if not period_start:
		return None
	return frappe.db.get_value(
		"Sales Invoice",
		{
			"saas_subscription": subscription,
			"saas_period_start": getdate(period_start),
			"saas_billing_reason": ("in", PERIOD_REASONS),
			"docstatus": ("<", 2),
		},
	)


# ---------------------------------------------------------------- lines
def recurring_lines(sub, start, end) -> list[dict]:
	lines = []
	for row in sub.items:
		p = get_plan(row.plan)
		if p.usage_type == "Metered" or flt(row.amount) <= 0:
			continue
		per_unit = p.pricing_model == "Per Unit" or (flt(row.unit_price) and p.pricing_model != "Flat")
		if per_unit:
			qty, rate = flt(row.quantity), flt(row.unit_price) or p.price
			if calc.money(qty * rate) != calc.money(row.amount):
				qty, rate = 1, flt(row.amount)
		else:
			qty, rate = 1, flt(row.amount)
		name = p.plan_name if qty != 1 or flt(row.quantity) == 1 else f"{p.plan_name} × {flt(row.quantity):g}"
		lines.append(_line(item_for(row.plan), qty, rate, f"{name}, {period_label(start, end)}", row.plan))
	return lines


def paid_since(sub):
	"""Usage before this day is free (it fell in the trial)."""
	return add_days(sub.trial_end, 1) if sub.trial_end else getdate(sub.start_date)


def usage_lines(sub, start, end) -> tuple[list[dict], list[str]]:
	"""Lines for the uninvoiced usage up to `end`, and every record they cover (zero-amount ones too)."""
	from subs_bill.utils.usage import unbilled

	lines, covered = [], []
	for plan, records in unbilled(sub.name, end, since=paid_since(sub)).items():
		p = get_plan(plan)
		meter = frappe.get_cached_doc("SaaS Meter", p.meter)
		used = calc.aggregate_usage(records, meter.aggregation)
		_units, amount = usage_amount(plan, used)
		covered.extend(r.name for r in records)
		if amount <= 0:
			continue
		included = _(", {0:g} included").format(p.included_units) if p.included_units else ""
		lines.append(
			_line(
				item_for(plan),
				1,
				amount,
				_("{0}: {1:g} {2}{3}, {4}").format(
					p.plan_name, used, meter.unit or "", included, period_label(start, end)
				),
				plan,
				"Usage",
			)
		)
	return lines, covered


def setup_fee_lines(sub) -> list[dict]:
	return [
		_line(
			one_off_item(row.plan),
			1,
			get_plan(row.plan).setup_fee,
			_("Setup fee, {0}").format(get_plan(row.plan).plan_name),
			row.plan,
			"Setup Fee",
		)
		for row in sub.items
		if get_plan(row.plan).setup_fee > 0
	]


def pending_lines(sub) -> tuple[list[dict], list[str]]:
	rows = frappe.get_all(
		"SaaS Pending Charge",
		filters={"subscription": sub.name, "status": "Pending"},
		fields=["name", "description", "amount", "item", "charge_type"],
		order_by="creation",
	)
	types = {"Proration": "Proration", "Setup Fee": "Setup Fee"}
	lines = [
		_line(
			r.item or one_off_item(sub.items[0].plan),
			1,
			r.amount,
			r.description,
			None,
			types.get(r.charge_type, "One-off"),
		)
		for r in rows
		if flt(r.amount) > 0
	]
	return lines, [r.name for r in rows]


def proration_line(sub, change, amount, day) -> dict:
	plan = change.new_plan or change.current_plan
	item = setting("proration_item") or item_for(plan)
	what = {
		"Change Plan": _("{0} to {1}").format(change.current_plan, change.new_plan),
		"Change Quantity": _("{0}: {1:g} to {2:g}").format(
			change.current_plan, flt(change.current_quantity), flt(change.new_quantity)
		),
		"Add Plan": _("Added {0}").format(change.new_plan),
		"Remove Plan": _("Removed {0}").format(change.current_plan),
	}[change.change_type]
	return _line(
		item,
		1,
		amount,
		_("{0}, {1} (net of unused time)").format(what, period_label(day, sub.current_period_end)),
		plan,
		"Proration",
	)


# ---------------------------------------------------------------- invoices
def invoice_period(sub, reason: str, start, end, usage_period=None, setup_fees: bool = False) -> str | None:
	"""Invoice a new period: recurring lines, the closed period's usage, setup fees and pending charges."""
	lines = recurring_lines(sub, start, end)
	covered = []
	if usage_period:
		used_lines, covered = usage_lines(sub, *usage_period)
		lines += used_lines
	coupon_base = sum(line["qty"] * line["rate"] for line in lines)
	if setup_fees:
		lines += setup_fee_lines(sub)
	extra, pending = pending_lines(sub)
	lines += extra
	return make_invoice(
		sub, lines, reason, start, end, coupon_base=coupon_base, usage_records=covered, pending=pending
	)


def invoice_usage(sub, start, end, reason: str = "Final Usage") -> str | None:
	"""Bill the usage up to `end` (and pending charges) without a new period, when a subscription stops."""
	lines, covered = usage_lines(sub, start, end)
	coupon_base = sum(line["qty"] * line["rate"] for line in lines)
	extra, pending = pending_lines(sub)
	return make_invoice(
		sub,
		lines + extra,
		reason,
		start,
		end,
		coupon_base=coupon_base,
		usage_records=covered,
		pending=pending,
	)


def invoice_lines(sub, lines, reason: str, start, end) -> str | None:
	"""An invoice of explicit lines (prorations, manual charges) without coupon or credit."""
	return make_invoice(sub, lines, reason, start, end, use_credit=False)


def tax_rows(template: str | None) -> list[dict]:
	"""Rows of a Sales Taxes and Charges Template, ready to append to an invoice."""
	if not template:
		return []
	skip = {
		"name",
		"parent",
		"parentfield",
		"parenttype",
		"idx",
		"owner",
		"creation",
		"modified",
		"modified_by",
		"docstatus",
	}
	rows = frappe.get_all(
		"Sales Taxes and Charges",
		filters={"parent": template, "parenttype": "Sales Taxes and Charges Template"},
		fields=["*"],
		order_by="idx",
	)
	return [{k: v for k, v in row.items() if k not in skip} for row in rows]


def make_invoice(
	sub,
	lines: list[dict],
	reason: str,
	start,
	end,
	coupon_base: float = 0,
	usage_records=(),
	pending=(),
	use_credit: bool = True,
) -> str | None:
	"""Create (and per settings submit) the Sales Invoice; mark usage, pending charges and credit as used."""
	from subs_bill.utils.credits import add_entry, balance

	day = get_today() if reason in ("Plan Change", "Final Usage", "Manual") else getdate(start)
	total = calc.money(sum(line["qty"] * line["rate"] for line in lines))
	if total <= 0:
		_mark_usage(usage_records, None)
		return None
	discount = coupon_discount(sub.coupon, sub.coupon_cycles_used, coupon_base) if coupon_base else 0.0
	credit = calc.apply_credit(balance(sub.customer, sub.currency), total - discount) if use_credit else 0.0
	settings = get_settings()

	si = frappe.new_doc("Sales Invoice")
	si.customer = sub.customer
	si.company = get_company()
	si.currency = sub.currency
	si.set_posting_time = 1
	si.posting_date = day
	si.due_date = add_days(day, cint(settings.payment_terms_days))
	si.ignore_pricing_rule = 1
	si.saas_subscription = sub.name
	si.saas_period_start = getdate(start)
	si.saas_period_end = getdate(end)
	si.saas_billing_reason = reason
	if sub.billing_email and si.meta.has_field("contact_email"):
		si.contact_email = sub.billing_email
	for line in lines:
		row = dict(line)
		row["price_list_rate"] = row["rate"]
		if settings.cost_center:
			row["cost_center"] = settings.cost_center
		si.append("items", row)
	if settings.taxes_and_charges:
		si.taxes_and_charges = settings.taxes_and_charges
		si.set("taxes", tax_rows(settings.taxes_and_charges))
	notes = []
	if discount:
		notes.append(
			_("Coupon {0}: {1}").format(
				sub.coupon, frappe.format(discount, {"fieldtype": "Currency", "options": sub.currency})
			)
		)
	if credit:
		notes.append(
			_("Account credit: {0}").format(
				frappe.format(credit, {"fieldtype": "Currency", "options": sub.currency})
			)
		)
	if discount or credit:
		si.apply_discount_on = "Net Total"
		si.discount_amount = calc.money(discount + credit)
	si.remarks = "\n".join([_("Subscription {0}, {1}").format(sub.name, period_label(start, end)), *notes])
	with run_as():
		si.set_missing_values()
		si.flags.ignore_permissions = True
		si.insert()
		if settings.submit_invoices:
			si.submit()

	_mark_usage(usage_records, si.name)
	for name in pending:
		frappe.db.set_value("SaaS Pending Charge", name, {"status": "Invoiced", "sales_invoice": si.name})
	if credit:
		add_entry(
			sub.customer,
			sub.currency,
			-credit,
			"Applied to Invoice",
			subscription=sub.name,
			sales_invoice=si.name,
			posting_date=day,
		)
	if discount:
		from subs_bill.utils.subscriptions import _save

		sub.reload()
		sub.coupon_cycles_used = cint(sub.coupon_cycles_used) + 1
		_save(sub, day, source=("Sales Invoice", si.name))
	# submitted invoices are charged or emailed by the Sales Invoice on_submit hook
	return si.name


def _mark_usage(records, invoice: str | None):
	if records:
		frappe.db.sql(
			"update `tabSaaS Usage Record` set invoiced = 1, sales_invoice = %s where name in %s",
			(invoice, tuple(records)),
		)


def preview(sub) -> dict:
	"""What the next invoice will hold if nothing changes (for the form and the portal)."""
	if sub.status not in ("Trialing", "Active", "Past Due") or not sub.next_invoice_date:
		return {"lines": [], "total": 0, "date": None}
	start = getdate(sub.next_invoice_date)
	end = calc.period_end(start, sub.billing_interval, sub.interval_count, sub.anchor_day)
	lines = [] if sub.cancel_at_period_end else recurring_lines(sub, start, end)
	if sub.status != "Trialing":
		lines += usage_lines(sub, sub.current_period_start, sub.current_period_end)[0]
	base = sum(line["qty"] * line["rate"] for line in lines)
	if sub.status == "Trialing" and not sub.cancel_at_period_end:
		lines += setup_fee_lines(sub)
	lines += pending_lines(sub)[0]
	subtotal = calc.money(sum(line["qty"] * line["rate"] for line in lines))
	discount = coupon_discount(sub.coupon, sub.coupon_cycles_used, base)
	from subs_bill.utils.credits import balance

	credit = calc.apply_credit(balance(sub.customer, sub.currency), subtotal - discount)
	return {
		"date": start,
		"lines": [
			{"description": line["description"], "amount": calc.money(line["qty"] * line["rate"])}
			for line in lines
		],
		"subtotal": subtotal,
		"discount": discount,
		"credit": credit,
		"total": calc.money(subtotal - discount - credit),
		"currency": sub.currency,
		"note": _("Before taxes."),
	}


# ---------------------------------------------------------------- the billing run
def due_subscriptions(day) -> list[str]:
	return frappe.get_all(
		"SaaS Subscription",
		filters={
			"status": ("in", ("Trialing", "Active", "Past Due")),
			"next_invoice_date": ("<=", getdate(day)),
		},
		order_by="next_invoice_date, name",
		pluck="name",
	)


def bill_subscription(name: str, day=None) -> list[dict]:
	"""Renew a subscription as often as it is due (up to the catch-up limit)."""
	from subs_bill.utils.subscriptions import renew

	day = getdate(day or get_today())
	results = []
	for _i in range(max(setting_int("max_catch_up", 3), 1)):
		sub = frappe.get_doc("SaaS Subscription", name)
		if sub.status not in ("Trialing", "Active", "Past Due") or not sub.next_invoice_date:
			break
		if getdate(sub.next_invoice_date) > day:
			break
		results.append(renew(sub, sub.next_invoice_date))
	return results


def lifecycle_jobs(day) -> list[dict]:
	"""Resume paused subscriptions whose date has come and expire signups that never added a card."""
	from subs_bill.utils.subscriptions import end, resume

	log = []
	for name in frappe.get_all(
		"SaaS Subscription", {"status": "Paused", "resume_on": ("<=", day)}, pluck="name"
	):
		sub = frappe.get_doc("SaaS Subscription", name)
		if sub.resume_on and getdate(sub.resume_on) <= day:
			log.append(
				{
					"subscription": name,
					"result": "Started",
					"sales_invoice": resume(sub, day),
					"message": _("Resumed"),
				}
			)
	for name in frappe.get_all(
		"SaaS Subscription", {"status": "Incomplete", "modified": ("<", add_days(day, -2))}, pluck="name"
	):
		end(frappe.get_doc("SaaS Subscription", name), day, "Ended", note=_("No card was added"))
		log.append({"subscription": name, "result": "Ended", "message": _("Signup not completed")})
	return log


def run_billing(run: str | None = None, day=None, triggered_by: str = "Scheduler") -> str:
	"""Bill everything due, one subscription at a time; an error rolls back that subscription only."""
	day = getdate(day or get_today())
	if not run and triggered_by == "Scheduler" and not due_subscriptions(day):
		# nothing to bill: run the lifecycle jobs without filling the list with empty runs
		lifecycle_jobs(day)
		_commit()
		return None
	if run:
		doc = frappe.get_doc("SaaS Billing Run", run)
		day = getdate(doc.run_date)
	else:
		doc = frappe.get_doc({"doctype": "SaaS Billing Run", "run_date": day, "triggered_by": triggered_by})
		doc.insert(ignore_permissions=True)
	doc.db_set({"status": "Running", "started_at": now_datetime()})
	_commit()
	log, invoices, total, errors = [], 0, 0.0, 0
	names = due_subscriptions(day)
	for entry in lifecycle_jobs(day):
		log.append(entry)
	for name in names:
		frappe.db.savepoint("subs_bill_sub")
		try:
			for result in bill_subscription(name, day):
				amount = (
					flt(frappe.db.get_value("Sales Invoice", result["invoice"], "grand_total"))
					if result["invoice"]
					else 0
				)
				log.append(
					{
						"subscription": name,
						"result": result["result"],
						"sales_invoice": result["invoice"],
						"amount": amount,
					}
				)
				if result["invoice"]:
					invoices += 1
					total += amount
			_commit()
		except Exception as e:
			frappe.db.rollback(save_point="subs_bill_sub")
			errors += 1
			log.append({"subscription": name, "result": "Error", "message": str(e)[:500]})
			frappe.log_error(title=_("SubsBill: billing {0} failed").format(name))
			frappe.clear_messages()
	doc.reload()
	for entry in log:
		doc.append("log", entry)
	doc.subscriptions_checked = len(names)
	doc.invoices_created = invoices
	doc.total_invoiced = calc.money(total)
	doc.errors = errors
	doc.status = "Completed with Errors" if errors else "Completed"
	doc.finished_at = now_datetime()
	doc.save(ignore_permissions=True)
	_commit()
	return doc.name


def _commit():
	if not frappe.flags.in_test:
		frappe.db.commit()
