// Copyright (c) 2026, Usama Abdullah and contributors
// For license information, please see license.txt

frappe.ui.form.on("SaaS Subscription", {
	setup(frm) {
		frm.set_query("payment_method", () => ({ filters: { customer: frm.doc.customer, status: "Active" } }));
		frm.set_query("plan", "items", () => ({ filters: { is_active: 1, currency: frm.doc.currency } }));
		frm.set_query("dunning_policy", () => ({ filters: { is_active: 1 } }));
		frm.set_query("coupon", () => ({ filters: { is_active: 1 } }));
	},

	onload(frm) {
		if (frm.is_new() && !frm.doc.currency) {
			frappe.db.get_single_value("SubsBill Settings", "default_currency").then((c) => c && frm.set_value("currency", c));
		}
	},

	refresh(frm) {
		if (frm.is_new()) return;
		const s = frm.doc.status;
		const run = (method, args, message) =>
			frappe
				.call({ method: `subs_bill.api.${method}`, args: { subscription: frm.doc.name, ...(args || {}) }, freeze: true })
				.then((r) => {
					if (message) frappe.show_alert({ message, indicator: "green" });
					frm.reload_doc();
					return r.message;
				});

		if (["Draft", "Incomplete"].includes(s)) {
			frm.add_custom_button(__("Activate"), () =>
				frappe.confirm(__("Start the subscription now? Without a trial the first invoice is made at once."), () =>
					run("activate", {}, __("Subscription started")).then((r) => r && r.invoice && frappe.show_alert(__("Invoice {0} created", [r.invoice])))
				)
			).addClass("btn-primary");
		}
		if (["Trialing", "Active", "Past Due"].includes(s)) {
			frm.add_custom_button(__("Change Plan"), () => {
				frappe.new_doc("SaaS Subscription Change", { subscription: frm.doc.name, current_plan: frm.doc.items[0].plan });
			});
			if (!frm.doc.cancel_at_period_end) {
				frm.add_custom_button(__("Cancel"), () => cancel_dialog(frm, run), __("Actions"));
			} else {
				frm.add_custom_button(__("Undo Cancellation"), () => run("undo_cancel", {}, __("The subscription keeps running")), __("Actions"));
			}
			if (s !== "Trialing") {
				frm.add_custom_button(__("Pause"), () => {
					frappe.prompt(
						[{ fieldname: "resume_on", fieldtype: "Date", label: __("Resume On"), description: __("Empty: until resumed by hand.") }],
						(v) => run("pause", v, __("Paused")),
						__("Pause Subscription"),
						__("Pause")
					);
				}, __("Actions"));
			}
			frm.add_custom_button(__("Bill Now"), () => run("bill_now", {}, __("Billing done")), __("Actions"));
			frm.add_custom_button(__("Add a One-off Charge"), () => {
				frappe.prompt(
					[
						{ fieldname: "description", fieldtype: "Data", label: __("Description"), reqd: 1 },
						{ fieldname: "amount", fieldtype: "Currency", label: __("Amount"), options: frm.doc.currency, reqd: 1 },
						{ fieldname: "item", fieldtype: "Link", options: "Item", label: __("Item") },
					],
					(v) => run("add_charge", v, __("It goes on the next invoice")),
					__("One-off Charge"),
					__("Add")
				);
			}, __("Actions"));
			frm.add_custom_button(__("Record Usage"), () => {
				frappe.new_doc("SaaS Usage Record", { subscription: frm.doc.name });
			}, __("Actions"));
		}
		if (s === "Paused") {
			frm.add_custom_button(__("Resume"), () => run("resume", {}, __("Resumed and billed"))).addClass("btn-primary");
			frm.add_custom_button(__("Cancel"), () => cancel_dialog(frm, run), __("Actions"));
		}
		if (!["Draft", "Cancelled", "Ended"].includes(s)) {
			frm.add_custom_button(__("Give Credit"), () => {
				frappe.prompt(
					[
						{ fieldname: "amount", fieldtype: "Currency", label: __("Amount"), options: frm.doc.currency, reqd: 1 },
						{ fieldname: "remarks", fieldtype: "Small Text", label: __("Why") },
					],
					(v) => run("add_credit", v, __("Credit added")),
					__("Goodwill Credit"),
					__("Add")
				);
			}, __("Actions"));
			frm.add_custom_button(__("Card Link for the Customer"), () =>
				run("card_link").then((url) => {
					frappe.utils.copy_to_clipboard(url);
					frappe.msgprint({ title: __("Link copied"), message: `<a href="${url}" target="_blank">${subs_bill.e(url)}</a>` });
				}), __("Actions"));
		}
		frm.add_custom_button(__("Invoices"), () => frappe.set_route("List", "Sales Invoice", { saas_subscription: frm.doc.name }), __("View"));
		frm.add_custom_button(__("Usage"), () => frappe.set_route("List", "SaaS Usage Record", { subscription: frm.doc.name }), __("View"));
		frm.add_custom_button(__("MRR History"), () => frappe.set_route("List", "SaaS MRR Movement", { subscription: frm.doc.name }), __("View"));

		if (frm.doc.cancel_at_period_end) {
			frm.dashboard.set_headline_alert(
				`<div class="text-danger">${__("Ends on {0}", [frappe.datetime.str_to_user(frm.doc.current_period_end)])}</div>`
			);
		} else if (s === "Trialing") {
			frm.dashboard.set_headline_alert(`<div>${__("Trial until {0}", [frappe.datetime.str_to_user(frm.doc.trial_end)])}</div>`);
		}
		render_panel(frm);
	},
});

