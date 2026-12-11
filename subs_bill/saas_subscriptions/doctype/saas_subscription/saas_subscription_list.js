frappe.listview_settings["SaaS Subscription"] = {
	add_fields: ["status", "cancel_at_period_end"],
	get_indicator(doc) {
		if (doc.cancel_at_period_end && ["Active", "Past Due"].includes(doc.status)) {
			return [__("Cancelling"), "orange", "cancel_at_period_end,=,1"];
		}
		return subs_bill.indicator(doc.status);
	},
};
