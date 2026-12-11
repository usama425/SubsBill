"""Whitelisted endpoints: desk actions, the usage API, the Stripe webhook and the customer portal."""

import json

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, flt, get_url, getdate

from subs_bill.utils import calculations as calc
from subs_bill.utils.roles import MANAGER, USER, require, require_manager, require_staff
from subs_bill.utils.settings import password, setting


def _sub(name: str, ptype: str = "write"):
	doc = frappe.get_doc("SaaS Subscription", name)
	doc.check_permission(ptype)
	return doc


# ---------------------------------------------------------------- desk: subscription actions
@frappe.whitelist(methods=["POST"])
def activate(subscription: str, skip_trial=0):
	from subs_bill.utils.subscriptions import activate as run

	invoice = run(_sub(subscription), skip_trial=cint(skip_trial))
	return {"invoice": invoice}


@frappe.whitelist(methods=["POST"])
def cancel(subscription: str, immediately=0, reason: str | None = None, note: str | None = None):
	from subs_bill.utils.emails import send_cancelled
	from subs_bill.utils.subscriptions import cancel as run

	sub = _sub(subscription)
	run(sub, immediately=cint(immediately), reason=reason, note=note)
	send_cancelled(sub.name)
	return sub.status


@frappe.whitelist(methods=["POST"])
def undo_cancel(subscription: str):
	from subs_bill.utils.subscriptions import undo_cancel as run

	run(_sub(subscription))


@frappe.whitelist(methods=["POST"])
def pause(subscription: str, resume_on: str | None = None):
	from subs_bill.utils.subscriptions import pause as run

	run(_sub(subscription), resume_on=resume_on or None)


@frappe.whitelist(methods=["POST"])
def resume(subscription: str):
	from subs_bill.utils.subscriptions import resume as run

	return {"invoice": run(_sub(subscription))}


@frappe.whitelist(methods=["POST"])
def bill_now(subscription: str):
	"""Renew a subscription whose next invoice date has come, without waiting for the nightly run."""
	from subs_bill.utils.billing import bill_subscription

	_sub(subscription)
	results = bill_subscription(subscription)
	if not results:
		frappe.msgprint(_("Nothing is due yet."))
	return results


@frappe.whitelist(methods=["POST"])
def add_charge(subscription: str, description: str, amount, item: str | None = None):
	_sub(subscription)
	doc = frappe.get_doc(
		{
			"doctype": "SaaS Pending Charge",
			"subscription": subscription,
			"description": description,
			"amount": flt(amount),
			"item": item,
			"charge_type": "One-off",
		}
	).insert()
	return doc.name


@frappe.whitelist(methods=["POST"])
def add_credit(subscription: str, amount, remarks: str | None = None):
	from subs_bill.utils.credits import add_entry

	require_manager()
	sub = _sub(subscription, "read")
	if flt(amount) <= 0:
		frappe.throw(_("Enter a positive amount."))
	return add_entry(
		sub.customer, sub.currency, flt(amount), "Goodwill", subscription=sub.name, remarks=remarks
	)


@frappe.whitelist()
def preview_invoice(subscription: str):
	from subs_bill.utils.billing import preview

	return preview(_sub(subscription, "read"))


@frappe.whitelist()
def subscription_panel(subscription: str):
	"""Upcoming invoice, usage this period, invoices and payment attempts for the form."""
	from subs_bill.utils.billing import preview
	from subs_bill.utils.usage import period_usage

	sub = _sub(subscription, "read")
	usage = []
	if sub.current_period_start and sub.status in ("Trialing", "Active", "Past Due"):
		usage = period_usage(sub.name, sub.current_period_start, sub.current_period_end)
	return {
		"preview": preview(sub),
		"usage": usage,
		"invoices": frappe.get_all(
			"Sales Invoice",
			filters={"saas_subscription": sub.name, "docstatus": ("<", 2)},
			fields=[
				"name",
				"posting_date",
				"grand_total",
				"outstanding_amount",
				"status",
				"currency",
				"saas_billing_reason",
			],
			order_by="posting_date desc, creation desc",
			limit=8,
		),
		"attempts": frappe.get_all(
			"SaaS Payment Attempt",
			filters={"subscription": sub.name},
			fields=[
				"name",
				"sales_invoice",
				"status",
				"amount",
				"currency",
				"attempted_on",
				"failure_message",
			],
			order_by="creation desc",
			limit=5,
		),
	}


@frappe.whitelist(methods=["POST"])
def charge_invoice(sales_invoice: str):
	from subs_bill.utils.payments import charge_invoice as run

	require_staff()
	frappe.get_doc("Sales Invoice", sales_invoice).check_permission("read")
	attempt = run(sales_invoice)
	if not attempt:
		frappe.throw(
			_("Nothing to charge: the invoice is paid, not submitted, or the subscription has no card.")
		)
	return frappe.db.get_value(
		"SaaS Payment Attempt", attempt, ["name", "status", "failure_message"], as_dict=True
	)