function cancel_dialog(frm, run) {
	const d = new frappe.ui.Dialog({
		title: __("Cancel Subscription"),
		fields: [
			{
				fieldname: "when",
				fieldtype: "Select",
				label: __("When"),
				options: [__("At the end of the period"), __("Now")].join("\n"),
				default: __("At the end of the period"),
				description: __("Now credits the unused time (if the settings say so) and bills the usage so far."),
			},
			{ fieldname: "reason", fieldtype: "Link", options: "SaaS Cancellation Reason", label: __("Reason"), reqd: 1 },
			{ fieldname: "note", fieldtype: "Small Text", label: __("Note") },
		],
		primary_action_label: __("Cancel Subscription"),
		primary_action(v) {
			d.hide();
			run("cancel", { immediately: v.when === __("Now") ? 1 : 0, reason: v.reason, note: v.note }, __("Cancelled"));
		},
	});
	d.show();
}

function render_panel(frm) {
	const wrapper = frm.get_field("upcoming_html").$wrapper;
	if (["Draft", "Cancelled", "Ended"].includes(frm.doc.status)) {
		wrapper.html("");
		return;
	}
	frappe.xcall("subs_bill.api.subscription_panel", { subscription: frm.doc.name }).then((data) => {
		const money = (v) => subs_bill.money(v, frm.doc.currency);
		const p = data.preview;
		let html = "";
		if (p.date) {
			html += `<div class="sb-panel"><h5>${__("Next invoice on {0}", [frappe.datetime.str_to_user(p.date)])}</h5><table class="sb-preview" style="width:100%">`;
			p.lines.forEach((l) => (html += `<tr><td>${subs_bill.e(l.description)}</td><td>${money(l.amount)}</td></tr>`));
			if (p.discount) html += `<tr><td>${__("Coupon")}</td><td>-${money(p.discount)}</td></tr>`;
			if (p.credit) html += `<tr><td>${__("Account credit")}</td><td>-${money(p.credit)}</td></tr>`;
			html += `<tr class="total"><td>${__("Total")} <span class="sb-muted">${__(p.note)}</span></td><td>${money(p.total)}</td></tr></table></div>`;
		}
		if (data.usage.length) {
			html += `<div class="sb-panel"><h5>${__("Usage this period")}</h5><table class="sb-table"><tr><th>${__("Plan")}</th><th class="num">${__("Used")}</th><th class="num">${__("Included")}</th><th class="num">${__("Billable")}</th><th class="num">${__("So Far")}</th></tr>`;
			data.usage.forEach((u) => {
				html += `<tr><td>${subs_bill.e(u.plan)}</td><td class="num">${format_number(u.used)} ${subs_bill.e(u.unit || "")}</td><td class="num">${format_number(u.included)}</td><td class="num">${format_number(u.billable)}</td><td class="num">${money(u.amount)}</td></tr>`;
			});
			html += "</table></div>";
		}
		if (data.invoices.length) {
			html += `<div class="sb-panel"><h5>${__("Invoices")}</h5><table class="sb-table"><tr><th>${__("Invoice")}</th><th>${__("Date")}</th><th>${__("Reason")}</th><th class="num">${__("Total")}</th><th class="num">${__("Outstanding")}</th><th>${__("Status")}</th></tr>`;
			data.invoices.forEach((i) => {
				html += `<tr><td>${subs_bill.link("Sales Invoice", i.name)}</td><td>${frappe.datetime.str_to_user(i.posting_date)}</td><td>${subs_bill.e(__(i.saas_billing_reason || ""))}</td><td class="num">${subs_bill.money(i.grand_total, i.currency)}</td><td class="num">${subs_bill.money(i.outstanding_amount, i.currency)}</td><td>${subs_bill.e(__(i.status))}</td></tr>`;
			});
			html += "</table></div>";
		}
		if (data.attempts.length) {
			html += `<div class="sb-panel"><h5>${__("Card payments")}</h5><table class="sb-table">`;
			data.attempts.forEach((a) => {
				html += `<tr><td>${subs_bill.link("SaaS Payment Attempt", a.name)}</td><td>${subs_bill.e(a.sales_invoice)}</td><td class="num">${subs_bill.money(a.amount, a.currency)}</td><td>${subs_bill.pill(a.status)}</td><td class="sb-muted">${subs_bill.e(a.failure_message || "")}</td></tr>`;
			});
			html += "</table></div>";
		}
		wrapper.html(html || `<div class="sb-empty">${__("Nothing billed yet.")}</div>`);
	});
}
