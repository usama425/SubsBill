"""Collecting subscription invoices: card charges through Stripe, Payment Entries, saved cards."""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, now_datetime

from subs_bill.utils import calculations as calc
from subs_bill.utils import stripe
from subs_bill.utils.settings import get_settings, run_as, setting
from subs_bill.utils.settings import today as get_today


def amount_due(si) -> float:
	"""Outstanding amount of an invoice in the invoice currency."""
	outstanding = flt(si.outstanding_amount)
	party_currency = si.get("party_account_currency") or si.currency
	if party_currency != si.currency and flt(si.conversion_rate):
		outstanding = outstanding / flt(si.conversion_rate)
	return calc.money(outstanding)


def collect(sales_invoice: str):
	"""Charge the saved card, or email the invoice with a pay link, depending on the subscription."""
	si = frappe.db.get_value("Sales Invoice", sales_invoice, ["saas_subscription", "docstatus"], as_dict=True)
	if not si or not si.saas_subscription or si.docstatus != 1:
		return
	method, card = frappe.db.get_value(
		"SaaS Subscription", si.saas_subscription, ["collection_method", "payment_method"]
	)
	if method == "Charge Card" and card and stripe.enabled():
		frappe.enqueue(
			"subs_bill.utils.payments.charge_invoice",
			sales_invoice=sales_invoice,
			enqueue_after_commit=True,
			now=bool(frappe.flags.in_test),
		)
	elif setting("email_invoices"):
		from subs_bill.utils.emails import send_invoice

		send_invoice(sales_invoice)


def charge_invoice(sales_invoice: str, dunning_case: str | None = None) -> str | None:
	"""Try the subscription's card for what the invoice still owes. Returns the payment attempt."""
	si = frappe.get_doc("Sales Invoice", sales_invoice)
	due = amount_due(si)
	if si.docstatus != 1 or due <= 0 or not si.get("saas_subscription"):
		return None
	sub = frappe.db.get_value(
		"SaaS Subscription", si.saas_subscription, ["name", "customer", "payment_method"], as_dict=True
	)
	if not sub.payment_method:
		return None
	open_attempt = frappe.db.get_value(
		"SaaS Payment Attempt",
		{"sales_invoice": sales_invoice, "status": ("in", ("Pending", "Requires Action"))},
	)
	if open_attempt and not dunning_case:
		return open_attempt
	card = frappe.db.get_value(
		"SaaS Payment Method",
		sub.payment_method,
		["stripe_customer", "stripe_payment_method", "status"],
		as_dict=True,
	)
	attempt = frappe.get_doc(
		{
			"doctype": "SaaS Payment Attempt",
			"sales_invoice": sales_invoice,
			"subscription": sub.name,
			"customer": sub.customer,
			"amount": due,
			"currency": si.currency,
			"status": "Pending",
			"provider": "Stripe",
			"payment_method": sub.payment_method,
			"attempt_no": cint(frappe.db.count("SaaS Payment Attempt", {"sales_invoice": sales_invoice})) + 1,
			"attempted_on": now_datetime(),
			"dunning_case": dunning_case,
		}
	).insert(ignore_permissions=True)
	if card.status != "Active":
		fail(attempt, "card_unusable", _("The saved card is {0}.").format(_(card.status)))
		return attempt.name
	# No commit here: callers roll back to savepoints. If this transaction is lost after Stripe charged
	# the card, the payment_intent.succeeded webhook still records the payment from its metadata.
	try:
		intent = stripe.charge(
			due,
			si.currency,
			card.stripe_customer,
			card.stripe_payment_method,
			{"invoice": sales_invoice, "subscription": sub.name, "attempt": attempt.name},
			key=f"{frappe.local.site}-{attempt.name}",
		)
	except stripe.StripeError as e:
		if e.payment_intent:
			attempt.db_set("stripe_payment_intent", e.payment_intent)
		fail(attempt, e.decline_code or e.code, e.message)
		return attempt.name
	apply_intent(attempt, intent)
	return attempt.name


