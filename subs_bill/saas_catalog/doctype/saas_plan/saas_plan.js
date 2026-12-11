// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("SaaS Plan", {
	onload(frm) {
		if (frm.is_new() && !frm.doc.currency) {
			frappe.db.get_single_value("SubsBill Settings", "default_currency").then((c) => c && frm.set_value("currency", c));
		}
	},

	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("Try a Quantity"), () => {
			frappe.prompt(
				[{ fieldname: "quantity", fieldtype: "Float", label: frm.doc.usage_type === "Metered" ? __("Usage") : __("Quantity"), reqd: 1, default: 10 }],
				(v) =>
					frappe.xcall("subs_bill.api.price_preview", { plan: frm.doc.name, quantity: v.quantity }).then((r) => {
						const billable = r.billable != null ? ` (${__("{0} billable", [format_number(r.billable)])})` : "";
						frappe.msgprint(__("{0} costs {1} per period{2}.", [format_number(v.quantity), format_currency(r.amount, r.currency), billable]));
					}),
				__("Price for a Quantity"),
				__("Show")
			);
		});
		frm.add_custom_button(__("Subscriptions"), () =>
			frappe.set_route("List", "SaaS Subscription", { status: ["in", ["Trialing", "Active", "Past Due"]] })
		);
	},

	product(frm) {
		if (frm.doc.product && !frm.doc.item) {
			frappe.db.get_value("SaaS Product", frm.doc.product, "item").then((r) => r.message && frm.set_df_property("item", "placeholder", r.message.item));
		}
	},
});
