"""Demo data: a small SaaS company played day by day through the real billing code.

Customers sign up over the past months, trials convert, plans change, usage arrives, most invoices are
paid and a few are not (dunning cancels them), so every report and the metrics page have history.
Emails are muted while it runs.
"""

import random
from datetime import timedelta

import frappe
from frappe import _
from frappe.utils import add_days, getdate, nowdate

from subs_bill.utils.settings import clear_cache, get_company

PRODUCT = "CloudDesk"
METER = "API Calls"
PLANS = [
	# name, interval, model, price, trial, tiers, extra
	(
		"CloudDesk Starter",
		"Month",
		"Flat",
		19,
		14,
		None,
		{"tagline": "For one person", "features": "1 seat\n5 projects\nEmail support", "display_order": 1},
	),
	(
		"CloudDesk Team",
		"Month",
		"Per Unit",
		12,
		14,
		None,
		{
			"tagline": "Per seat, for growing teams",
			"features": "Unlimited projects\nShared inbox\nPriority support",
			"featured": 1,
			"display_order": 2,
			"min_quantity": 2,
		},
	),
	(
		"CloudDesk Business",
		"Month",
		"Volume",
		0,
		0,
		[(25, 11), (100, 9), (0, 7)],
		{
			"tagline": "Volume pricing from 10 seats",
			"features": "Everything in Team\nSSO and audit log\nAccount manager",
			"display_order": 3,
			"min_quantity": 10,
			"setup_fee": 250,
		},
	),
	(
		"CloudDesk Starter Yearly",
		"Year",
		"Flat",
		190,
		14,
		None,
		{"tagline": "Two months free", "features": "1 seat\n5 projects\nEmail support", "display_order": 1},
	),
	(
		"CloudDesk Team Yearly",
		"Year",
		"Per Unit",
		120,
		14,
		None,
		{
			"tagline": "Two months free",
			"features": "Unlimited projects\nShared inbox\nPriority support",
			"featured": 1,
			"display_order": 2,
			"min_quantity": 2,
		},
	),
	(
		"CloudDesk API",
		"Month",
		"Tiered",
		0,
		0,
		[(100000, 0.002), (1000000, 0.001), (0, 0.0005)],
		{
			"usage_type": "Metered",
			"included_units": 10000,
			"tagline": "Pay as you go",
			"features": "10,000 calls included\nThen from $0.002 per call",
			"display_order": 4,
		},
	),
]
CUSTOMERS = [
	"Northwind Labs", "Bluefin Analytics", "Cedar & Co", "Orbit Robotics", "Pine Street Bakery", "Quartz Legal",
	"Riverbend Clinic", "Summit Outdoor", "Tidewater Freight", "Umbra Studio", "Vertex Fitness", "Willow Schools",
	"Zenith Travel", "Atlas Dental", "Beacon Realty", "Copperleaf Farms",
]  # fmt: skip


@frappe.whitelist(methods=["POST"])
def load(months: int = 8):
	from subs_bill.utils.roles import require_manager

	require_manager()
	if frappe.db.exists("SaaS Product", PRODUCT):
		frappe.throw(_("The demo data is already loaded."))
	frappe.enqueue("subs_bill.utils.demo.build", months=int(months), queue="long", timeout=3000)
	return _("Building the demo in the background. Refresh the SaaS Metrics page in a few minutes.")


def _item(code: str, name: str) -> str:
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": code,
				"item_name": name,
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}) or "All Item Groups",
				"stock_uom": "Nos",
				"is_stock_item": 0,
				"include_item_in_manufacturing": 0,
				"is_sales_item": 1,
			}
		).insert(ignore_permissions=True)
	return code


