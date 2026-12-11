// SubsBill buttons on Sales Invoices made for subscriptions
frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		if (!frm.doc.saas_subscription || frm.doc.docstatus !== 1 || !(frm.doc.outstanding_amount > 0)) return;
		frm.add_custom_button(__("Charge Card"), () =>
			frappe.confirm(__("Charge the subscription's card for the outstanding amount?"), () =>
				frappe.call({ method: "subs_bill.api.charge_invoice", args: { sales_invoice: frm.doc.name }, freeze: true }).then((r) => {
					const a = r.message;
					frappe.msgprint(a.status === "Succeeded" ? __("Paid.") : __("Payment {0}: {1}", [__(a.status), a.failure_message || ""]));
					frm.reload_doc();
				})
			), __("Subscription"));
		frm.add_custom_button(__("Copy Pay Link"), () =>
			frappe.xcall("subs_bill.api.pay_link", { sales_invoice: frm.doc.name }).then((url) => {
				frappe.utils.copy_to_clipboard(url);
			}), __("Subscription"));
		frm.add_custom_button(__("Subscription"), () => frappe.set_route("Form", "SaaS Subscription", frm.doc.saas_subscription), __("Subscription"));
	},
});
