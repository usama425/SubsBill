frappe.listview_settings["SaaS Billing Run"] = {
	get_indicator(doc) {
		const colors = { Queued: "gray", Running: "blue", Completed: "green", "Completed with Errors": "orange", Failed: "red" };
		return [__(doc.status), colors[doc.status] || "gray", `status,=,${doc.status}`];
	},
};
