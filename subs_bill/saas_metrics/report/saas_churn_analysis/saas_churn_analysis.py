# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from subs_bill.utils.metrics import company_currency
from subs_bill.utils.reports import currency_column, date_range


def execute(filters=None):
	start, end = date_range(frappe._dict(filters or {}))
	currency = company_currency()
	rows = frappe.db.sql(
		"""select coalesce(s.cancellation_reason, %(none)s) as reason, r.is_voluntary,
			count(distinct m.subscription) as subscriptions, sum(-m.amount) as lost_mrr,
			avg(datediff(m.posting_date, s.start_date)) as avg_days
		from `tabSaaS MRR Movement` m
		join `tabSaaS Subscription` s on s.name = m.subscription
		left join `tabSaaS Cancellation Reason` r on r.name = s.cancellation_reason
		where m.movement_type = 'Churn' and m.posting_date between %(start)s and %(end)s
			and s.status = 'Cancelled'
		group by coalesce(s.cancellation_reason, %(none)s), r.is_voluntary
		order by lost_mrr desc""",
		{"start": start, "end": end, "none": _("(no reason)")},
		as_dict=True,
	)
	total = sum(flt(r.lost_mrr) for r in rows) or 1
	data = [
		{
			"reason": r.reason,
			"kind": _("Voluntary")
			if r.is_voluntary
			else (_("Involuntary") if r.is_voluntary is not None else ""),
			"subscriptions": r.subscriptions,
			"lost_mrr": flt(r.lost_mrr),
			"share": round(flt(r.lost_mrr) / total * 100, 1),
			"avg_months": round(flt(r.avg_days) / 30.4, 1),
			"currency": currency,
		}
		for r in rows
	]
	columns = [
		{"fieldname": "reason", "label": _("Reason"), "fieldtype": "Data", "width": 220},
		{"fieldname": "kind", "label": _("Churn"), "fieldtype": "Data", "width": 100},
		{"fieldname": "subscriptions", "label": _("Subscriptions"), "fieldtype": "Int", "width": 100},
		currency_column("lost_mrr", _("Lost MRR")),
		{"fieldname": "share", "label": _("Share %"), "fieldtype": "Percent", "width": 80},
		{
			"fieldname": "avg_months",
			"label": _("Average Lifetime (months)"),
			"fieldtype": "Float",
			"precision": 1,
			"width": 150,
		},
	]
	chart = {
		"data": {
			"labels": [r["reason"] for r in data],
			"datasets": [{"name": _("Lost MRR"), "values": [r["lost_mrr"] for r in data]}],
		},
		"type": "bar",
		"colors": ["#dc2626"],
		"fieldtype": "Currency",
	}
	return (
		columns,
		data,
		_("Subscriptions cancelled in the period, by the reason given. Pauses are not counted here."),
		chart,
	)
