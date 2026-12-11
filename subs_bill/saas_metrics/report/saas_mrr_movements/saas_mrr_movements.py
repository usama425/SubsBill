# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from subs_bill.utils.metrics import company_currency, monthly_summaries
from subs_bill.utils.reports import currency_column, date_range

PARTS = ("New", "Expansion", "Reactivation", "Contraction", "Churn")


def execute(filters=None):
	start, end = date_range(frappe._dict(filters or {}))
	currency = company_currency()
	data = []
	for m in monthly_summaries(start, end):
		b = m["bridge"]
		data.append(
			{
				"month": m["start"].strftime("%b %Y"),
				"start_mrr": b["Start"],
				**{p.lower(): b[p] for p in PARTS},
				"net_new": b["Net New"],
				"end_mrr": b["End"],
				"customers": m["end_customers"],
				"new_customers": m["new_customers"],
				"churned_customers": m["churned_customers"],
				"currency": currency,
			}
		)
	columns = [
		{"fieldname": "month", "label": _("Month"), "fieldtype": "Data", "width": 100},
		currency_column("start_mrr", _("Start MRR")),
		*[currency_column(p.lower(), _(p), 110) for p in PARTS],
		currency_column("net_new", _("Net New MRR")),
		currency_column("end_mrr", _("End MRR")),
		{"fieldname": "customers", "label": _("Paying Customers"), "fieldtype": "Int", "width": 90},
		{"fieldname": "new_customers", "label": _("New"), "fieldtype": "Int", "width": 70},
		{"fieldname": "churned_customers", "label": _("Lost"), "fieldtype": "Int", "width": 70},
	]
	chart = {
		"data": {
			"labels": [r["month"] for r in data],
			"datasets": [
				{"name": _(p), "values": [r[p.lower()] for r in data], "chartType": "bar"} for p in PARTS
			]
			+ [{"name": _("End MRR"), "values": [r["end_mrr"] for r in data], "chartType": "line"}],
		},
		"type": "axis-mixed",
		"barOptions": {"stacked": 1},
		"colors": ["#16a34a", "#2563eb", "#0891b2", "#f97316", "#dc2626", "#0f766e"],
		"fieldtype": "Currency",
	}
	total = {p: sum(r[p.lower()] for r in data) for p in PARTS}
	summary = [
		{
			"label": _("Start MRR"),
			"value": data[0]["start_mrr"] if data else 0,
			"datatype": "Currency",
			"currency": currency,
		},
		{
			"label": _("Gained"),
			"value": total["New"] + total["Expansion"] + total["Reactivation"],
			"datatype": "Currency",
			"currency": currency,
			"indicator": "Green",
		},
		{
			"label": _("Lost"),
			"value": total["Contraction"] + total["Churn"],
			"datatype": "Currency",
			"currency": currency,
			"indicator": "Red",
		},
		{
			"label": _("End MRR"),
			"value": data[-1]["end_mrr"] if data else 0,
			"datatype": "Currency",
			"currency": currency,
			"indicator": "Blue",
		},
	]
	return columns, data, None, chart, summary
