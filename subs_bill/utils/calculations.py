"""Pure subscription-billing maths: no database, so every rule here is unit-tested.

Dates are datetime.date, money is float rounded to 2 places at the edges.
"""

import calendar
import hashlib
import hmac
import math
from datetime import date, timedelta

INTERVALS = ("Day", "Week", "Month", "Year")
PRICING_MODELS = ("Flat", "Per Unit", "Tiered", "Volume", "Package")
AGGREGATIONS = ("Sum", "Max", "Last", "Count")

# Stripe charges these in whole units (no cents)
ZERO_DECIMAL = {
	"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG",
	"RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF",
}  # fmt: skip


def money(value) -> float:
	"""Round half away from zero to 2 places (float round() is banker's and binary-unsafe)."""
	value = float(value or 0)
	sign = -1 if value < 0 else 1
	return sign * math.floor(abs(value) * 100 + 0.5 + 1e-9) / 100


# ---------------------------------------------------------------- billing periods
def add_months(day: date, months: int, anchor_day: int | None = None) -> date:
	"""Move by whole months, keeping the anchor day where the month allows (31 Jan → 28 Feb → 31 Mar)."""
	anchor = anchor_day or day.day
	month_index = day.month - 1 + months
	year, month = day.year + month_index // 12, month_index % 12 + 1
	return date(year, month, min(anchor, calendar.monthrange(year, month)[1]))


def add_interval(day: date, interval: str, count: int = 1, anchor_day: int | None = None) -> date:
	count = int(count or 1)
	if interval == "Day":
		return day + timedelta(days=count)
	if interval == "Week":
		return day + timedelta(weeks=count)
	if interval == "Month":
		return add_months(day, count, anchor_day)
	if interval == "Year":
		return add_months(day, 12 * count, anchor_day)
	raise ValueError(f"Unknown billing interval {interval!r}")


def period_end(start: date, interval: str, count: int = 1, anchor_day: int | None = None) -> date:
	"""Last day (inclusive) of the period that starts on `start`."""
	return add_interval(start, interval, count, anchor_day) - timedelta(days=1)


def periods_between(start: date, until: date, interval: str, count: int = 1, anchor_day: int | None = None):
	"""(start, end) of every period that starts on or before `until`, beginning at `start`."""
	out = []
	anchor = anchor_day or start.day
	current = start
	while current <= until:
		nxt = add_interval(current, interval, count, anchor)
		out.append((current, nxt - timedelta(days=1)))
		current = nxt
	return out


def trial_end(start: date, trial_days: int) -> date | None:
	"""Last day of the trial, or None without one."""
	return start + timedelta(days=int(trial_days) - 1) if int(trial_days or 0) > 0 else None


def days_in(start: date, end: date) -> int:
	return (end - start).days + 1


# ---------------------------------------------------------------- proration
def proration_factor(start: date, end: date, change_date: date) -> float:
	"""Share of the period [start, end] still to come on change_date (the change day counts as new)."""
	if change_date <= start:
		return 1.0
	if change_date > end:
		return 0.0
	return days_in(change_date, end) / days_in(start, end)


def prorate(old_amount: float, new_amount: float, factor: float) -> dict:
	"""Credit the unused part of what was billed, charge the rest of the period at the new price."""
	credit = money(old_amount * factor)
	charge = money(new_amount * factor)
	return {"credit": credit, "charge": charge, "net": money(charge - credit)}


# ---------------------------------------------------------------- prices
def price_for_quantity(model: str, quantity: float, unit_price: float = 0, tiers=(), package_size=1) -> float:
	"""Amount for `quantity` units.

	Flat: unit_price once whatever the quantity. Per Unit: quantity x unit_price.
	Tiered (graduated): each tier prices only the units that fall in it.
	Volume: the tier the total quantity reaches prices every unit.
	Package: unit_price per started block of package_size units.
	Tiers are dicts {up_to, unit_price, flat_fee}; up_to 0/None means "and above".
	"""
	quantity = max(float(quantity or 0), 0.0)
	if model == "Flat":
		return money(unit_price)
	if model == "Per Unit":
		return money(quantity * unit_price)
	if model == "Package":
		size = max(float(package_size or 1), 1.0)
		return money(math.ceil(quantity / size - 1e-9) * unit_price) if quantity else 0.0
	ordered = sort_tiers(tiers)
	if not ordered:
		return money(quantity * unit_price)
	if model == "Volume":
		if quantity <= 0:
			return 0.0
		for tier in ordered:
			if not tier.get("up_to") or quantity <= float(tier["up_to"]):
				return money(quantity * float(tier.get("unit_price") or 0) + float(tier.get("flat_fee") or 0))
		return 0.0
	if model == "Tiered":
		total, floor = 0.0, 0.0
		for tier in ordered:
			if quantity <= floor:
				break
			cap = float(tier["up_to"]) if tier.get("up_to") else math.inf
			units = min(quantity, cap) - floor
			total += units * float(tier.get("unit_price") or 0) + float(tier.get("flat_fee") or 0)
			floor = cap
		return money(total)
	raise ValueError(f"Unknown pricing model {model!r}")


