"""Stripe webhooks: verified, stored once per event id, then processed (and re-processable from the desk)."""

import json
import time
import traceback

import frappe
from frappe import _
from frappe.utils import cint, now_datetime

from subs_bill.utils import calculations as calc
from subs_bill.utils import stripe
from subs_bill.utils.settings import password, today


def receive(payload: bytes, signature: str | None) -> dict:
	secret = password("stripe_webhook_secret")
	if not secret or not calc.verify_stripe_signature(payload, signature or "", secret, int(time.time())):
		raise frappe.PermissionError(_("Invalid Stripe signature."))
	event = json.loads(payload)
	if frappe.db.exists("SaaS Webhook Event", event["id"]):
		return {"status": "duplicate"}
	obj = (event.get("data") or {}).get("object") or {}
	doc = frappe.get_doc(
		{
			"doctype": "SaaS Webhook Event",
			"event_id": event["id"],
			"provider": "Stripe",
			"event_type": event.get("type"),
			"status": "Received",
			"received_at": now_datetime(),
			"object_id": obj.get("id"),
			"livemode": cint(event.get("livemode")),
			"payload": json.dumps(event, indent=1),
		}
	).insert(ignore_permissions=True)
	return {"status": process(doc.name)}


def process(name: str) -> str:
	doc = frappe.get_doc("SaaS Webhook Event", name)
	event = json.loads(doc.payload)
	handler = HANDLERS.get(event.get("type"))
	if not handler:
		doc.db_set({"status": "Ignored", "processed_at": now_datetime()})
		return "Ignored"
	frappe.db.savepoint("subs_bill_webhook")
	try:
		handler(event["data"]["object"])
		doc.db_set(
			{
				"status": "Processed",
				"processed_at": now_datetime(),
				"error": None,
				"attempts": cint(doc.attempts) + 1,
			}
		)
	except Exception:
		frappe.db.rollback(save_point="subs_bill_webhook")
		doc.db_set(
			{"status": "Failed", "error": traceback.format_exc()[-4000:], "attempts": cint(doc.attempts) + 1}
		)
	return doc.status


# ---------------------------------------------------------------- handlers
def checkout_completed(session: dict):
	from subs_bill.utils.payments import retry_open_invoices, save_card, succeed, use_card
	from subs_bill.utils.subscriptions import activate

	meta = session.get("metadata") or {}
	subscription = meta.get("subscription")
	if session.get("mode") == "setup" and subscription:
		intent = stripe.retrieve("setup_intents", session["setup_intent"])
		method = stripe.retrieve("payment_methods", intent["payment_method"])
		customer = frappe.db.get_value("SaaS Subscription", subscription, "customer")
		card = save_card(customer, method)
		use_card(subscription, card)
		sub = frappe.get_doc("SaaS Subscription", subscription)
		if sub.status == "Incomplete":
			sub.start_date = today()  # the subscription starts when the card is in
			activate(sub)
		else:
			retry_open_invoices(subscription)
	elif session.get("mode") == "payment" and meta.get("invoice"):
		intent = stripe.retrieve("payment_intents", session["payment_intent"])
		si = frappe.db.get_value("Sales Invoice", meta["invoice"], ["customer", "currency"], as_dict=True)
		attempt = frappe.get_doc(
			{
				"doctype": "SaaS Payment Attempt",
				"sales_invoice": meta["invoice"],
				"subscription": meta.get("subscription"),
				"customer": si.customer,
				"amount": calc.from_minor_units(intent.get("amount_received") or 0, intent.get("currency")),
				"currency": si.currency,
				"status": "Pending",
				"provider": "Stripe",
				"attempt_no": frappe.db.count("SaaS Payment Attempt", {"sales_invoice": meta["invoice"]}) + 1,
				"attempted_on": now_datetime(),
				"stripe_payment_intent": intent["id"],
			}
		).insert(ignore_permissions=True)
		if intent.get("status") == "succeeded":
			succeed(attempt, attempt.amount, intent["id"], intent.get("latest_charge"))
		if intent.get("payment_method") and meta.get("subscription"):
			method = stripe.retrieve("payment_methods", intent["payment_method"])
			use_card(meta["subscription"], save_card(si.customer, method))


def _attempt_for(intent: dict) -> str | None:
	return frappe.db.get_value("SaaS Payment Attempt", {"stripe_payment_intent": intent["id"]}) or (
		(intent.get("metadata") or {}).get("attempt")
		if frappe.db.exists("SaaS Payment Attempt", (intent.get("metadata") or {}).get("attempt") or "")
		else None
	)


def intent_succeeded(intent: dict):
	from subs_bill.utils.payments import amount_due, apply_intent

	attempt = _attempt_for(intent)
	meta = intent.get("metadata") or {}
	if not attempt and meta.get("invoice") and not meta.get("attempt_recorded"):
		# the charge outlived the transaction that asked for it: record it now
		if not frappe.db.exists("Sales Invoice", meta["invoice"]):
			return
		si = frappe.get_doc("Sales Invoice", meta["invoice"])
		if si.docstatus != 1 or amount_due(si) <= 0:
			return
		attempt = (
			frappe.get_doc(
				{
					"doctype": "SaaS Payment Attempt",
					"sales_invoice": si.name,
					"subscription": si.get("saas_subscription"),
					"customer": si.customer,
					"amount": calc.from_minor_units(intent.get("amount") or 0, intent.get("currency")),
					"currency": si.currency,
					"status": "Pending",
					"provider": "Stripe",
					"attempted_on": now_datetime(),
					"stripe_payment_intent": intent["id"],
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
	if attempt:
		apply_intent(attempt, intent)


def intent_failed(intent: dict):
	from subs_bill.utils.payments import apply_intent

	attempt = _attempt_for(intent)
	if attempt:
		apply_intent(attempt, intent)


def method_detached(method: dict):
	name = frappe.db.get_value("SaaS Payment Method", {"stripe_payment_method": method["id"]})
	if not name:
		return
	frappe.db.set_value("SaaS Payment Method", name, {"status": "Removed", "is_default": 0})
	for sub in frappe.get_all("SaaS Subscription", {"payment_method": name}, pluck="name"):
		frappe.db.set_value(
			"SaaS Subscription", sub, {"payment_method": None, "collection_method": "Send Invoice"}
		)


def charge_refunded(charge: dict):
	from subs_bill.utils.notify import notify_managers

	attempt = frappe.db.get_value(
		"SaaS Payment Attempt",
		{"stripe_payment_intent": charge.get("payment_intent")},
		["name", "sales_invoice"],
		as_dict=True,
	)
	if not attempt:
		return
	amount = calc.from_minor_units(charge.get("amount_refunded") or 0, charge.get("currency"))
	message = _("Stripe refunded {0} {1} of payment {2}. Record the refund in ERPNext.").format(
		charge.get("currency", "").upper(), amount, attempt.name
	)
	frappe.get_doc("Sales Invoice", attempt.sales_invoice).add_comment("Comment", message)
	notify_managers(message, "Sales Invoice", attempt.sales_invoice)


HANDLERS = {
	"checkout.session.completed": checkout_completed,
	"payment_intent.succeeded": intent_succeeded,
	"payment_intent.payment_failed": intent_failed,
	"payment_method.detached": method_detached,
	"charge.refunded": charge_refunded,
}
