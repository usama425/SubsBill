frappe.query_reports["SaaS Cohort Retention"] = {
	filters: [
		{ fieldname: "months", label: __("Cohorts"), fieldtype: "Int", default: 12 },
		{ fieldname: "measure", label: __("Measure"), fieldtype: "Select", options: "Customers\nRevenue", default: "Customers" },
	],
};
