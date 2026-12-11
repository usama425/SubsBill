# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import cint

from subs_bill.utils.billing import preview
from subs_bill.utils.catalog import get_plan
from subs_bill.utils.settings import today


def execute(filters=None):
	f = frappe._dict(filters or {})
	day = today()
	until = day + timedelta(days=min(max(cint(f.days) or 30, 1), 366))
	data = []
	for name in frappe.get_all(
		"SaaS Subscription",
		filters={
			"status": ("in", ("Trialing", "Active", "Past Due")),
			"next_invoice_date": ("between", (day, until)),
		},
		order_by="next_invoice_date",
		pluck="name",
	):
		sub = frappe.get_doc("SaaS Subscription", name)
		if f.product and not any(get_plan(r.plan).product == f.product for r in sub.items):
			continue
		p = preview(sub)
		data.append(
			{
				"subscription": sub.name,
				"customer": sub.customer,
				"customer_name": sub.customer_name,
				"plans": sub.plan_summary,
				"status": sub.status,
				"next_invoice_date": sub.next_invoice_date,
				"event": _("Ends")
				if sub.cancel_at_period_end
				else (_("Trial ends") if sub.status == "Trialing" else _("Renews")),
				"expected": p.get("total") or 0,
				"collection": _("Card") if sub.payment_method else _("Invoice"),
				"currency": sub.currency,
			}
		)
	columns = [
		{
			"fieldname": "subscription",
			"label": _("Subscription"),
			"fieldtype": "Link",
			"options": "SaaS Subscription",
			"width": 110,
		},
		{"fieldname": "customer_name", "label": _("Customer"), "fieldtype": "Data", "width": 180},
		{"fieldname": "plans", "label": _("Plans"), "fieldtype": "Data", "width": 180},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 90},
		{"fieldname": "next_invoice_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "event", "label": _("What"), "fieldtype": "Data", "width": 90},
		{
			"fieldname": "expected",
			"label": _("Expected (before tax)"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 140,
		},
		{"fieldname": "collection", "label": _("Collected By"), "fieldtype": "Data", "width": 90},
	]
	return columns, data