def setup_catalog(currency: str):
	item = _item("CLOUDDESK-SUB", "CloudDesk Subscription")
	one_off = _item("CLOUDDESK-ONEOFF", "CloudDesk Services")
	api_item = _item("CLOUDDESK-API", "CloudDesk API Usage")
	settings = frappe.get_single("SubsBill Settings")
	settings.one_off_item = settings.one_off_item or one_off
	settings.default_currency = settings.default_currency or currency
	settings.pricing_intro = settings.pricing_intro or "Start free, add seats as you grow, cancel any time."
	settings.flags.ignore_permissions = True
	settings.save()
	frappe.get_doc(
		{
			"doctype": "SaaS Product",
			"product_name": PRODUCT,
			"item": item,
			"description": "Team inbox and projects",
		}
	).insert(ignore_permissions=True)
	if not frappe.db.exists("SaaS Meter", METER):
		frappe.get_doc(
			{"doctype": "SaaS Meter", "meter_name": METER, "unit": "calls", "aggregation": "Sum"}
		).insert(ignore_permissions=True)
	for name, interval, model, price, trial, tiers, extra in PLANS:
		doc = frappe.get_doc(
			{
				"doctype": "SaaS Plan",
				"plan_name": name,
				"product": PRODUCT,
				"currency": currency,
				"billing_interval": interval,
				"pricing_model": model,
				"price": price,
				"trial_days": trial,
				"show_on_pricing_page": 1,
				"tiers": [{"up_to": u, "unit_price": p} for u, p in (tiers or [])],
				**extra,
			}
		)
		if doc.get("usage_type") == "Metered":
			doc.meter = METER
			doc.item = api_item
		doc.insert(ignore_permissions=True)
	for code, kind, value, duration, cycles in (
		("LAUNCH20", "Percent", 20, "Repeating", 3),
		("WELCOME10", "Amount", 10, "Once", 0),
	):
		if not frappe.db.exists("SaaS Coupon", code):
			frappe.get_doc(
				{
					"doctype": "SaaS Coupon",
					"coupon_code": code,
					"coupon_name": code.title(),
					"discount_type": kind,
					"percent_off": value if kind == "Percent" else 0,
					"amount_off": value if kind == "Amount" else 0,
					"currency": currency if kind == "Amount" else None,
					"duration": duration,
					"duration_cycles": cycles,
				}
			).insert(ignore_permissions=True)


def _customer(name: str) -> str:
	if frappe.db.exists("Customer", name):
		return name
	from subs_bill.portal import _customer_group, _territory

	doc = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": name,
			"customer_type": "Company",
			"customer_group": _customer_group(),
			"territory": _territory(),
		}
	).insert(ignore_permissions=True)
	return doc.name


def _set_day(day):
	frappe.flags.subs_bill_today = getdate(day)


def _pay_open_invoices(day, skip: set[str]):
	from subs_bill.utils.payments import make_payment_entry

	for si in frappe.get_all(
		"Sales Invoice",
		filters={
			"docstatus": 1,
			"outstanding_amount": (">", 0),
			"saas_subscription": ("is", "set"),
			"posting_date": ("<=", add_days(day, -2)),
		},
		fields=["name", "saas_subscription", "outstanding_amount"],
	):
		if si.saas_subscription in skip:
			continue
		make_payment_entry(si.name, si.outstanding_amount, f"DEMO-{si.name}", posting_date=day)


