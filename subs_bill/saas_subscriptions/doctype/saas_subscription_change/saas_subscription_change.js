// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("SaaS Subscription Change", {
	setup(frm) {
		frm.set_query("subscription", () => ({ filters: { status: ["in", ["Trialing", "Active", "Past Due"]] } }));
		frm.set_query("current_plan", () => ({ filters: { name: ["in", frm.__plans || []] } }));
		frm.set_query("new_plan", () => ({ filters: { is_active: 1, currency: frm.doc.currency } }));
	},

	refresh(frm) {
		load_plans(frm);
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.set_intro(
				frm.doc.net_amount > 0
					? __("Submitting charges {0} for the rest of this period.", [format_currency(frm.doc.net_amount, frm.doc.currency)])
					: frm.doc.net_amount < 0
						? __("Submitting credits {0} for unused time.", [format_currency(-frm.doc.net_amount, frm.doc.currency)])
						: __("No proration: the change applies on {0}.", [frappe.datetime.str_to_user(frm.doc.effective_date)]),
				"blue"
			);
		}
		if (frm.doc.status === "Scheduled") {
			frm.set_intro(__("Waits for {0}, the end of the current period.", [frappe.datetime.str_to_user(frm.doc.effective_date)]), "orange");
		}
	},

	subscription(frm) {
		load_plans(frm);
	},
});

function load_plans(frm) {
	if (!frm.doc.subscription) return;
	frappe.db.get_doc("SaaS Subscription", frm.doc.subscription).then((sub) => {
		frm.__plans = (sub.items || []).map((r) => r.plan);
		if (frm.is_new() && !frm.doc.current_plan && frm.__plans.length) frm.set_value("current_plan", frm.__plans[0]);
	});
}