def sort_tiers(tiers) -> list[dict]:
	"""Tiers by their upper bound, the open-ended tier last."""
	return sorted(tiers or (), key=lambda t: float(t.get("up_to") or 0) or math.inf)


def validate_tiers(tiers) -> list[str]:
	"""Problems with a tier table, as messages (empty when fine)."""
	problems = []
	ordered = sort_tiers(tiers)
	open_ended = [t for t in ordered if not t.get("up_to")]
	if len(open_ended) > 1:
		problems.append("Only one tier can be open-ended.")
	if ordered and ordered[-1].get("up_to"):
		problems.append("The last tier needs an empty 'Up To' so every quantity has a price.")
	bounds = [float(t["up_to"]) for t in ordered if t.get("up_to")]
	if len(bounds) != len(set(bounds)):
		problems.append("Two tiers have the same 'Up To'.")
	if any(float(t.get("unit_price") or 0) < 0 or float(t.get("flat_fee") or 0) < 0 for t in ordered):
		problems.append("Tier prices cannot be negative.")
	return problems


def aggregate_usage(records, aggregation: str = "Sum") -> float:
	"""Combine usage records [{quantity, timestamp}] of one meter for one period."""
	records = list(records or ())
	if not records:
		return 0.0
	if aggregation == "Sum":
		return sum(float(r["quantity"] or 0) for r in records)
	if aggregation == "Max":
		return max(float(r["quantity"] or 0) for r in records)
	if aggregation == "Last":
		return float(max(records, key=lambda r: (r["timestamp"], r.get("name") or ""))["quantity"] or 0)
	if aggregation == "Count":
		return float(len(records))
	raise ValueError(f"Unknown aggregation {aggregation!r}")


def billable_usage(used: float, included: float) -> float:
	return max(float(used or 0) - float(included or 0), 0.0)


# ---------------------------------------------------------------- discounts and credits
def coupon_discount(amount: float, discount_type: str, value: float) -> float:
	"""Discount of a coupon on `amount`, never more than the amount."""
	amount = max(float(amount or 0), 0.0)
	if discount_type == "Percent":
		return money(amount * min(max(float(value or 0), 0), 100) / 100)
	return money(min(max(float(value or 0), 0), amount))


def coupon_active(duration: str, cycles_used: int, duration_cycles: int = 0) -> bool:
	"""Once: the first invoice only. Repeating: the first N invoices. Forever: always."""
	if duration == "Forever":
		return True
	if duration == "Once":
		return int(cycles_used or 0) < 1
	return int(cycles_used or 0) < int(duration_cycles or 0)


def apply_credit(balance: float, invoice_total: float) -> float:
	"""Credit used on an invoice: as much of the balance as the invoice can take."""
	return money(max(min(float(balance or 0), float(invoice_total or 0)), 0))


# ---------------------------------------------------------------- MRR
def monthly_amount(amount: float, interval: str, count: int = 1) -> float:
	"""Normalise a recurring amount to a month (a year of days or weeks spread over 12 months)."""
	count = int(count or 1)
	per = {"Day": 365 / 12, "Week": 52 / 12, "Month": 1, "Year": 1 / 12}[interval]
	return money(float(amount or 0) * per / count)


def classify_mrr_change(before: float, after: float, ever_paid: bool) -> str | None:
	"""Movement type of an MRR change; ever_paid says whether the subscription had MRR before."""
	before, after = money(before), money(after)
	if before == after:
		return None
	if before == 0:
		return "Reactivation" if ever_paid else "New"
	if after == 0:
		return "Churn"
	return "Expansion" if after > before else "Contraction"


