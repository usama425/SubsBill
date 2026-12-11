# Copyright (c) 2026, Usama Abdullah and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint

from subs_bill.utils import calculations as calc
from subs_bill.utils.reports import subscription_lives
from subs_bill.utils.settings import today


def execute(filters=None):
	f = frappe._dict(filters or {})
	months = min(max(cint(f.months) or 12, 1), 36)
	by_revenue = f.measure == "Revenue"
	rows = calc.cohort_matrix(subscription_lives(), today(), months, by_revenue=by_revenue)
	data = []
	for row in rows:
		out = {"cohort": row["cohort"].strftime("%b %Y"), "size": row["size"], "base": row["base"]}
		for age in range(months):
			if age in row:
				out[f"m{age}"] = row[age]
		data.append(out)
	columns = [
		{"fieldname": "cohort", "label": _("Cohort"), "fieldtype": "Data", "width": 100},
		{"fieldname": "size", "label": _("Customers"), "fieldtype": "Int", "width": 90},
	]
	if by_revenue:
		columns.append(
			{
				"fieldname": "base",
				"label": _("Starting MRR"),
				"fieldtype": "Float",
				"precision": 2,
				"width": 110,
			}
		)
	columns += [
		{"fieldname": f"m{age}", "label": _("Month {0}").format(age), "fieldtype": "Percent", "width": 85}
		for age in range(months)
	]
	message = _(
		"Each row is the subscriptions that started paying in that month; each column the share still paying (by count or by starting MRR) at the end of month N."
	)
	return columns, data, message