@frappe.whitelist()
def pay_link(sales_invoice: str):
	from subs_bill.utils.emails import pay_url

	require_staff()
	frappe.get_doc("Sales Invoice", sales_invoice).check_permission("read")
	return pay_url(sales_invoice)


@frappe.whitelist(methods=["POST"])
def card_link(subscription: str):
	"""A Stripe Checkout link that saves a new card for the subscription (to send to the customer)."""
	from subs_bill.utils import stripe

	sub = _sub(subscription)
	session = stripe.checkout_for_card(
		sub.name,
		sub.customer,
		sub.currency,
		get_url("/my-subscriptions?card=saved"),
		get_url("/my-subscriptions"),
	)
	return session["url"]


@frappe.whitelist()
def price_preview(plan: str, quantity=1):
	from subs_bill.utils.catalog import get_plan, line_amount, usage_amount

	frappe.has_permission("SaaS Plan", "read", throw=True)
	p = get_plan(plan)
	if p.usage_type == "Metered":
		units, amount = usage_amount(plan, flt(quantity))
		return {"amount": amount, "billable": units, "currency": p.currency}
	return {"amount": line_amount(plan, flt(quantity)), "currency": p.currency}


@frappe.whitelist(methods=["POST"])
def run_billing(run: str | None = None):
	require(MANAGER, USER)
	frappe.enqueue(
		"subs_bill.utils.billing.run_billing", run=run, triggered_by="Manual", queue="long", timeout=3600
	)
	return _("The billing run started. Its log fills in as it goes.")


@frappe.whitelist(methods=["POST"])
def reprocess_webhook(event: str):
	from subs_bill.utils.webhooks import process

	require_manager()
	return process(event)


@frappe.whitelist()
def dashboard():
	"""Numbers for the SaaS Metrics page."""
	from subs_bill.utils.reports import dashboard_data

	require_staff()
	return dashboard_data()


@frappe.whitelist()
def mrr_card(filters=None):
	"""Number card: MRR in the company currency, from the movement ledger."""
	from subs_bill.utils.metrics import movements

	frappe.has_permission("SaaS Subscription", "read", throw=True)
	mrr = sum(calc.customer_mrr(movements(), getdate(frappe.utils.nowdate())).values())
	return {"value": calc.money(mrr), "fieldtype": "Currency"}


# ---------------------------------------------------------------- usage API
def _api_user_allowed() -> bool:
	key = frappe.get_request_header("X-SubsBill-Key")
	if key:
		expected = password("usage_api_key")
		import hmac

		return bool(expected) and hmac.compare_digest(key, expected)
	return frappe.session.user != "Guest" and bool(
		set(frappe.get_roles()) & {MANAGER, USER, "System Manager"}
	)


def _resolve_subscription(subscription: str | None, customer: str | None, meter: str) -> str:
	if subscription:
		return subscription
	if not customer:
		frappe.throw(_("Send a subscription or a customer."))
	from subs_bill.utils.usage import plan_for_meter

	for name in frappe.get_all(
		"SaaS Subscription",
		{"customer": customer, "status": ("in", ("Trialing", "Active", "Past Due"))},
		pluck="name",
		order_by="creation desc",
	):
		if plan_for_meter(name, meter):
			return name
	frappe.throw(_("Customer {0} has no running subscription that meters {1}.").format(customer, meter))


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=600, seconds=60)
def record_usage(
	meter: str,
	quantity,
	subscription: str | None = None,
	customer: str | None = None,
	timestamp: str | None = None,
	idempotency_key: str | None = None,
):
	"""Report metered usage. Auth: the X-SubsBill-Key header, or a SubsBill user's API key."""
	from subs_bill.utils.usage import record

	if not _api_user_allowed():
		raise frappe.PermissionError(_("Not allowed."))
	name = _resolve_subscription(subscription, customer, meter)
	return record(name, meter, flt(quantity), timestamp, idempotency_key, source="API")


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=60, seconds=60)
def record_usage_batch(records):
	"""Up to 500 usage records in one call; each is recorded on its own and reports its own result."""
	from subs_bill.utils.usage import record

	if not _api_user_allowed():
		raise frappe.PermissionError(_("Not allowed."))
	if isinstance(records, str):
		records = json.loads(records)
	if not isinstance(records, list) or len(records) > 500:
		frappe.throw(_("Send a list of at most 500 records."))
	results = []
	for row in records:
		frappe.db.savepoint("subs_bill_usage")
		try:
			name = _resolve_subscription(row.get("subscription"), row.get("customer"), row.get("meter"))
			results.append(
				record(
					name,
					row.get("meter"),
					flt(row.get("quantity")),
					row.get("timestamp"),
					row.get("idempotency_key"),
					source="API",
				)
			)
		except Exception as e:
			frappe.db.rollback(save_point="subs_bill_usage")
			frappe.clear_messages()
			results.append({"error": str(e)[:300], "idempotency_key": row.get("idempotency_key")})
	return results


