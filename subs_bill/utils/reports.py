"""Data shared by the reports and the SaaS Metrics page."""

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import flt, getdate

from subs_bill.utils import calculations as calc
from subs_bill.utils.metrics import company_currency, exchange_rate, monthly_summaries, movements, summary
from subs_bill.utils.settings import today


def currency_column(fieldname: str, label: str, width: int = 120) -> dict:
	return {
		"fieldname": fieldname,
		"label": label,
		"fieldtype": "Currency",
		"options": "currency",
		"width": width,
	}


def subscription_lives() -> list[dict]:
	"""One row per subscription that ever had MRR: when it started paying, when it stopped, its first MRR.

	Built from the movement ledger, so a cancelled and later reactivated subscription counts from its
	first payment and is live again after the reactivation.
	"""
	lives: dict[str, dict] = {}
	for m in movements():
		life = lives.setdefault(
			m["subscription"],
			{
				"subscription": m["subscription"],
				"customer": m["customer"],
				"start": None,
				"end": None,
				"mrr": 0.0,
				"level": 0.0,
			},
		)
		life["level"] = calc.money(life["level"] + flt(m["amount"]))
		if m["movement_type"] == "New":
			life["start"] = m["posting_date"]
			life["mrr"] = flt(m["amount"])
		elif m["movement_type"] == "Churn" and life["level"] <= 0:
			life["end"] = m["posting_date"]
		elif m["movement_type"] == "Reactivation":
			life["end"] = None
	return [life for life in lives.values() if life["start"]]


def mrr_by_plan() -> list[dict]:
	"""Live MRR per plan in the company currency (today's rate)."""
	rows = frappe.db.sql(
		"""select i.plan, p.product, p.billing_interval, s.currency, count(distinct s.name) as subscriptions,
			sum(i.quantity) as quantity, sum(i.mrr) as mrr
		from `tabSaaS Subscription Item` i
		join `tabSaaS Subscription` s on s.name = i.parent and i.parenttype = 'SaaS Subscription'
		join `tabSaaS Plan` p on p.name = i.plan
		where s.status in ('Active', 'Past Due')
		group by i.plan, p.product, p.billing_interval, s.currency""",
		as_dict=True,
	)
	for row in rows:
		row.mrr = calc.money(flt(row.mrr) * exchange_rate(row.currency))
	return sorted(rows, key=lambda r: -r.mrr)


def dashboard_data() -> dict:
	day = today()
	last30 = summary(day - timedelta(days=29), day)
	counts = dict(frappe.db.sql("select status, count(*) from `tabSaaS Subscription` group by status"))
	dunning = frappe.db.sql(
		"select count(*), coalesce(sum(amount_due), 0) from `tabSaaS Dunning Case` where status = 'Open'"
	)[0]
	failed = frappe.db.count(
		"SaaS Payment Attempt", {"status": "Failed", "attempted_on": (">=", day - timedelta(days=29))}
	)
	months = monthly_summaries(calc.add_months(calc.month_start(day), -11), day)
	renewals = frappe.get_all(
		"SaaS Subscription",
		filters={
			"status": ("in", ("Trialing", "Active", "Past Due")),
			"next_invoice_date": ("between", (day, day + timedelta(days=7))),
		},
		fields=[
			"name",
			"customer_name",
			"next_invoice_date",
			"plan_summary",
			"status",
			"cancel_at_period_end",
		],
		order_by="next_invoice_date",
		limit=10,
	)
	recent = frappe.get_all(
		"SaaS MRR Movement",
		fields=["posting_date", "subscription", "customer", "movement_type", "amount"],
		order_by="posting_date desc, creation desc",
		limit=12,
	)
	return {
		"currency": company_currency(),
		"kpis": {
			"mrr": last30["mrr"],
			"arr": last30["arr"],
			"customers": last30["end_customers"],
			"arpu": last30["arpu"],
			"active": counts.get("Active", 0),
			"trialing": counts.get("Trialing", 0),
			"past_due": counts.get("Past Due", 0),
			"net_new": last30["bridge"]["Net New"],
			"customer_churn": last30["customer_churn_rate"],
			"revenue_churn": last30["revenue_churn_rate"],
			"nrr": last30["net_revenue_retention"],
			"quick_ratio": last30["quick_ratio"],
			"ltv": last30["ltv"],
			"dunning_cases": dunning[0],
			"dunning_amount": flt(dunning[1]),
			"failed_30d": failed,
		},
		"months": [
			{
				"label": m["start"].strftime("%b %Y"),
				"start": m["bridge"]["Start"],
				"end": m["bridge"]["End"],
				**{k: m["bridge"][k] for k in ("New", "Expansion", "Reactivation", "Contraction", "Churn")},
			}
			for m in months
		],
		"plans": mrr_by_plan()[:8],
		"renewals": renewals,
		"recent": recent,
		"bridge_30": last30["bridge"],
		"labels": {k: _(k) for k in ("New", "Expansion", "Reactivation", "Contraction", "Churn")},
	}


def date_range(filters, default_days: int = 365):
	end = getdate(filters.get("to_date") or today())
	start = getdate(filters.get("from_date") or (end - timedelta(days=default_days)))
	if start > end:
		frappe.throw(_("From is after To."))
	return start, end
