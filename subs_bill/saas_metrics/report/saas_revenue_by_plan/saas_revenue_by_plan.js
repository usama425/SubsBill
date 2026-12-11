frappe.query_reports["SaaS Revenue by Plan"] = {
	filters: [
		{ fieldname: "product", label: __("Product"), fieldtype: "Link", options: "SaaS Product" },
	],
};
