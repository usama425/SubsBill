// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("SubsBill Settings", {
	setup(frm) {
		frm.set_query("stripe_account", () => ({ filters: { company: frm.doc.company, is_group: 0, account_type: ["in", ["Bank", "Cash"]] } }));
		frm.set_query("cost_center", () => ({ filters: { company: frm.doc.company, is_group: 0 } }));
		frm.set_query("taxes_and_charges", () => ({ filters: { company: frm.doc.company } }));
		frm.set_query("customer_group", () => ({ filters: { is_group: 0 } }));
		frm.set_query("territory", () => ({ filters: { is_group: 0 } }));
	},

	refresh(frm) {
		const webhook = `${window.location.origin}/api/method/subs_bill.api.stripe_webhook`;
		frm.set_df_property("stripe_webhook_secret", "description", __("Stripe webhook endpoint: {0}", [`<code>${webhook}</code>`]));
		frm.add_custom_button(__("Run Billing Now"), () =>
			frappe.xcall("subs_bill.api.run_billing").then((msg) => frappe.show_alert({ message: msg, indicator: "blue" }))
		);
		frm.add_custom_button(__("Load Demo Data"), () =>
			frappe.confirm(
				__("Add a demo product with plans, coupons and 16 customers, and play the last months of billing through? Real Sales Invoices and Payment Entries are made in {0}.", [frm.doc.company]),
				() => frappe.xcall("subs_bill.utils.demo.load").then((msg) => frappe.msgprint(msg))
			)
		);
		frm.add_custom_button(__("Pricing Page"), () => window.open("/pricing"));
	},
});
