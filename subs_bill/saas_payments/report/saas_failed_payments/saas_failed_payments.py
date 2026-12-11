# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import add_days, flt

from subs_bill.utils.reports import date_range


def execute(filters=None):
	start, end = date_range(frappe._dict(filters or {}), 90)
	attempts = frappe.get_all(
		"SaaS Payment Attempt",
		filters={"attempted_on": ("between", (start, add_days(end, 1))), "status": "Failed"},
		fields=[
			"name",
			"sales_invoice",
			"subscription",
			"customer",
			"amount",
			"currency",
			"attempted_on",
			"attempt_no",
			"failure_code",
			"failure_message",
		],
		order_by="attempted_on desc",
	)
	invoices = {a.sales_invoice for a in attempts}
	outstanding = dict(
		frappe.get_all(
			"Sales Invoice",
			{"name": ("in", list(invoices) or [""])},
			["name", "outstanding_amount"],
			as_list=True,
		)
	)
	cases = {
		c.sales_invoice: c
		for c in frappe.get_all(
			"SaaS Dunning Case",
			{"sales_invoice": ("in", list(invoices) or [""])},
			["name", "sales_invoice", "status"],
		)
	}
	data = []
	for a in attempts:
		case = cases.get(a.sales_invoice)
		data.append(
			{
				**a,
				"outcome": _("Recovered")
				if flt(outstanding.get(a.sales_invoice)) <= 0
				else (_(case.status) if case else _("Open")),
				"dunning_case": case.name if case else None,
			}
		)
	recovered = len({d["sales_invoice"] for d in data if d["outcome"] == _("Recovered")})
	columns = [
		{"fieldname": "attempted_on", "label": _("When"), "fieldtype": "Datetime", "width": 150},
		{
			"fieldname": "customer",
			"label": _("Customer"),
			"fieldtype": "Link",
			"options": "Customer",
			"width": 160,
		},
		{
			"fieldname": "subscription",
			"label": _("Subscription"),
			"fieldtype": "Link",
			"options": "SaaS Subscription",
			"width": 110,
		},
		{
			"fieldname": "sales_invoice",
			"label": _("Invoice"),
			"fieldtype": "Link",
			"options": "Sales Invoice",
			"width": 140,
		},
		{
			"fieldname": "amount",
			"label": _("Amount"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 110,
		},
		{"fieldname": "attempt_no", "label": _("Try"), "fieldtype": "Int", "width": 50},
		{"fieldname": "failure_code", "label": _("Code"), "fieldtype": "Data", "width": 130},
		{"fieldname": "failure_message", "label": _("Message"), "fieldtype": "Data", "width": 220},
		{
			"fieldname": "dunning_case",
			"label": _("Dunning"),
			"fieldtype": "Link",
			"options": "SaaS Dunning Case",
			"width": 100,
		},
		{"fieldname": "outcome", "label": _("Outcome"), "fieldtype": "Data", "width": 100},
	]
	summary = [
		{"label": _("Failed attempts"), "value": len(data), "datatype": "Int", "indicator": "Red"},
		{"label": _("Invoices affected"), "value": len(invoices), "datatype": "Int"},
		{"label": _("Recovered"), "value": recovered, "datatype": "Int", "indicator": "Green"},
		{
			"label": _("Recovery rate"),
			"value": round(recovered / len(invoices) * 100, 1) if invoices else 0,
			"datatype": "Percent",
		},
	]
	return columns, data, None, None, summary
