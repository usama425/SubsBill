"""The MRR movement ledger and the daily metrics snapshot.

Every change of a subscription's MRR is written as a movement in the company currency at the rate of
that day. MRR on any date is then the sum of the movements up to it, so reports can rebuild history.
"""

from datetime import timedelta

import frappe
from frappe.utils import flt, getdate, nowdate

from subs_bill.utils import calculations as calc
from subs_bill.utils.settings import get_company, request_cache, today

LIVE = ("Trialing", "Active", "Past Due")


def company_currency() -> str:
	cache = request_cache("company_currency")
	if "value" not in cache:
		cache["value"] = frappe.get_cached_value("Company", get_company(), "default_currency")
	return cache["value"]


def exchange_rate(currency: str, day=None) -> float:
	target = company_currency()
	if not currency or currency == target:
		return 1.0
	from erpnext.setup.utils import get_exchange_rate

	return flt(get_exchange_rate(currency, target, getdate(day or nowdate()))) or 1.0


def record_mrr_change(sub, before: float, after: float, ever_paid: bool):
	"""Log the movement between two MRR values of a subscription (in its own currency)."""
	movement = calc.classify_mrr_change(before, after, ever_paid)
	if not movement:
		return None
	day = getdate(sub.flags.mrr_date or today())
	rate = exchange_rate(sub.currency, day)
	source = sub.flags.mrr_source or ("SaaS Subscription", sub.name)
	doc = frappe.get_doc(
		{
			"doctype": "SaaS MRR Movement",
			"posting_date": day,
			"subscription": sub.name,
			"customer": sub.customer,
			"movement_type": movement,
			"currency": sub.currency,
			"amount_in_currency": calc.money(after - before),
			"exchange_rate": rate,
			"company_currency": company_currency(),
			"amount": calc.money((after - before) * rate),
			"mrr_before": calc.money(before * rate),
			"mrr_after": calc.money(after * rate),
			"source_doctype": source[0],
			"source_name": source[1],
			"note": sub.flags.mrr_note,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def movements(until=None, customer: str | None = None) -> list[dict]:
	"""The ledger up to a date (all of it by default), oldest first."""
	filters = {}
	if until:
		filters["posting_date"] = ("<=", getdate(until))
	if customer:
		filters["customer"] = customer
	rows = frappe.get_all(
		"SaaS MRR Movement",
		filters=filters,
		fields=["posting_date", "customer", "subscription", "amount", "movement_type"],
		order_by="posting_date, creation",
	)
	for row in rows:
		row["posting_date"] = getdate(row["posting_date"])
	return rows


def summary(start, end) -> dict:
	return calc.period_summary(movements(until=end), getdate(start), getdate(end))


def monthly_summaries(from_date, to_date) -> list[dict]:
	"""period_summary for each calendar month touching [from_date, to_date]."""
	ledger = movements(until=to_date)
	out = []
	month = calc.month_start(getdate(from_date))
	last = getdate(to_date)
	while month <= last:
		end = calc.add_months(month, 1) - timedelta(days=1)
		out.append(calc.period_summary(ledger, month, min(end, last)))
		month = calc.add_months(month, 1)
	return out


def take_snapshot(day=None) -> str:
	"""Store today's MRR, counts and trailing 30-day metrics (one snapshot per day, replaced on rerun)."""
	day = getdate(day or today())
	s = calc.period_summary(movements(until=day), day - timedelta(days=29), day)
	counts = dict(
		frappe.db.sql(
			"select status, count(*) from `tabSaaS Subscription` where status in %s group by status", [LIVE]
		)
	)
	b = s["bridge"]
	values = {
		"currency": company_currency(),
		"mrr": s["mrr"],
		"arr": s["arr"],
		"active_subscriptions": counts.get("Active", 0) + counts.get("Past Due", 0),
		"trialing_subscriptions": counts.get("Trialing", 0),
		"paying_customers": s["end_customers"],
		"arpu": s["arpu"],
		"new_mrr": b["New"],
		"expansion_mrr": b["Expansion"],
		"reactivation_mrr": b["Reactivation"],
		"contraction_mrr": b["Contraction"],
		"churned_mrr": b["Churn"],
		"net_new_mrr": b["Net New"],
		"customer_churn_rate": s["customer_churn_rate"],
		"revenue_churn_rate": s["revenue_churn_rate"],
		"net_revenue_retention": s["net_revenue_retention"],
		"ltv": s["ltv"],
		"quick_ratio": s["quick_ratio"],
	}
	name = frappe.db.get_value("SaaS Metrics Snapshot", {"snapshot_date": day})
	doc = frappe.get_doc("SaaS Metrics Snapshot", name) if name else frappe.new_doc("SaaS Metrics Snapshot")
	doc.snapshot_date = day
	doc.update(values)
	doc.save(ignore_permissions=True)
	return doc.name


def rebuild_subscription_mrr(subscription: str) -> float:
	"""MRR of a subscription according to the ledger (in the company currency), for checks."""
	return calc.money(
		frappe.db.sql(
			"select coalesce(sum(amount), 0) from `tabSaaS MRR Movement` where subscription = %s",
			subscription,
		)[0][0]
	)
