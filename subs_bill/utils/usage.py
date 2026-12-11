"""Metered usage: recording it (desk, API, import) and finding what a period has to bill."""

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, getdate, now_datetime

from subs_bill.utils.catalog import get_plan

RECORDABLE = ("Trialing", "Active", "Past Due")


def plan_for_meter(subscription: str, meter: str) -> str | None:
	for plan in frappe.get_all(
		"SaaS Subscription Item", {"parent": subscription, "parenttype": "SaaS Subscription"}, pluck="plan"
	):
		p = get_plan(plan)
		if p.usage_type == "Metered" and p.meter == meter:
			return plan
	return None


def validate_record(doc):
	if not doc.is_new() and doc.invoiced and doc.has_value_changed("quantity"):
		frappe.throw(_("Usage {0} is already invoiced.").format(doc.name))
	status, start = frappe.db.get_value("SaaS Subscription", doc.subscription, ["status", "start_date"])
	if doc.is_new() and status not in RECORDABLE:
		frappe.throw(
			_("Subscription {0} is {1}: usage is only recorded on running subscriptions.").format(
				doc.subscription, _(status)
			)
		)
	doc.plan = plan_for_meter(doc.subscription, doc.meter)
	if not doc.plan:
		frappe.throw(_("Subscription {0} has no metered plan for {1}.").format(doc.subscription, doc.meter))
	doc.timestamp = get_datetime(doc.timestamp or now_datetime())
	if getdate(doc.timestamp) < getdate(start):
		frappe.throw(_("Usage cannot be before the subscription starts."))
	aggregation = frappe.get_cached_value("SaaS Meter", doc.meter, "aggregation")
	if flt(doc.quantity) < 0 and aggregation != "Sum":
		frappe.throw(_("Only Sum meters take negative corrections."))


def record(
	subscription: str,
	meter: str,
	quantity: float,
	timestamp=None,
	idempotency_key: str | None = None,
	source: str = "API",
) -> dict:
	"""Insert one usage record; a repeated idempotency key returns the first record instead."""
	if idempotency_key:
		existing = frappe.db.get_value("SaaS Usage Record", {"idempotency_key": idempotency_key})
		if existing:
			return {"name": existing, "duplicate": True}
	doc = frappe.get_doc(
		{
			"doctype": "SaaS Usage Record",
			"subscription": subscription,
			"meter": meter,
			"quantity": flt(quantity),
			"timestamp": get_datetime(timestamp) if timestamp else now_datetime(),
			"idempotency_key": idempotency_key or None,
			"source": source,
		}
	)
	doc.insert(ignore_permissions=True)
	return {"name": doc.name, "duplicate": False}


def unbilled(subscription: str, until, since=None) -> dict[str, list[dict]]:
	"""Uninvoiced usage up to the end of `until` (and after `since`), grouped by plan."""
	filters = {
		"subscription": subscription,
		"invoiced": 0,
		"timestamp": ("<", get_datetime(f"{getdate(until)} 23:59:59.999999")),
	}
	rows = frappe.get_all(
		"SaaS Usage Record",
		filters=filters,
		fields=["name", "plan", "meter", "quantity", "timestamp"],
		order_by="timestamp",
	)
	since = getdate(since) if since else None
	out: dict[str, list[dict]] = {}
	for row in rows:
		if since and getdate(row.timestamp) < since:
			continue
		out.setdefault(row.plan, []).append(row)
	return out


def period_usage(subscription: str, start, end) -> list[dict]:
	"""Usage per metered plan in a period so far (all records, invoiced or not), for previews and the portal."""
	from subs_bill.utils.calculations import aggregate_usage
	from subs_bill.utils.catalog import usage_amount

	rows = frappe.get_all(
		"SaaS Usage Record",
		filters={
			"subscription": subscription,
			"timestamp": (
				"between",
				[get_datetime(f"{getdate(start)} 00:00:00"), get_datetime(f"{getdate(end)} 23:59:59")],
			),
		},
		fields=["name", "plan", "meter", "quantity", "timestamp"],
	)
	by_plan: dict[str, list] = {}
	for row in rows:
		by_plan.setdefault(row.plan, []).append(row)
	out = []
	for plan in sorted(set(by_plan) | set(metered_plans(subscription))):
		p = get_plan(plan)
		used = aggregate_usage(
			by_plan.get(plan, []), frappe.get_cached_value("SaaS Meter", p.meter, "aggregation")
		)
		units, amount = usage_amount(plan, used)
		out.append(
			{
				"plan": plan,
				"meter": p.meter,
				"unit": frappe.get_cached_value("SaaS Meter", p.meter, "unit"),
				"used": used,
				"included": p.included_units,
				"billable": units,
				"amount": amount,
			}
		)
	return out


def metered_plans(subscription: str) -> list[str]:
	"""Metered plans on the subscription, so the usage panel shows before any usage arrives."""
	return [
		plan
		for plan in frappe.get_all(
			"SaaS Subscription Item",
			{"parent": subscription, "parenttype": "SaaS Subscription"},
			pluck="plan",
		)
		if get_plan(plan).usage_type == "Metered"
	]