def build(months: int = 8):
	"""Play the demo from `months` ago (inside the current fiscal year) up to today."""
	from erpnext.accounts.utils import get_fiscal_year

	from subs_bill.utils.billing import bill_subscription, due_subscriptions
	from subs_bill.utils.dunning import run_dunning
	from subs_bill.utils.metrics import take_snapshot
	from subs_bill.utils.subscriptions import activate, cancel
	from subs_bill.utils.usage import record

	rng = random.Random(42)
	frappe.flags.mute_emails = True
	company = get_company()
	currency = frappe.get_cached_value("Company", company, "default_currency")
	today = getdate(nowdate())
	fy_start = getdate(get_fiscal_year(today, company=company)[1])
	start = max(today - timedelta(days=30 * months), fy_start)
	setup_catalog(currency)
	clear_cache()

	# who signs up when, on what, and what happens to them later
	plans = [
		"CloudDesk Starter",
		"CloudDesk Team",
		"CloudDesk Team",
		"CloudDesk Business",
		"CloudDesk Starter Yearly",
		"CloudDesk Team Yearly",
	]
	span = max((today - start).days - 20, 1)
	script = []
	for i, name in enumerate(CUSTOMERS):
		plan = plans[i % len(plans)]
		qty = {
			"CloudDesk Team": rng.randint(3, 15),
			"CloudDesk Team Yearly": rng.randint(2, 8),
			"CloudDesk Business": rng.randint(12, 60),
		}.get(plan, 1)
		joined = start + timedelta(days=int(span * i / len(CUSTOMERS)) + rng.randint(0, 6))
		fate = rng.choice(["stay", "stay", "stay", "upgrade", "seats", "cancel", "unpaid", "api"])
		script.append(
			{
				"customer": name,
				"plan": plan,
				"qty": qty,
				"day": joined,
				"fate": fate,
				"coupon": "LAUNCH20" if i % 5 == 0 else None,
			}
		)
	subs: dict[str, str] = {}
	unpaid: set[str] = set()
	day = start
	while day <= today:
		_set_day(day)
		for s in script:
			if s["day"] == day:
				items = [{"plan": s["plan"], "quantity": s["qty"]}]
				if s["fate"] == "api":
					items.append({"plan": "CloudDesk API", "quantity": 1})
				sub = frappe.get_doc(
					{
						"doctype": "SaaS Subscription",
						"customer": _customer(s["customer"]),
						"currency": currency,
						"start_date": day,
						"coupon": s["coupon"],
						"collection_method": "Send Invoice",
						"source": "Desk",
						"items": items,
					}
				).insert(ignore_permissions=True)
				activate(sub, day)
				subs[s["customer"]] = sub.name
				if s["fate"] == "unpaid":
					unpaid.add(sub.name)
			name = subs.get(s["customer"])
			if not name:
				continue
			age = (day - s["day"]).days
			sub = frappe.get_doc("SaaS Subscription", name)
			if sub.status not in ("Trialing", "Active", "Past Due"):
				continue
			if s["fate"] == "api" and sub.status == "Active":
				record(
					name,
					METER,
					rng.randint(200, 2500) * (1 + age // 30),
					f"{day} 12:00:00",
					f"demo-{name}-{day}",
					source="Import",
				)
			if age == 45 and s["fate"] in ("upgrade", "seats") and sub.billing_interval == "Month":
				row = sub.items[0]
				change = frappe.get_doc(
					{
						"doctype": "SaaS Subscription Change",
						"subscription": name,
						"change_type": "Change Plan"
						if s["fate"] == "upgrade" and row.plan == "CloudDesk Starter"
						else "Change Quantity",
						"current_plan": row.plan,
						"new_plan": "CloudDesk Team"
						if s["fate"] == "upgrade" and row.plan == "CloudDesk Starter"
						else None,
						"new_quantity": 3
						if row.plan == "CloudDesk Starter"
						else row.quantity + rng.randint(2, 6),
					}
				)
				if change.change_type == "Change Quantity" and row.plan == "CloudDesk Starter":
					continue
				change.insert(ignore_permissions=True)
				change.submit()
			if age == 75 and s["fate"] == "cancel":
				reason = rng.choice(
					["Too expensive", "Missing features", "Switched to a competitor", "No longer needed"]
				)
				cancel(sub, immediately=False, reason=reason, note="Demo", today=day)
		for name in due_subscriptions(day):
			bill_subscription(name, day)
		_pay_open_invoices(day, unpaid)
		run_dunning(day)
		if day.weekday() == 6 or day == today:
			take_snapshot(day)
		frappe.db.commit()
		day += timedelta(days=1)
	frappe.flags.subs_bill_today = None
	frappe.flags.mute_emails = False
	frappe.db.commit()
	return len(subs)