def mrr_bridge(start_mrr: float, movements) -> dict:
	"""Sum movements [{movement_type, amount}] into a bridge from start to end MRR."""
	out = dict.fromkeys(("New", "Expansion", "Reactivation", "Contraction", "Churn"), 0.0)
	for m in movements or ():
		out[m["movement_type"]] = out.get(m["movement_type"], 0.0) + float(m["amount"] or 0)
	out = {k: money(v) for k, v in out.items()}
	out["Start"] = money(start_mrr)
	out["End"] = money(start_mrr + sum(v for k, v in out.items() if k != "Start"))
	out["Net New"] = money(out["End"] - out["Start"])
	return out


def saas_metrics(
	start_mrr: float,
	end_mrr: float,
	start_customers: int,
	end_customers: int,
	churned_customers: int,
	bridge: dict,
) -> dict:
	"""Headline SaaS metrics for one period (usually a month)."""
	churned = abs(bridge.get("Churn", 0))
	contraction = abs(bridge.get("Contraction", 0))
	gained = bridge.get("New", 0) + bridge.get("Expansion", 0) + bridge.get("Reactivation", 0)
	arpu = end_mrr / end_customers if end_customers else 0.0
	customer_churn = churned_customers / start_customers * 100 if start_customers else 0.0
	revenue_churn = (churned + contraction) / start_mrr * 100 if start_mrr else 0.0
	nrr = (
		(start_mrr + bridge.get("Expansion", 0) - contraction - churned) / start_mrr * 100
		if start_mrr
		else 0.0
	)
	lost = churned + contraction
	return {
		"mrr": money(end_mrr),
		"arr": money(end_mrr * 12),
		"arpu": money(arpu),
		"customer_churn_rate": round(customer_churn, 2),
		"revenue_churn_rate": round(revenue_churn, 2),
		"net_revenue_retention": round(nrr, 2),
		# lifetime value: ARPU over the monthly churn rate, undefined without churn
		"ltv": money(arpu / (customer_churn / 100)) if customer_churn else 0.0,
		"quick_ratio": round(gained / lost, 2) if lost else 0.0,
	}


def month_start(day: date) -> date:
	return day.replace(day=1)


def months_between(first: date, second: date) -> int:
	return (second.year - first.year) * 12 + second.month - first.month


def cohort_matrix(subscriptions, today: date, months: int = 12, by_revenue: bool = False) -> list[dict]:
	"""Retention per signup cohort.

	subscriptions: [{start, end (None while live), mrr}]; a subscription counts in a month when it was
	live on that month's last day. Returns rows {cohort, size, base, 0..n: percent retained}.
	"""
	cohorts: dict[date, list[dict]] = {}
	for sub in subscriptions:
		cohorts.setdefault(month_start(sub["start"]), []).append(sub)
	rows = []
	for cohort in sorted(cohorts)[-months:]:
		subs = cohorts[cohort]
		weight = (lambda s: float(s.get("mrr") or 0)) if by_revenue else (lambda s: 1.0)
		base = sum(weight(s) for s in subs)
		row = {"cohort": cohort, "size": len(subs), "base": money(base)}
		for age in range(min(months_between(cohort, today), months - 1) + 1):
			first = add_months(cohort, age)
			last = date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])
			check = min(last, today)
			live = sum(
				weight(s) for s in subs if s["start"] <= check and (not s.get("end") or s["end"] > check)
			)
			row[age] = round(live / base * 100, 1) if base else 0.0
		rows.append(row)
	return rows


# ---------------------------------------------------------------- dunning
def dunning_plan(failed_on: date, steps) -> list[dict]:
	"""Dated actions of a dunning policy: steps [{day_offset, action}] → [{date, action, step}]."""
	ordered = sorted(enumerate(steps or ()), key=lambda p: (int(p[1].get("day_offset") or 0), p[0]))
	return [
		{
			"date": failed_on + timedelta(days=int(s.get("day_offset") or 0)),
			"action": s["action"],
			"step": i + 1,
		}
		for i, (_idx, s) in enumerate(ordered)
	]


def due_dunning_steps(failed_on: date, steps, done: int, today: date) -> list[dict]:
	"""Steps after the `done` first ones whose date has come."""
	return [s for s in dunning_plan(failed_on, steps)[int(done or 0) :] if s["date"] <= today]