def apply_intent(attempt, intent: dict):
	"""Bring an attempt in line with a PaymentIntent (from the charge response or a webhook)."""
	if isinstance(attempt, str):
		attempt = frappe.get_doc("SaaS Payment Attempt", attempt)
	attempt.db_set("stripe_payment_intent", intent.get("id"))
	status = intent.get("status")
	if status == "succeeded":
		received = calc.from_minor_units(
			intent.get("amount_received") or intent.get("amount") or 0, intent.get("currency")
		)
		succeed(attempt, received, intent.get("id"), intent.get("latest_charge"))
	elif status == "requires_action":
		attempt.db_set("status", "Requires Action")
		from subs_bill.utils.emails import send_payment_failed

		send_payment_failed(attempt.sales_invoice, _("Your bank asks you to confirm this payment."))
	elif status in ("requires_payment_method", "canceled"):
		error = intent.get("last_payment_error") or {}
		fail(
			attempt,
			error.get("decline_code") or error.get("code"),
			error.get("message") or _("The card was declined."),
		)


def succeed(attempt, amount: float, reference: str | None, charge: str | None = None):
	if isinstance(attempt, str):
		attempt = frappe.get_doc("SaaS Payment Attempt", attempt)
	attempt.reload()
	if attempt.payment_entry:
		return attempt.payment_entry
	entry = make_payment_entry(attempt.sales_invoice, amount, reference or attempt.name)
	attempt.db_set({"status": "Succeeded", "payment_entry": entry, "stripe_charge": charge, "amount": amount})
	if setting("email_receipts"):
		from subs_bill.utils.emails import send_receipt

		send_receipt(attempt.sales_invoice, amount)
	return entry


def fail(attempt, code: str | None, message: str | None):
	if isinstance(attempt, str):
		attempt = frappe.get_doc("SaaS Payment Attempt", attempt)
	if attempt.status in ("Failed", "Succeeded"):
		return
	attempt.db_set({"status": "Failed", "failure_code": code, "failure_message": (message or "")[:500]})
	from subs_bill.utils.dunning import payment_failed

	payment_failed(attempt)


def make_payment_entry(sales_invoice: str, amount: float, reference: str, posting_date=None) -> str:
	"""Submitted Payment Entry for a card payment into the Stripe clearing account."""
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	settings = get_settings()
	si = frappe.get_doc("Sales Invoice", sales_invoice)
	full = abs(flt(amount) - amount_due(si)) < 0.01
	with run_as():
		pe = get_payment_entry(
			"Sales Invoice",
			sales_invoice,
			party_amount=None if full else flt(amount),
			bank_account=settings.stripe_account,
		)
		if settings.mode_of_payment:
			pe.mode_of_payment = settings.mode_of_payment
		day = getdate(posting_date or get_today())
		pe.posting_date = day
		pe.reference_no = reference
		pe.reference_date = day
		pe.remarks = _("Card payment {0} for {1}").format(reference, sales_invoice)
		pe.flags.ignore_permissions = True
		pe.insert()
		pe.submit()
	return pe.name


def save_card(customer: str, method: dict, make_default: bool = True) -> str:
	"""Store (or refresh) a Stripe card as a SaaS Payment Method of the customer."""
	card = method.get("card") or {}
	name = frappe.db.get_value("SaaS Payment Method", {"stripe_payment_method": method["id"]})
	doc = frappe.get_doc("SaaS Payment Method", name) if name else frappe.new_doc("SaaS Payment Method")
	doc.update(
		{
			"customer": customer,
			"provider": "Stripe",
			"status": "Active",
			"brand": (card.get("brand") or "card").title(),
			"last4": card.get("last4"),
			"exp_month": card.get("exp_month"),
			"exp_year": card.get("exp_year"),
			"stripe_customer": method.get("customer")
			or frappe.db.get_value("Customer", customer, "saas_stripe_customer"),
			"stripe_payment_method": method["id"],
			"is_default": 1 if make_default else doc.is_default,
		}
	)
	doc.flags.ignore_permissions = True
	doc.save()
	return doc.name


def use_card(subscription: str, payment_method: str):
	"""Switch a subscription to charging this card."""
	sub = frappe.get_doc("SaaS Subscription", subscription)
	sub.collection_method = "Charge Card"
	sub.payment_method = payment_method
	sub.flags.ignore_permissions = True
	sub.save()


def retry_open_invoices(subscription: str) -> list[str]:
	"""After a new card is added, try it on the invoices the subscription still owes."""
	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"saas_subscription": subscription, "docstatus": 1, "outstanding_amount": (">", 0)},
		order_by="posting_date",
		pluck="name",
	)
	return [a for a in (charge_invoice(si) for si in invoices) if a]
