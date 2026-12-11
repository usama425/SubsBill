# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from subs_bill.utils.metrics import company_currency
from subs_bill.utils.reports import currency_column, mrr_by_plan


def execute(filters=None):
	f = frappe._dict(filters or {})
	currency = company_currency()
	rows = [r for r in mrr_by_plan() if not f.product or r.product == f.product]
	total = sum(r.mrr for r in rows) or 1
	data = [
		{
			"plan": r.plan,
			"product": r.product,
			"billing_interval": r.billing_interval,
			"subscriptions": r.subscriptions,
			"quantity": r.quantity,
			"mrr": r.mrr,
			"arr": r.mrr * 12,
			"share": round(r.mrr / total * 100, 1),
			"currency": currency,
		}
		for r in rows
	]
	columns = [
		{"fieldname": "plan", "label": _("Plan"), "fieldtype": "Link", "options": "SaaS Plan", "width": 160},
		{
			"fieldname": "product",
			"label": _("Product"),
			"fieldtype": "Link",
			"options": "SaaS Product",
			"width": 140,
		},
		{"fieldname": "billing_interval", "label": _("Billed"), "fieldtype": "Data", "width": 80},
		{"fieldname": "subscriptions", "label": _("Subscriptions"), "fieldtype": "Int", "width": 100},
		{"fieldname": "quantity", "label": _("Seats / Units"), "fieldtype": "Float", "width": 100},
		currency_column("mrr", _("MRR")),
		currency_column("arr", _("ARR"), 130),
		{"fieldname": "share", "label": _("Share %"), "fieldtype": "Percent", "width": 80},
	]
	chart = {
		"data": {
			"labels": [r["plan"] for r in data[:10]],
			"datasets": [{"values": [r["mrr"] for r in data[:10]]}],
		},
		"type": "pie",
		"fieldtype": "Currency",
	}
	return (
		columns,
		data,
		_("Licensed MRR of active and past-due subscriptions, before coupons, at today's exchange rates."),
		chart,
	)
