# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import get_datetime

from subs_bill.utils import calculations as calc
from subs_bill.utils.catalog import get_plan, usage_amount
from subs_bill.utils.reports import date_range


def execute(filters=None):
	f = frappe._dict(filters or {})
	start, end = date_range(f, 30)
	conditions = {
		"timestamp": ("between", (get_datetime(f"{start} 00:00:00"), get_datetime(f"{end} 23:59:59")))
	}
	if f.meter:
		conditions["meter"] = f.meter
	if f.customer:
		conditions["customer"] = f.customer
	rows = frappe.get_all(
		"SaaS Usage Record",
		filters=conditions,
		fields=["name", "subscription", "customer", "meter", "plan", "quantity", "timestamp", "invoiced"],
		order_by="timestamp",
	)
	groups: dict[tuple, list] = {}
	for r in rows:
		groups.setdefault((r.subscription, r.customer, r.plan, r.meter), []).append(r)
	data = []
	for (subscription, customer, plan, meter), records in sorted(
		groups.items(), key=lambda kv: (kv[0][1] or "", kv[0][3])
	):
		m = frappe.get_cached_doc("SaaS Meter", meter)
		used = calc.aggregate_usage(records, m.aggregation)
		billable, amount = usage_amount(plan, used) if plan else (used, 0)
		data.append(
			{
				"customer": customer,
				"subscription": subscription,
				"meter": meter,
				"aggregation": m.aggregation,
				"records": len(records),
				"used": used,
				"unit": m.unit,
				"included": get_plan(plan).included_units if plan else 0,
				"billable": billable,
				"amount": amount,
				"invoiced": sum(1 for r in records if r.invoiced),
				"currency": get_plan(plan).currency if plan else None,
			}
		)
	columns = [
		{
			"fieldname": "customer",
			"label": _("Customer"),
			"fieldtype": "Link",
			"options": "Customer",
			"width": 170,
		},
		{
			"fieldname": "subscription",
			"label": _("Subscription"),
			"fieldtype": "Link",
			"options": "SaaS Subscription",
			"width": 110,
		},
		{
			"fieldname": "meter",
			"label": _("Meter"),
			"fieldtype": "Link",
			"options": "SaaS Meter",
			"width": 130,
		},
		{"fieldname": "aggregation", "label": _("Combined By"), "fieldtype": "Data", "width": 90},
		{"fieldname": "records", "label": _("Records"), "fieldtype": "Int", "width": 80},
		{"fieldname": "used", "label": _("Used"), "fieldtype": "Float", "width": 100},
		{"fieldname": "unit", "label": _("Unit"), "fieldtype": "Data", "width": 80},
		{"fieldname": "included", "label": _("Included"), "fieldtype": "Float", "width": 90},
		{"fieldname": "billable", "label": _("Billable"), "fieldtype": "Float", "width": 90},
		{
			"fieldname": "amount",
			"label": _("Amount"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 110,
		},
		{"fieldname": "invoiced", "label": _("Records Invoiced"), "fieldtype": "Int", "width": 110},
	]
	return (
		columns,
		data,
		_(
			"Usage combined over the whole date range. Invoices combine it per billing period, so amounts can differ for Max and Last meters."
		),
	)
