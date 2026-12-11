// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("SaaS Billing Run", {
	refresh(frm) {
		if (!frm.is_new() && frm.doc.status === "Queued") {
			frm.add_custom_button(__("Run Now"), () =>
				frappe.xcall("subs_bill.api.run_billing", { run: frm.doc.name }).then((msg) => {
					frappe.show_alert({ message: msg, indicator: "blue" });
					setTimeout(() => frm.reload_doc(), 3000);
				})
			).addClass("btn-primary");
		}
	},
});
