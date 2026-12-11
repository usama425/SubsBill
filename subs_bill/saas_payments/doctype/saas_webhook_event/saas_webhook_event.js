// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("SaaS Webhook Event", {
	refresh(frm) {
		if (["Failed", "Received"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Process Again"), () =>
				frappe.xcall("subs_bill.api.reprocess_webhook", { event: frm.doc.name }).then((status) => {
					frappe.show_alert({ message: __("Event {0}", [__(status)]), indicator: status === "Processed" ? "green" : "orange" });
					frm.reload_doc();
				})
			);
		}
	},
});
