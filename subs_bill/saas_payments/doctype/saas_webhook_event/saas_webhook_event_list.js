frappe.listview_settings["SaaS Webhook Event"] = {
	get_indicator(doc) {
		return subs_bill.indicator(doc.status);
	},
};
