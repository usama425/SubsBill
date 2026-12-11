frappe.query_reports["SaaS Upcoming Renewals"] = {
	filters: [
		{ fieldname: "days", label: __("Next (days)"), fieldtype: "Int", default: 30 },
		{ fieldname: "product", label: __("Product"), fieldtype: "Link", options: "SaaS Product" },
	],
};
