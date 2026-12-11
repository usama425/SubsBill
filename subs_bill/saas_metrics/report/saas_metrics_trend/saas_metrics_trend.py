# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from subs_bill.utils.metrics import company_currency, monthly_summaries
from subs_bill.utils.reports import currency_column, date_range


def execute(filters=None):
	start, end = date_range(frappe._dict(filters or {}))
	currency = company_currency()
	data = [
		{
			"month": m["start"].strftime("%b %Y"),
			"mrr": m["mrr"],
			"arr": m["arr"],
			"customers": m["end_customers"],
			"arpu": m["arpu"],
			"customer_churn_rate": m["customer_churn_rate"],
			"revenue_churn_rate": m["revenue_churn_rate"],
			"net_revenue_retention": m["net_revenue_retention"],
			"quick_ratio": m["quick_ratio"],
			"ltv": m["ltv"],
			"currency": currency,
		}
		for m in monthly_summaries(start, end)
	]
	columns = [
		{"fieldname": "month", "label": _("Month"), "fieldtype": "Data", "width": 100},
		currency_column("mrr", _("MRR")),
		currency_column("arr", _("ARR"), 130),
		{"fieldname": "customers", "label": _("Paying Customers"), "fieldtype": "Int", "width": 100},
		currency_column("arpu", _("ARPU"), 100),
		{
			"fieldname": "customer_churn_rate",
			"label": _("Customer Churn %"),
			"fieldtype": "Percent",
			"width": 110,
		},
		{
			"fieldname": "revenue_churn_rate",
			"label": _("Revenue Churn %"),
			"fieldtype": "Percent",
			"width": 110,
		},
		{
			"fieldname": "net_revenue_retention",
			"label": _("Net Revenue Retention %"),
			"fieldtype": "Percent",
			"width": 130,
		},
		{
			"fieldname": "quick_ratio",
			"label": _("Quick Ratio"),
			"fieldtype": "Float",
			"precision": 2,
			"width": 90,
		},
		currency_column("ltv", _("LTV")),
	]
	chart = {
		"data": {
			"labels": [r["month"] for r in data],
			"datasets": [{"name": _("MRR"), "values": [r["mrr"] for r in data]}],
		},
		"type": "line",
		"colors": ["#0f766e"],
		"fieldtype": "Currency",
	}
	return (
		columns,
		data,
		_(
			"Churn and retention are per month: churn counts customers paying at the start of the month and not at its end."
		),
		chart,
	)
