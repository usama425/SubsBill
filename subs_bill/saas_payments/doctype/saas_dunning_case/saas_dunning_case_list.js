frappe.listview_settings["SaaS Dunning Case"] = {
	get_indicator(doc) {
		return subs_bill.indicator(doc.status);
	},
};
