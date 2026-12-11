"""The customer side: who the logged-in user bills as, signups, quotes and self-service plan changes."""

import frappe
from frappe import _
from frappe.utils import flt

from subs_bill.utils import calculations as calc
from subs_bill.utils.catalog import check_coupon, coupon_discount, get_plan, interval_label, line_amount
from subs_bill.utils.settings import setting, today

LIVE = ("Trialing", "Active", "Past Due")


def customers_for_user(user: str | None = None) -> list[str]:
	"""Customers linked to the user's contacts (by user or by email address)."""
	user = user or frappe.session.user
	if user == "Guest":
		return []
	contacts = set(frappe.get_all("Contact", {"user": user}, pluck="name"))
	contacts |= set(
		frappe.get_all("Contact Email", {"email_id": user, "parenttype": "Contact"}, pluck="parent")
	)
	if not contacts:
		return []
	return sorted(
		set(
			frappe.get_all(
				"Dynamic Link",
				{"parenttype": "Contact", "parent": ("in", list(contacts)), "link_doctype": "Customer"},
				pluck="link_name",
			)
		)
	)


def require_customer_subscription(name: str):
	if frappe.session.user == "Guest":
		raise frappe.PermissionError(_("Please log in."))
	sub = frappe.get_doc("SaaS Subscription", name)
	if sub.customer not in customers_for_user():
		raise frappe.PermissionError(_("This subscription is not yours."))
	sub.flags.ignore_permissions = True
	return sub


def pricing_plan(name: str):
	p = frappe.db.get_value("SaaS Plan", name, ["show_on_pricing_page", "is_active"], as_dict=True)
	if not p or not (p.show_on_pricing_page and p.is_active):
		frappe.throw(_("This plan is not available."))
	return get_plan(name)


def price_text(p) -> tuple[str, str]:
	"""(headline price, what it is per) for a pricing card."""
	per = interval_label(p.billing_interval, p.interval_count)
	money = lambda v: frappe.format(v, {"fieldtype": "Currency", "options": p.currency})  # noqa: E731
	if p.usage_type == "Metered":
		unit = frappe.db.get_value("SaaS Meter", p.meter, "unit") or _("unit")
		first = p.tiers[0]["unit_price"] if p.tiers else p.price
		return money(first), _("per {0}, billed each {1}").format(unit, per)
	if p.pricing_model == "Flat":
		return money(p.price), _("per {0}").format(per)
	if p.pricing_model == "Per Unit":
		return money(p.price), _("per seat per {0}").format(per)
	if p.pricing_model == "Package":
		return money(p.price), _("per {0:g} units per {1}").format(p.package_size, per)
	tiers = calc.sort_tiers(p.tiers)
	return _("From {0}").format(money(tiers[-1]["unit_price"] if tiers else 0)), _(
		"per seat per {0}, cheaper in volume"
	).format(per)


def quote(plan: str, quantity: float, coupon: str | None = None) -> dict:
	p = pricing_plan(plan)
	amount = line_amount(plan, quantity) if p.usage_type == "Licensed" else 0.0
	discount, problem = 0.0, None
	if coupon:
		problem = check_coupon(coupon, [plan], p.currency, throw=False)
		if not problem:
			discount = coupon_discount(coupon, 0, amount)
	return {
		"amount": amount,
		"discount": discount,
		"total": calc.money(amount - discount + p.setup_fee),
		"setup_fee": p.setup_fee,
		"trial_days": p.trial_days,
		"currency": p.currency,
		"coupon_problem": problem,
		"per": interval_label(p.billing_interval, p.interval_count),
	}


def _customer_group() -> str:
	return (
		setting("customer_group")
		or frappe.db.get_single_value("Selling Settings", "customer_group")
		or frappe.db.get_value("Customer Group", {"is_group": 0})
	)


def _territory() -> str:
	return (
		setting("territory")
		or frappe.db.get_single_value("Selling Settings", "territory")
		or frappe.db.get_value("Territory", {"is_group": 0})
	)


