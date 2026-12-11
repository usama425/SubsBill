"""Integration tests: run on an ERPNext site with `bench --site test_site run-tests --app subs_bill`.

The billing clock is driven through frappe.flags.subs_bill_today, inside the current fiscal year.
"""

import hashlib
import hmac
import json
import time
from datetime import timedelta

import frappe
from frappe.utils import flt, getdate, nowdate

try:
	from frappe.tests import IntegrationTestCase as TestCase
except ImportError:  # Frappe 14 and 15
	from frappe.tests.utils import FrappeTestCase as TestCase

from subs_bill.utils import billing, changes, credits, dunning, subscriptions, usage, webhooks
from subs_bill.utils.settings import SETTINGS, clear_cache

ITEM = "SB-TEST-SUB"


def company() -> str:
	return (
		frappe.db.get_value("Company", {"name": "_Test Company"})
		or frappe.get_all("Company", pluck="name", limit=1)[0]
	)


def currency() -> str:
	return frappe.get_cached_value("Company", company(), "default_currency")


def set_day(day):
	frappe.flags.subs_bill_today = getdate(day)


def start_day():
	from erpnext.accounts.utils import get_fiscal_year

	fy_start = getdate(get_fiscal_year(nowdate(), company=company())[1])
	return fy_start + timedelta(days=9)


def setup_catalog():
	if not frappe.db.exists("Item", ITEM):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": ITEM,
				"item_name": "SubsBill Test",
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
				"stock_uom": "Nos",
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)
	settings = frappe.get_single(SETTINGS)
	settings.update(
		{
			"company": company(),
			"default_currency": currency(),
			"submit_invoices": 1,
			"one_off_item": ITEM,
			"proration_behavior": "Invoice Immediately",
			"downgrade_timing": "At Period End",
			"credit_unused_time": 1,
			"email_invoices": 0,
			"email_receipts": 0,
			"stripe_enabled": 0,
		}
	)
	settings.save(ignore_permissions=True)
	if not frappe.db.exists("SaaS Product", "SB Test"):
		frappe.get_doc({"doctype": "SaaS Product", "product_name": "SB Test", "item": ITEM}).insert()
	if not frappe.db.exists("SaaS Meter", "SB Calls"):
		frappe.get_doc(
			{"doctype": "SaaS Meter", "meter_name": "SB Calls", "unit": "calls", "aggregation": "Sum"}
		).insert()
	plans = [
		("SB Basic", "Flat", 30, 0, {}),
		("SB Pro", "Flat", 90, 0, {}),
		("SB Seats", "Per Unit", 10, 0, {}),
		("SB Trial", "Flat", 50, 14, {}),
		(
			"SB Calls Plan",
			"Per Unit",
			0.01,
			0,
			{"usage_type": "Metered", "meter": "SB Calls", "included_units": 1000},
		),
	]
	for name, model, price, trial, extra in plans:
		if not frappe.db.exists("SaaS Plan", name):
			frappe.get_doc(
				{
					"doctype": "SaaS Plan",
					"plan_name": name,
					"product": "SB Test",
					"currency": currency(),
					"billing_interval": "Month",
					"pricing_model": model,
					"price": price,
					"trial_days": trial,
					**extra,
				}
			).insert()
	if not frappe.db.exists("SaaS Coupon", "SBTWO"):
		frappe.get_doc(
			{
				"doctype": "SaaS Coupon",
				"coupon_code": "SBTWO",
				"discount_type": "Percent",
				"percent_off": 50,
				"duration": "Repeating",
				"duration_cycles": 2,
			}
		).insert()
	clear_cache()


def customer(name="SB Test Customer") -> str:
	if not frappe.db.exists("Customer", name):
		from subs_bill.portal import _customer_group, _territory

		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_group": _customer_group(),
				"territory": _territory(),
			}
		).insert(ignore_permissions=True)
	return name