@frappe.whitelist(allow_guest=True)
def usage_summary(subscription: str):
	"""Usage of the current period per metered plan, for showing in the customer's own product."""
	from subs_bill.utils.usage import period_usage

	if not _api_user_allowed():
		raise frappe.PermissionError(_("Not allowed."))
	sub = frappe.db.get_value(
		"SaaS Subscription",
		subscription,
		["current_period_start", "current_period_end", "status"],
		as_dict=True,
	)
	if not sub or not sub.current_period_start:
		return {"usage": []}
	return {
		"period_start": sub.current_period_start,
		"period_end": sub.current_period_end,
		"status": sub.status,
		"usage": period_usage(subscription, sub.current_period_start, sub.current_period_end),
	}


# ---------------------------------------------------------------- Stripe
@frappe.whitelist(allow_guest=True, methods=["POST"])
def stripe_webhook():
	from subs_bill.utils.webhooks import receive

	payload = frappe.request.get_data()
	try:
		result = receive(payload, frappe.get_request_header("Stripe-Signature"))
	except frappe.PermissionError:
		frappe.local.response["http_status_code"] = 400
		return {"error": "invalid signature"}
	return result


# ---------------------------------------------------------------- portal
@frappe.whitelist(allow_guest=True)
def pricing_quote(plan: str, quantity=1, coupon: str | None = None):
	"""Price of a pricing-page plan for a quantity, with a coupon if it is valid."""
	from subs_bill.portal import quote

	return quote(plan, flt(quantity) or 1, (coupon or "").strip().upper() or None)


def _portal_sub(name: str):
	from subs_bill.portal import require_customer_subscription

	return require_customer_subscription(name)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=600)
def start_checkout(plan: str, quantity=1, coupon: str | None = None):
	"""Website signup: a subscription waiting for a card, and the Stripe Checkout page to add it."""
	from subs_bill.portal import start_signup

	return start_signup(plan, flt(quantity) or 1, (coupon or "").strip().upper() or None)


@frappe.whitelist(methods=["POST"])
def portal_cancel(subscription: str, reason: str | None = None, note: str | None = None):
	from subs_bill.utils.emails import send_cancelled
	from subs_bill.utils.subscriptions import cancel as run

	sub = _portal_sub(subscription)
	if reason and not frappe.db.get_value("SaaS Cancellation Reason", reason, "is_voluntary"):
		reason = None
	run(sub, immediately=sub.status == "Trialing", reason=reason, note=(note or "")[:500])
	send_cancelled(sub.name)
	return sub.status


@frappe.whitelist(methods=["POST"])
def portal_undo_cancel(subscription: str):
	from subs_bill.utils.subscriptions import undo_cancel as run

	run(_portal_sub(subscription))


@frappe.whitelist()
def portal_change_preview(subscription: str, new_plan: str, quantity=None):
	from subs_bill.portal import change_preview

	return change_preview(_portal_sub(subscription), new_plan, quantity)


@frappe.whitelist(methods=["POST"])
def portal_change_plan(subscription: str, new_plan: str, quantity=None):
	from subs_bill.portal import change_plan

	return change_plan(_portal_sub(subscription), new_plan, quantity)


@frappe.whitelist(methods=["POST"])
def portal_card_link(subscription: str):
	from subs_bill.utils import stripe

	sub = _portal_sub(subscription)
	session = stripe.checkout_for_card(
		sub.name,
		sub.customer,
		sub.currency,
		get_url("/my-subscriptions?card=saved"),
		get_url("/my-subscriptions"),
	)
	return session["url"]


@frappe.whitelist(allow_guest=True, methods=["POST"])
@rate_limit(limit=20, seconds=600)
def pay_invoice(invoice: str, key: str):
	"""Stripe Checkout for one invoice, from the pay link in an email (no login needed)."""
	import hmac

	from subs_bill.utils import stripe
	from subs_bill.utils.emails import invoice_key
	from subs_bill.utils.payments import amount_due
	from subs_bill.utils.settings import run_as

	if not hmac.compare_digest(invoice_key(invoice), key or ""):
		raise frappe.PermissionError(_("This link is not valid."))
	if not stripe.enabled():
		frappe.throw(_("Card payments are not available. Please pay by bank transfer."))
	with run_as():
		si = frappe.get_doc("Sales Invoice", invoice)
		due = amount_due(si)
		if si.docstatus != 1 or due <= 0:
			frappe.throw(_("This invoice has nothing left to pay."))
		back = get_url(f"/pay-invoice?invoice={invoice}&key={key}")
		session = stripe.checkout_for_invoice(invoice, due, back + "&paid=1", back)
	return session["url"]