def ensure_customer(user: str) -> str:
	"""The user's customer, created with a contact on the first signup."""
	existing = customers_for_user(user)
	if existing:
		return existing[0]
	full_name = frappe.db.get_value("User", user, "full_name") or user
	customer = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": full_name,
			"customer_type": "Individual",
			"customer_group": _customer_group(),
			"territory": _territory(),
		}
	).insert(ignore_permissions=True)
	first, *rest = full_name.split(" ", 1)
	contact = frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": first,
			"last_name": rest[0] if rest else None,
			"user": user,
			"email_ids": [{"email_id": user, "is_primary": 1}],
			"links": [{"link_doctype": "Customer", "link_name": customer.name}],
		}
	).insert(ignore_permissions=True)
	frappe.db.set_value(
		"Customer", customer.name, {"customer_primary_contact": contact.name, "email_id": user}
	)
	# ERPNext's Customer role lets the user open their own invoices on the website
	if frappe.db.exists("Role", "Customer") and "Customer" not in frappe.get_roles(user):
		frappe.get_doc("User", user).add_roles("Customer")
	return customer.name


def start_signup(plan: str, quantity: float, coupon: str | None) -> str:
	from subs_bill.utils import stripe
	from subs_bill.utils.settings import run_as

	user = frappe.session.user
	if user == "Guest":
		raise frappe.PermissionError(_("Please log in or sign up first."))
	if not setting("allow_signup") or not stripe.enabled():
		frappe.throw(_("Online signup is not open. Please contact us."))
	p = pricing_plan(plan)
	if p.usage_type == "Metered":
		quantity = 1
	if coupon:
		check_coupon(coupon, [plan], p.currency)
	with run_as():
		customer = ensure_customer(user)
		for name in frappe.get_all(
			"SaaS Subscription", {"customer": customer, "status": ("in", LIVE)}, pluck="name"
		):
			plans = frappe.get_all(
				"SaaS Subscription Item", {"parent": name, "parenttype": "SaaS Subscription"}, pluck="plan"
			)
			if any(get_plan(x).product == p.product for x in plans):
				frappe.throw(
					_("You already subscribe to {0}: change your plan in your account instead.").format(
						p.product
					)
				)
		for name in frappe.get_all(
			"SaaS Subscription", {"customer": customer, "status": "Incomplete"}, pluck="name"
		):
			frappe.delete_doc("SaaS Subscription", name, ignore_permissions=True, force=True)
		sub = frappe.get_doc(
			{
				"doctype": "SaaS Subscription",
				"customer": customer,
				"currency": p.currency,
				"start_date": today(),
				"status": "Incomplete",
				"source": "Portal",
				"collection_method": "Charge Card",
				"billing_email": user,
				"coupon": coupon,
				"items": [{"plan": plan, "quantity": flt(quantity)}],
			}
		)
		sub.flags.ignore_permissions = True
		sub.insert()
		session = stripe.checkout_for_card(
			sub.name,
			customer,
			p.currency,
			frappe.utils.get_url("/my-subscriptions?welcome=1"),
			frappe.utils.get_url("/pricing"),
		)
	return session["url"]


def _change_doc(sub, new_plan: str, quantity):
	pricing_plan(new_plan)
	current = next((r for r in sub.items if get_plan(r.plan).usage_type == "Licensed"), sub.items[0])
	same_plan = new_plan == current.plan
	if get_plan(new_plan).product != get_plan(current.plan).product:
		frappe.throw(_("Pick a plan of the same product."))
	doc = frappe.get_doc(
		{
			"doctype": "SaaS Subscription Change",
			"subscription": sub.name,
			"change_type": "Change Quantity" if same_plan else "Change Plan",
			"current_plan": current.plan,
			"new_plan": None if same_plan else new_plan,
			"new_quantity": flt(quantity) or None,
		}
	)
	doc.flags.ignore_permissions = True
	return doc


def change_preview(sub, new_plan: str, quantity=None) -> dict:
	from subs_bill.utils.changes import prepare

	doc = _change_doc(sub, new_plan, quantity)
	prepare(doc)
	return {
		k: doc.get(k)
		for k in (
			"change_type",
			"effective",
			"effective_date",
			"credit_amount",
			"charge_amount",
			"net_amount",
			"old_mrr",
			"new_mrr",
			"currency",
		)
	} | {"currency": sub.currency}


def change_plan(sub, new_plan: str, quantity=None) -> dict:
	doc = _change_doc(sub, new_plan, quantity)
	doc.insert()
	doc.submit()
	return {
		"name": doc.name,
		"status": doc.status,
		"sales_invoice": doc.sales_invoice,
		"effective_date": doc.effective_date,
	}


