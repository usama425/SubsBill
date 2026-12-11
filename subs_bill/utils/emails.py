"""Emails to customers: invoices with a pay link, receipts, failed payments and reminders."""

import frappe
from frappe import _
from frappe.utils import add_days, get_url, getdate

from subs_bill.utils import calculations as calc
from subs_bill.utils.settings import brand_name, setting, setting_int, site_secret
from subs_bill.utils.settings import today as get_today


def invoice_key(sales_invoice: str) -> str:
	return calc.access_key(site_secret(), "invoice", sales_invoice)


def pay_url(sales_invoice: str) -> str:
	return get_url(f"/pay-invoice?invoice={sales_invoice}&key={invoice_key(sales_invoice)}")


def _recipient(subscription: str) -> str | None:
	email, customer = frappe.db.get_value("SaaS Subscription", subscription, ["billing_email", "customer"])
	return email or frappe.db.get_value("Customer", customer, "email_id")


def _send(subscription: str, template: str, subject: str, args: dict, reference=None, attach_invoice=None):
	recipient = _recipient(subscription)
	if not recipient or frappe.flags.mute_emails:
		return False
	args = {
		"brand": brand_name(),
		"support_email": setting("support_email"),
		"portal_url": get_url("/my-subscriptions"),
		**args,
	}
	attachments = None
	if attach_invoice:
		attachments = [
			frappe.attach_print(
				"Sales Invoice",
				attach_invoice,
				file_name=attach_invoice,
				print_format="SaaS Subscription Invoice",
			)
		]
	frappe.sendmail(
		recipients=[recipient],
		subject=subject,
		template=template,
		args=args,
		reference_doctype=(reference or ("SaaS Subscription", subscription))[0],
		reference_name=(reference or ("SaaS Subscription", subscription))[1],
		attachments=attachments,
		now=bool(frappe.flags.in_test),
	)
	return True


def _invoice_args(sales_invoice: str) -> dict:
	si = frappe.get_doc("Sales Invoice", sales_invoice)
	return {
		"invoice": si,
		"subscription": si.saas_subscription,
		"amount": frappe.format(
			si.outstanding_amount if si.docstatus == 1 else si.grand_total,
			{"fieldtype": "Currency", "options": si.currency},
		),
		"due_date": frappe.format(si.due_date, "Date"),
		"period": _("{0} to {1}").format(
			frappe.format(si.saas_period_start, "Date"), frappe.format(si.saas_period_end, "Date")
		)
		if si.get("saas_period_start")
		else "",
		"pay_url": pay_url(sales_invoice),
	}


def send_invoice(sales_invoice: str):
	args = _invoice_args(sales_invoice)
	return _send(
		args["subscription"],
		"subsbill_invoice",
		_("{0}: invoice {1}").format(brand_name(), sales_invoice),
		args,
		("Sales Invoice", sales_invoice),
		attach_invoice=sales_invoice,
	)


def send_receipt(sales_invoice: str, amount: float):
	args = _invoice_args(sales_invoice)
	args["paid"] = frappe.format(amount, {"fieldtype": "Currency", "options": args["invoice"].currency})
	return _send(
		args["subscription"],
		"subsbill_receipt",
		_("{0}: payment received, thank you").format(brand_name()),
		args,
		("Sales Invoice", sales_invoice),
	)


def send_payment_failed(sales_invoice: str, reason: str | None = None):
	args = _invoice_args(sales_invoice)
	args["reason"] = reason or frappe.db.get_value(
		"SaaS Payment Attempt",
		{"sales_invoice": sales_invoice, "status": "Failed"},
		"failure_message",
		order_by="creation desc",
	)
	return _send(
		args["subscription"],
		"subsbill_payment_failed",
		_("{0}: we could not collect payment for {1}").format(brand_name(), sales_invoice),
		args,
		("Sales Invoice", sales_invoice),
	)


def send_cancelled(subscription: str):
	sub = frappe.get_doc("SaaS Subscription", subscription)
	return _send(
		subscription,
		"subsbill_cancelled",
		_("{0}: your subscription is cancelled").format(brand_name()),
		{"sub": sub},
	)


def send_reminders(day=None):
	"""Trial endings, yearly renewals and expiring cards, each sent once on its day."""
	day = getdate(day or get_today())
	trial_days = setting_int("trial_reminder_days", 3)
	if trial_days:
		for sub in frappe.get_all(
			"SaaS Subscription",
			{"status": "Trialing", "trial_end": add_days(day, trial_days), "cancel_at_period_end": 0},
			pluck="name",
		):
			doc = frappe.get_doc("SaaS Subscription", sub)
			from subs_bill.utils.billing import preview

			_send(
				sub,
				"subsbill_trial_ending",
				_("{0}: your trial ends in {1} days").format(brand_name(), trial_days),
				{"sub": doc, "preview": preview(doc), "has_card": bool(doc.payment_method)},
			)
	renewal_days = setting_int("renewal_reminder_days", 7)
	if renewal_days:
		for sub in frappe.get_all(
			"SaaS Subscription",
			{
				"status": ("in", ("Active", "Past Due")),
				"billing_interval": "Year",
				"next_invoice_date": add_days(day, renewal_days),
				"cancel_at_period_end": 0,
			},
			pluck="name",
		):
			doc = frappe.get_doc("SaaS Subscription", sub)
			from subs_bill.utils.billing import preview

			_send(
				sub,
				"subsbill_renewal",
				_("{0}: your yearly plan renews soon").format(brand_name()),
				{"sub": doc, "preview": preview(doc)},
			)
	if setting("card_expiry_reminders") and day.day == 1:
		for card in frappe.get_all(
			"SaaS Payment Method",
			{"status": "Active", "exp_year": day.year, "exp_month": day.month},
			["name", "title", "customer"],
		):
			for sub in frappe.get_all(
				"SaaS Subscription",
				{"payment_method": card.name, "status": ("in", ("Trialing", "Active", "Past Due"))},
				pluck="name",
			):
				_send(
					sub,
					"subsbill_card_expiring",
					_("{0}: your card expires this month").format(brand_name()),
					{"card": card},
				)
