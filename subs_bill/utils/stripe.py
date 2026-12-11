"""A small Stripe client over its REST API (no SDK needed): customers, Checkout, PaymentIntents."""

import frappe
from frappe import _

from subs_bill.utils import calculations as calc
from subs_bill.utils.settings import brand_name, password, setting

API = "https://api.stripe.com/v1"
VERSION = "2024-06-20"


class StripeError(Exception):
	def __init__(self, message, code=None, decline_code=None, payment_intent=None, status=None):
		super().__init__(message)
		self.message = message
		self.code = code
		self.decline_code = decline_code
		self.payment_intent = payment_intent
		self.status = status


def enabled() -> bool:
	return bool(setting("stripe_enabled") and setting("stripe_secret_key"))


def request(method: str, path: str, params: dict | None = None, idempotency_key: str | None = None) -> dict:
	import requests

	secret = password("stripe_secret_key")
	if not secret:
		frappe.throw(_("Set the Stripe secret key in SubsBill Settings."))
	headers = {"Authorization": f"Bearer {secret}", "Stripe-Version": VERSION}
	if idempotency_key:
		headers["Idempotency-Key"] = idempotency_key
	form = calc.stripe_form(params or {})
	try:
		response = requests.request(
			method,
			API + path,
			params=form if method == "GET" else None,
			data=form if method != "GET" else None,
			headers=headers,
			timeout=30,
		)
	except requests.RequestException as e:
		raise StripeError(_("Could not reach Stripe: {0}").format(e), code="network_error") from e
	try:
		body = response.json()
	except ValueError:
		body = {}
	if response.status_code >= 400:
		error = body.get("error") or {}
		intent = error.get("payment_intent") or {}
		raise StripeError(
			error.get("message") or _("Stripe answered {0}.").format(response.status_code),
			code=error.get("code") or error.get("type"),
			decline_code=error.get("decline_code"),
			payment_intent=intent.get("id") if isinstance(intent, dict) else intent,
			status=response.status_code,
		)
	return body


def ensure_customer(customer: str) -> str:
	"""The Stripe customer of an ERPNext customer, created on first use."""
	existing = frappe.db.get_value("Customer", customer, "saas_stripe_customer")
	if existing:
		return existing
	name, email = frappe.db.get_value("Customer", customer, ["customer_name", "email_id"])
	result = request(
		"POST",
		"/customers",
		{"name": name, "email": email, "metadata": {"erpnext_customer": customer, "site": frappe.local.site}},
		idempotency_key=f"customer-{frappe.local.site}-{customer}",
	)
	frappe.db.set_value("Customer", customer, "saas_stripe_customer", result["id"], update_modified=False)
	return result["id"]


def checkout_for_card(
	subscription: str, customer: str, currency: str, success_url: str, cancel_url: str
) -> dict:
	"""A Checkout session that only saves a card (setup mode) for a subscription."""
	return request(
		"POST",
		"/checkout/sessions",
		{
			"mode": "setup",
			"customer": ensure_customer(customer),
			"currency": currency.lower(),
			"payment_method_types": ["card"],
			"success_url": success_url,
			"cancel_url": cancel_url,
			"client_reference_id": subscription,
			"metadata": {"subscription": subscription, "purpose": "card"},
			"setup_intent_data": {"metadata": {"subscription": subscription}},
		},
	)


def checkout_for_invoice(sales_invoice: str, amount: float, success_url: str, cancel_url: str) -> dict:
	"""A Checkout session that pays one invoice and keeps the card for the next ones."""
	si = frappe.db.get_value(
		"Sales Invoice", sales_invoice, ["customer", "currency", "saas_subscription"], as_dict=True
	)
	return request(
		"POST",
		"/checkout/sessions",
		{
			"mode": "payment",
			"customer": ensure_customer(si.customer),
			"payment_method_types": ["card"],
			"line_items": [
				{
					"quantity": 1,
					"price_data": {
						"currency": si.currency.lower(),
						"unit_amount": calc.to_minor_units(amount, si.currency),
						"product_data": {"name": _("{0} invoice {1}").format(brand_name(), sales_invoice)},
					},
				}
			],
			"success_url": success_url,
			"cancel_url": cancel_url,
			"client_reference_id": sales_invoice,
			"metadata": {
				"invoice": sales_invoice,
				"subscription": si.saas_subscription,
				"purpose": "invoice",
			},
			"payment_intent_data": {
				"setup_future_usage": "off_session",
				"metadata": {"invoice": sales_invoice, "subscription": si.saas_subscription},
				"statement_descriptor_suffix": (setting("statement_descriptor") or "")[:22] or None,
			},
		},
	)


def charge(
	amount: float, currency: str, customer_id: str, payment_method: str, metadata: dict, key: str
) -> dict:
	"""Charge a saved card without the customer present (confirmed at once)."""
	return request(
		"POST",
		"/payment_intents",
		{
			"amount": calc.to_minor_units(amount, currency),
			"currency": currency.lower(),
			"customer": customer_id,
			"payment_method": payment_method,
			"off_session": True,
			"confirm": True,
			"description": _("{0} invoice {1}").format(brand_name(), metadata.get("invoice")),
			"metadata": metadata,
			"statement_descriptor_suffix": (setting("statement_descriptor") or "")[:22] or None,
		},
		idempotency_key=key,
	)


def retrieve(kind: str, object_id: str) -> dict:
	return request("GET", f"/{kind}/{object_id}")


def detach(payment_method: str) -> dict:
	return request("POST", f"/payment_methods/{payment_method}/detach")