# ---------------------------------------------------------------- page contexts
def pricing_context(interval: str | None = None) -> dict:
	plans = frappe.get_all(
		"SaaS Plan",
		filters={"show_on_pricing_page": 1, "is_active": 1},
		fields=[
			"name",
			"product",
			"billing_interval",
			"featured",
			"tagline",
			"features",
			"display_order",
			"trial_days",
		],
		order_by="display_order, monthly_equivalent",
	)
	intervals = sorted(
		{p.billing_interval for p in plans}, key=lambda i: ("Day", "Week", "Month", "Year").index(i)
	)
	chosen = (
		interval
		if interval in intervals
		else ("Month" if "Month" in intervals else (intervals[0] if intervals else None))
	)
	cards = []
	for row in plans:
		if row.billing_interval != chosen:
			continue
		p = get_plan(row.name)
		price, per = price_text(p)
		cards.append(
			{
				"name": row.name,
				"title": p.plan_name,
				"product": p.product,
				"tagline": row.tagline,
				"featured": row.featured,
				"price": price,
				"per": per,
				"trial_days": row.trial_days,
				"setup_fee": frappe.format(p.setup_fee, {"fieldtype": "Currency", "options": p.currency})
				if p.setup_fee
				else None,
				"features": [f.strip() for f in (row.features or "").splitlines() if f.strip()],
			}
		)
	return {
		"plans": cards,
		"intervals": intervals,
		"interval": chosen,
		"title": setting("pricing_title") or _("Pricing"),
		"intro": setting("pricing_intro"),
		"signup_open": bool(setting("allow_signup")),
	}


def subscribe_context(plan: str) -> dict:
	p = pricing_plan(plan)
	price, per = price_text(p)
	return {
		"plan": p,
		"price": price,
		"per": per,
		"asks_quantity": p.usage_type == "Licensed" and p.pricing_model != "Flat",
		"quote": quote(plan, max(p.min_quantity or 1, 1)),
	}


def my_subscriptions_context() -> dict:
	from subs_bill.utils.billing import preview
	from subs_bill.utils.emails import pay_url
	from subs_bill.utils.usage import period_usage

	customers = customers_for_user()
	subs = []
	for name in frappe.get_all(
		"SaaS Subscription",
		filters={"customer": ("in", customers or [""]), "status": ("!=", "Draft")},
		order_by="creation desc",
		pluck="name",
	):
		sub = frappe.get_doc("SaaS Subscription", name)
		live = sub.status in LIVE
		product = get_plan(sub.items[0].plan).product
		options = []
		if live:
			options = [
				{"name": p.name, "label": p.plan_name}
				for p in frappe.get_all(
					"SaaS Plan",
					{
						"product": product,
						"is_active": 1,
						"show_on_pricing_page": 1,
						"currency": sub.currency,
						"billing_interval": sub.billing_interval,
					},
					["name", "plan_name"],
					order_by="display_order, monthly_equivalent",
				)
			]
		subs.append(
			{
				"doc": sub,
				"live": live,
				"preview": preview(sub) if live else None,
				"usage": period_usage(sub.name, sub.current_period_start, sub.current_period_end)
				if live and sub.current_period_start
				else [],
				"card": frappe.db.get_value("SaaS Payment Method", sub.payment_method, "title")
				if sub.payment_method
				else None,
				"plans": options,
				"current_licensed": next(
					(r for r in sub.items if get_plan(r.plan).usage_type == "Licensed"), None
				),
			}
		)
	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"customer": ("in", customers or [""]), "docstatus": 1, "saas_subscription": ("is", "set")},
		fields=[
			"name",
			"posting_date",
			"grand_total",
			"outstanding_amount",
			"currency",
			"status",
			"saas_period_start",
			"saas_period_end",
		],
		order_by="posting_date desc",
		limit=24,
	)
	for inv in invoices:
		inv["pay_url"] = pay_url(inv.name) if flt(inv.outstanding_amount) > 0 else None
	reasons = frappe.get_all("SaaS Cancellation Reason", {"is_voluntary": 1}, pluck="name", order_by="name")
	return {"subscriptions": subs, "invoices": invoices, "reasons": reasons, "has_customer": bool(customers)}


def pay_context(invoice: str, key: str) -> dict:
	import hmac

	from subs_bill.utils.emails import invoice_key
	from subs_bill.utils.payments import amount_due

	if not invoice or not hmac.compare_digest(invoice_key(invoice), key or ""):
		return {"invalid": True}
	si = frappe.get_doc("Sales Invoice", invoice)
	if si.docstatus != 1:
		return {"invalid": True}
	return {
		"invalid": False,
		"si": si,
		"due": amount_due(si),
		"lines": [{"description": r.description, "amount": r.amount} for r in si.items],
		"card_payments": bool(setting("stripe_enabled")),
	}