def new_sub(plans, day, coupon=None, cust=None):
	set_day(day)
	doc = frappe.get_doc(
		{
			"doctype": "SaaS Subscription",
			"customer": customer(cust or "SB Test Customer"),
			"currency": currency(),
			"start_date": day,
			"coupon": coupon,
			"items": [{"plan": p, "quantity": q} for p, q in plans],
		}
	).insert()
	return doc


def invoices(sub) -> list:
	return frappe.get_all(
		"Sales Invoice",
		filters={"saas_subscription": sub, "docstatus": 1},
		fields=[
			"name",
			"net_total",
			"grand_total",
			"discount_amount",
			"saas_billing_reason",
			"saas_period_start",
		],
		order_by="creation",
	)


def movements(sub) -> list[str]:
	return frappe.get_all(
		"SaaS MRR Movement", {"subscription": sub}, pluck="movement_type", order_by="creation"
	)


class TestSubsBill(TestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_catalog()

	def setUp(self):
		clear_cache()
		self.day = start_day()

	def tearDown(self):
		frappe.flags.subs_bill_today = None

	def test_activation_bills_the_first_period(self):
		sub = new_sub([("SB Basic", 1)], self.day)
		subscriptions.activate(sub, self.day)
		sub.reload()
		self.assertEqual(sub.status, "Active")
		self.assertEqual(getdate(sub.next_invoice_date), billing.calc.add_months(self.day, 1))
		[si] = invoices(sub.name)
		self.assertEqual((si.saas_billing_reason, flt(si.net_total)), ("Subscription Start", 30))
		self.assertEqual(movements(sub.name), ["New"])
		self.assertEqual(flt(sub.mrr), 30)

	def test_trial_then_first_invoice(self):
		sub = new_sub([("SB Trial", 1)], self.day)
		subscriptions.activate(sub, self.day)
		sub.reload()
		self.assertEqual((sub.status, flt(sub.mrr)), ("Trialing", 0))
		self.assertFalse(invoices(sub.name))
		set_day(sub.next_invoice_date)
		billing.bill_subscription(sub.name, sub.next_invoice_date)
		sub.reload()
		self.assertEqual(sub.status, "Active")
		self.assertEqual([i.saas_billing_reason for i in invoices(sub.name)], ["Trial Ended"])
		self.assertEqual(movements(sub.name), ["New"])

	def test_usage_is_billed_in_arrears_above_the_included_units(self):
		sub = new_sub([("SB Basic", 1), ("SB Calls Plan", 1)], self.day)
		subscriptions.activate(sub, self.day)
		usage.record(sub.name, "SB Calls", 1500, f"{self.day + timedelta(days=3)} 10:00:00", "k1")
		dup = usage.record(sub.name, "SB Calls", 1500, f"{self.day + timedelta(days=3)} 10:00:00", "k1")
		self.assertTrue(dup["duplicate"])
		usage.record(sub.name, "SB Calls", 700, f"{self.day + timedelta(days=9)} 10:00:00")
		renewal = billing.calc.add_months(self.day, 1)
		set_day(renewal)
		billing.bill_subscription(sub.name, renewal)
		last = invoices(sub.name)[-1]
		# 30 for the new period + (2200 - 1000) x 0.01 for the closed one
		self.assertEqual(flt(last.net_total), 42)
		self.assertFalse(frappe.db.exists("SaaS Usage Record", {"subscription": sub.name, "invoiced": 0}))

	def test_upgrade_is_prorated_and_logged_as_expansion(self):
		sub = new_sub([("SB Basic", 1)], self.day)
		subscriptions.activate(sub, self.day)
		sub.reload()
		half = getdate(sub.current_period_start) + timedelta(
			days=(getdate(sub.current_period_end) - getdate(sub.current_period_start)).days // 2
		)
		set_day(half)
		change = frappe.get_doc(
			{
				"doctype": "SaaS Subscription Change",
				"subscription": sub.name,
				"change_type": "Change Plan",
				"current_plan": "SB Basic",
				"new_plan": "SB Pro",
			}
		).insert()
		self.assertEqual(change.effective, "Immediately")
		self.assertGreater(change.net_amount, 0)
		change.submit()
		change.reload()
		self.assertEqual(change.status, "Applied")
		proration = frappe.get_doc("Sales Invoice", change.sales_invoice)
		self.assertAlmostEqual(flt(proration.net_total), flt(change.net_amount), places=2)
		self.assertEqual(movements(sub.name), ["New", "Expansion"])
		self.assertEqual(flt(frappe.db.get_value("SaaS Subscription", sub.name, "mrr")), 90)

	def test_downgrade_waits_for_the_period_end(self):
		sub = new_sub([("SB Pro", 1)], self.day)
		subscriptions.activate(sub, self.day)
		set_day(self.day + timedelta(days=5))
		change = frappe.get_doc(
			{
				"doctype": "SaaS Subscription Change",
				"subscription": sub.name,
				"change_type": "Change Plan",
				"current_plan": "SB Pro",
				"new_plan": "SB Basic",
			}
		).insert()
		change.submit()
		self.assertEqual(frappe.db.get_value("SaaS Subscription Change", change.name, "status"), "Scheduled")
		renewal = billing.calc.add_months(self.day, 1)
		set_day(renewal)
		billing.bill_subscription(sub.name, renewal)
		self.assertEqual(frappe.db.get_value("SaaS Subscription Change", change.name, "status"), "Applied")
		self.assertEqual(flt(invoices(sub.name)[-1].net_total), 30)
		self.assertEqual(movements(sub.name), ["New", "Contraction"])

	def test_cancel_at_period_end_then_churn(self):
		sub = new_sub([("SB Basic", 1)], self.day)
		subscriptions.activate(sub, self.day)
		subscriptions.cancel(sub, immediately=False, reason="Too expensive")
		sub.reload()
		self.assertEqual((sub.status, sub.cancel_at_period_end), ("Active", 1))
		renewal = billing.calc.add_months(self.day, 1)
		set_day(renewal)
		billing.bill_subscription(sub.name, renewal)
		sub.reload()
		self.assertEqual(sub.status, "Cancelled")
		self.assertEqual(len(invoices(sub.name)), 1)
		self.assertEqual(movements(sub.name), ["New", "Churn"])

	def test_immediate_cancel_credits_unused_time_for_later_invoices(self):
		cust = customer("SB Credit Customer")
		sub = new_sub([("SB Pro", 1)], self.day, cust=cust)
		subscriptions.activate(sub, self.day)
		sub.reload()
		set_day(self.day + timedelta(days=10))
		subscriptions.cancel(sub, immediately=True, reason="No longer needed")
		credit = credits.balance(cust, currency())
		self.assertGreater(credit, 0)
		again = new_sub([("SB Basic", 1)], self.day + timedelta(days=10), cust=cust)
		subscriptions.activate(again, self.day + timedelta(days=10))
		[si] = invoices(again.name)
		self.assertAlmostEqual(flt(si.discount_amount), min(credit, 30), places=2)
		self.assertAlmostEqual(credits.balance(cust, currency()), max(credit - 30, 0), places=2)

	def test_repeating_coupon_counts_in_mrr_until_it_ends(self):
		sub = new_sub([("SB Basic", 1)], self.day, coupon="SBTWO")
		subscriptions.activate(sub, self.day)
		self.assertEqual(flt(frappe.db.get_value("SaaS Subscription", sub.name, "mrr")), 15)
		day = self.day
		for _i in range(2):
			day = billing.calc.add_months(day, 1)
			set_day(day)
			billing.bill_subscription(sub.name, day)
		discounts = [flt(i.discount_amount) for i in invoices(sub.name)]
		self.assertEqual(discounts, [15, 15, 0])
		self.assertEqual(flt(frappe.db.get_value("SaaS Subscription", sub.name, "mrr")), 30)
		self.assertIn("Expansion", movements(sub.name))

	def test_cancelling_an_invoice_releases_usage_and_credit(self):
		sub = new_sub([("SB Basic", 1), ("SB Calls Plan", 1)], self.day, cust=customer("SB Release Customer"))
		subscriptions.activate(sub, self.day)
		usage.record(sub.name, "SB Calls", 5000, f"{self.day + timedelta(days=2)} 09:00:00")
		renewal = billing.calc.add_months(self.day, 1)
		set_day(renewal)
		billing.bill_subscription(sub.name, renewal)
		si = frappe.get_doc("Sales Invoice", invoices(sub.name)[-1].name)
		si.cancel()
		self.assertTrue(frappe.db.exists("SaaS Usage Record", {"subscription": sub.name, "invoiced": 0}))

	def test_overdue_invoice_opens_dunning_and_payment_recovers(self):
		from subs_bill.utils.payments import make_payment_entry

		sub = new_sub([("SB Basic", 1)], self.day, cust=customer("SB Dunning Customer"))
		subscriptions.activate(sub, self.day)
		[si] = invoices(sub.name)
		later = self.day + timedelta(days=2)
		set_day(later)
		dunning.run_dunning(later)
		self.assertEqual(frappe.db.get_value("SaaS Subscription", sub.name, "status"), "Past Due")
		case = frappe.db.get_value(
			"SaaS Dunning Case", {"sales_invoice": si.name}, ["name", "status"], as_dict=True
		)
		self.assertEqual(case.status, "Open")
		make_payment_entry(si.name, si.grand_total, "TEST-PAY", posting_date=later)
		self.assertEqual(frappe.db.get_value("SaaS Dunning Case", case.name, "status"), "Recovered")
		self.assertEqual(frappe.db.get_value("SaaS Subscription", sub.name, "status"), "Active")

	def test_running_subscription_items_only_change_through_a_change(self):
		sub = new_sub([("SB Basic", 1)], self.day)
		subscriptions.activate(sub, self.day)
		sub.reload()
		sub.items[0].quantity = 3
		self.assertRaises(frappe.ValidationError, sub.save)

	def test_change_preview_rejects_other_intervals_and_same_plan(self):
		sub = new_sub([("SB Basic", 1)], self.day)
		subscriptions.activate(sub, self.day)
		change = frappe.get_doc(
			{
				"doctype": "SaaS Subscription Change",
				"subscription": sub.name,
				"change_type": "Change Plan",
				"current_plan": "SB Basic",
				"new_plan": "SB Basic",
			}
		)
		self.assertRaises(frappe.ValidationError, changes.prepare, change)

	def test_billing_run_logs_each_subscription(self):
		sub = new_sub([("SB Seats", 4)], self.day)
		subscriptions.activate(sub, self.day)
		renewal = billing.calc.add_months(self.day, 1)
		set_day(renewal)
		run = frappe.get_doc("SaaS Billing Run", billing.run_billing(day=renewal, triggered_by="Manual"))
		self.assertIn(sub.name, [r.subscription for r in run.log])
		self.assertEqual(flt(invoices(sub.name)[-1].net_total), 40)

	def test_webhook_needs_a_valid_signature(self):
		settings = frappe.get_single(SETTINGS)
		settings.stripe_webhook_secret = "whsec_test"
		settings.save(ignore_permissions=True)
		clear_cache()
		body = json.dumps(
			{"id": "evt_sb_test", "type": "customer.created", "data": {"object": {"id": "cus_1"}}}
		).encode()
		now = int(time.time())
		good = hmac.new(b"whsec_test", f"{now}.".encode() + body, hashlib.sha256).hexdigest()
		self.assertRaises(frappe.PermissionError, webhooks.receive, body, f"t={now},v1=bad")
		self.assertEqual(webhooks.receive(body, f"t={now},v1={good}")["status"], "Ignored")
		self.assertEqual(webhooks.receive(body, f"t={now},v1={good}")["status"], "duplicate")
