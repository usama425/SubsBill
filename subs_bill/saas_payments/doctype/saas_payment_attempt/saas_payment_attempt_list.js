frappe.listview_settings["SaaS Payment Attempt"] = {
	get_indicator(doc) {
		return subs_bill.indicator(doc.status);
	},
};