def card_expires_within(exp_month: int, exp_year: int, today: date, days: int = 30) -> bool:
	"""True when a card stops working (after its expiry month) within `days` days."""
	if not (exp_month and exp_year):
		return False
	last = date(int(exp_year), int(exp_month), calendar.monthrange(int(exp_year), int(exp_month))[1])
	return last < today + timedelta(days=days)


# ---------------------------------------------------------------- Stripe helpers
def to_minor_units(amount: float, currency: str) -> int:
	"""Amount in the smallest currency unit Stripe expects (cents, or whole yen)."""
	if (currency or "").upper() in ZERO_DECIMAL:
		return math.floor(abs(float(amount)) + 0.5) * (1 if amount >= 0 else -1)
	return math.floor(abs(float(amount)) * 100 + 0.5 + 1e-9) * (1 if amount >= 0 else -1)


def from_minor_units(amount: int, currency: str) -> float:
	if (currency or "").upper() in ZERO_DECIMAL:
		return float(amount)
	return money(int(amount) / 100)


def stripe_form(params: dict, prefix: str = "") -> list[tuple[str, str]]:
	"""Flatten nested params the way Stripe's form API wants: a[b]=1, items[0][price]=x."""
	out = []
	for key, value in params.items():
		name = f"{prefix}[{key}]" if prefix else str(key)
		if value is None:
			continue
		if isinstance(value, dict):
			out.extend(stripe_form(value, name))
		elif isinstance(value, (list, tuple)):
			for i, item in enumerate(value):
				if isinstance(item, dict):
					out.extend(stripe_form(item, f"{name}[{i}]"))
				else:
					out.append((f"{name}[{i}]", _form_value(item)))
		else:
			out.append((name, _form_value(value)))
	return out


def _form_value(value) -> str:
	if isinstance(value, bool):
		return "true" if value else "false"
	return str(value)


def stripe_signature(payload: bytes, secret: str, timestamp: int) -> str:
	signed = f"{timestamp}.".encode() + payload
	return hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()


def verify_stripe_signature(payload: bytes, header: str, secret: str, now: int, tolerance: int = 300) -> bool:
	"""Check a Stripe-Signature header (t=..., v1=...) against the raw body, within `tolerance` seconds."""
	if not (header and secret):
		return False
	parts: dict[str, list[str]] = {}
	for item in header.split(","):
		key, _sep, value = item.strip().partition("=")
		parts.setdefault(key, []).append(value)
	try:
		timestamp = int(parts.get("t", [""])[0])
	except ValueError:
		return False
	if abs(int(now) - timestamp) > tolerance:
		return False
	expected = stripe_signature(payload, secret, timestamp)
	return any(hmac.compare_digest(expected, sig) for sig in parts.get("v1", []))


def access_key(secret: str, *parts) -> str:
	"""Short HMAC used in links sent by email (pay an invoice, manage a subscription)."""
	message = "|".join(str(p) for p in parts).encode()
	return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()[:32]


# ---------------------------------------------------------------- MRR from the movement ledger
def customer_mrr(movements, day: date) -> dict:
	"""MRR per customer on `day`, summed from movements [{posting_date, customer, amount}]."""
	out: dict[str, float] = {}
	for m in movements:
		if m["posting_date"] <= day:
			out[m["customer"]] = out.get(m["customer"], 0.0) + float(m["amount"] or 0)
	return {k: money(v) for k, v in out.items() if money(v) > 0}


def period_summary(movements, start: date, end: date) -> dict:
	"""Bridge and headline metrics for [start, end] from the full movement ledger."""
	movements = list(movements)
	before = customer_mrr(movements, start - timedelta(days=1))
	after = customer_mrr(movements, end)
	inside = [m for m in movements if start <= m["posting_date"] <= end]
	start_mrr = sum(before.values())
	bridge = mrr_bridge(start_mrr, inside)
	churned = len([c for c in before if c not in after])
	metrics = saas_metrics(start_mrr, bridge["End"], len(before), len(after), churned, bridge)
	return {
		"start": start,
		"end": end,
		"start_customers": len(before),
		"end_customers": len(after),
		"churned_customers": churned,
		"new_customers": len([c for c in after if c not in before]),
		"bridge": bridge,
		**metrics,
	}
