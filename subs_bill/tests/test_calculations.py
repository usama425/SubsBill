"""Unit tests for the pure billing maths (no database needed)."""

from datetime import date

from frappe.tests import UnitTestCase

from subs_bill.utils import calculations as calc

TIERS = [
	{"up_to": 100, "unit_price": 1.0, "flat_fee": 0},
	{"up_to": 0, "unit_price": 0.5, "flat_fee": 0},
	{"up_to": 1000, "unit_price": 0.8, "flat_fee": 0},
]


class TestPeriods(UnitTestCase):
	def test_month_end_anchor_survives_february(self):
		jan31 = date(2026, 1, 31)
		feb = calc.add_interval(jan31, "Month")
		self.assertEqual(feb, date(2026, 2, 28))
		self.assertEqual(calc.add_interval(feb, "Month", anchor_day=31), date(2026, 3, 31))

	def test_leap_year_and_yearly(self):
		self.assertEqual(calc.add_interval(date(2028, 2, 29), "Year"), date(2029, 2, 28))
		self.assertEqual(calc.add_interval(date(2026, 12, 15), "Month", 3), date(2027, 3, 15))

	def test_days_and_weeks(self):
		self.assertEqual(calc.add_interval(date(2026, 1, 1), "Day", 10), date(2026, 1, 11))
		self.assertEqual(calc.add_interval(date(2026, 1, 1), "Week", 2), date(2026, 1, 15))
		with self.assertRaises(ValueError):
			calc.add_interval(date(2026, 1, 1), "Fortnight")

	def test_period_end_is_inclusive(self):
		self.assertEqual(calc.period_end(date(2026, 1, 1), "Month"), date(2026, 1, 31))
		self.assertEqual(calc.period_end(date(2026, 1, 31), "Month"), date(2026, 2, 27))

	def test_periods_between_keep_the_anchor(self):
		periods = calc.periods_between(date(2026, 1, 31), date(2026, 4, 1), "Month")
		self.assertEqual([p[0] for p in periods], [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)])
		self.assertEqual(periods[1][1], date(2026, 3, 30))

	def test_trial_end(self):
		self.assertEqual(calc.trial_end(date(2026, 1, 1), 14), date(2026, 1, 14))
		self.assertIsNone(calc.trial_end(date(2026, 1, 1), 0))


class TestProration(UnitTestCase):
	def test_factor(self):
		start, end = date(2026, 4, 1), date(2026, 4, 30)
		self.assertEqual(calc.proration_factor(start, end, date(2026, 4, 16)), 0.5)
		self.assertEqual(calc.proration_factor(start, end, start), 1.0)
		self.assertEqual(calc.proration_factor(start, end, date(2026, 5, 1)), 0.0)

	def test_upgrade_and_downgrade(self):
		up = calc.prorate(30, 90, 0.5)
		self.assertEqual(up, {"credit": 15.0, "charge": 45.0, "net": 30.0})
		down = calc.prorate(90, 30, 0.5)
		self.assertEqual(down["net"], -30.0)

	def test_money_rounds_half_up(self):
		self.assertEqual(calc.money(2.675), 2.68)
		self.assertEqual(calc.money(-2.675), -2.68)
		self.assertEqual(calc.money(None), 0.0)


class TestPrices(UnitTestCase):
	def test_flat_and_per_unit(self):
		self.assertEqual(calc.price_for_quantity("Flat", 7, 49), 49.0)
		self.assertEqual(calc.price_for_quantity("Per Unit", 7, 10), 70.0)
		self.assertEqual(calc.price_for_quantity("Per Unit", -3, 10), 0.0)

	def test_graduated_tiers_price_each_band(self):
		# 100 x 1.0 + 900 x 0.8 + 500 x 0.5
		self.assertEqual(calc.price_for_quantity("Tiered", 1500, tiers=TIERS), 1070.0)
		self.assertEqual(calc.price_for_quantity("Tiered", 50, tiers=TIERS), 50.0)
		self.assertEqual(calc.price_for_quantity("Tiered", 0, tiers=TIERS), 0.0)

	def test_tier_flat_fees_apply_on_entry(self):
		tiers = [
			{"up_to": 10, "unit_price": 0, "flat_fee": 20},
			{"up_to": None, "unit_price": 2, "flat_fee": 5},
		]
		self.assertEqual(calc.price_for_quantity("Tiered", 5, tiers=tiers), 20.0)
		self.assertEqual(calc.price_for_quantity("Tiered", 12, tiers=tiers), 29.0)

	def test_volume_prices_every_unit_at_the_reached_tier(self):
		self.assertEqual(calc.price_for_quantity("Volume", 1500, tiers=TIERS), 750.0)
		self.assertEqual(calc.price_for_quantity("Volume", 1000, tiers=TIERS), 800.0)
		self.assertEqual(calc.price_for_quantity("Volume", 0, tiers=TIERS), 0.0)

	def test_package_rounds_up_blocks(self):
		self.assertEqual(calc.price_for_quantity("Package", 1001, 5, package_size=1000), 10.0)
		self.assertEqual(calc.price_for_quantity("Package", 1000, 5, package_size=1000), 5.0)
		self.assertEqual(calc.price_for_quantity("Package", 0, 5, package_size=1000), 0.0)

	def test_tier_validation(self):
		self.assertEqual(calc.validate_tiers(TIERS), [])
		self.assertTrue(calc.validate_tiers([{"up_to": 10, "unit_price": 1}]))
		self.assertTrue(
			calc.validate_tiers([{"up_to": 0, "unit_price": 1}, {"up_to": None, "unit_price": 2}])
		)
		self.assertTrue(
			calc.validate_tiers([{"up_to": 5, "unit_price": 1}, {"up_to": 5, "unit_price": 1}, {}])
		)

	def test_unknown_model(self):
		with self.assertRaises(ValueError):
			calc.price_for_quantity("Auction", 1, tiers=TIERS)


class TestUsage(UnitTestCase):
	RECORDS = [
		{"quantity": 5, "timestamp": "2026-04-01 10:00:00", "name": "a"},
		{"quantity": 9, "timestamp": "2026-04-03 10:00:00", "name": "b"},
		{"quantity": 2, "timestamp": "2026-04-02 10:00:00", "name": "c"},
	]

	def test_aggregations(self):
		self.assertEqual(calc.aggregate_usage(self.RECORDS, "Sum"), 16)
		self.assertEqual(calc.aggregate_usage(self.RECORDS, "Max"), 9)
		self.assertEqual(calc.aggregate_usage(self.RECORDS, "Last"), 9)
		self.assertEqual(calc.aggregate_usage(self.RECORDS, "Count"), 3)
		self.assertEqual(calc.aggregate_usage([], "Max"), 0)

	def test_included_units(self):
		self.assertEqual(calc.billable_usage(1200, 1000), 200)
		self.assertEqual(calc.billable_usage(800, 1000), 0)


class TestDiscounts(UnitTestCase):
	def test_coupon_amounts(self):
		self.assertEqual(calc.coupon_discount(200, "Percent", 25), 50.0)
		self.assertEqual(calc.coupon_discount(200, "Percent", 150), 200.0)
		self.assertEqual(calc.coupon_discount(30, "Amount", 50), 30.0)

	def test_coupon_duration(self):
		self.assertTrue(calc.coupon_active("Once", 0))
		self.assertFalse(calc.coupon_active("Once", 1))
		self.assertTrue(calc.coupon_active("Repeating", 2, 3))
		self.assertFalse(calc.coupon_active("Repeating", 3, 3))
		self.assertTrue(calc.coupon_active("Forever", 99))

	def test_credit_is_capped(self):
		self.assertEqual(calc.apply_credit(50, 30), 30.0)
		self.assertEqual(calc.apply_credit(20, 30), 20.0)
		self.assertEqual(calc.apply_credit(-5, 30), 0.0)


class TestMRR(UnitTestCase):
	def test_monthly_normalisation(self):
		self.assertEqual(calc.monthly_amount(1200, "Year"), 100.0)
		self.assertEqual(calc.monthly_amount(300, "Month", 3), 100.0)
		self.assertEqual(calc.monthly_amount(10, "Week"), 43.33)

	def test_movement_types(self):
		self.assertEqual(calc.classify_mrr_change(0, 50, False), "New")
		self.assertEqual(calc.classify_mrr_change(0, 50, True), "Reactivation")
		self.assertEqual(calc.classify_mrr_change(50, 80, True), "Expansion")
		self.assertEqual(calc.classify_mrr_change(80, 50, True), "Contraction")
		self.assertEqual(calc.classify_mrr_change(50, 0, True), "Churn")
		self.assertIsNone(calc.classify_mrr_change(50, 50, True))

	def test_bridge_and_metrics(self):
		movements = [
			{"movement_type": "New", "amount": 300},
			{"movement_type": "Expansion", "amount": 100},
			{"movement_type": "Contraction", "amount": -50},
			{"movement_type": "Churn", "amount": -100},
		]
		bridge = calc.mrr_bridge(1000, movements)
		self.assertEqual(bridge["End"], 1250.0)
		self.assertEqual(bridge["Net New"], 250.0)
		m = calc.saas_metrics(1000, 1250, 20, 23, 2, bridge)
		self.assertEqual(m["arr"], 15000.0)
		self.assertEqual(m["customer_churn_rate"], 10.0)
		self.assertEqual(m["revenue_churn_rate"], 15.0)
		self.assertEqual(m["net_revenue_retention"], 95.0)
		self.assertEqual(m["quick_ratio"], 2.67)
		self.assertEqual(m["ltv"], calc.money(1250 / 23 / 0.1))

	def test_metrics_without_history(self):
		m = calc.saas_metrics(0, 0, 0, 0, 0, calc.mrr_bridge(0, []))
		self.assertEqual((m["arpu"], m["ltv"], m["net_revenue_retention"]), (0.0, 0.0, 0.0))

	def test_cohorts(self):
		subs = [
			{"start": date(2026, 1, 5), "end": None, "mrr": 100},
			{"start": date(2026, 1, 20), "end": date(2026, 2, 10), "mrr": 300},
			{"start": date(2026, 2, 3), "end": None, "mrr": 50},
		]
		rows = calc.cohort_matrix(subs, date(2026, 3, 15))
		jan = rows[0]
		self.assertEqual((jan["cohort"], jan["size"]), (date(2026, 1, 1), 2))
		self.assertEqual((jan[0], jan[1], jan[2]), (100.0, 50.0, 50.0))
		self.assertNotIn(3, jan)
		by_revenue = calc.cohort_matrix(subs, date(2026, 3, 15), by_revenue=True)
		self.assertEqual(by_revenue[0][1], 25.0)


class TestDunning(UnitTestCase):
	STEPS = [
		{"day_offset": 7, "action": "Retry Payment"},
		{"day_offset": 0, "action": "Email Reminder"},
		{"day_offset": 3, "action": "Retry Payment"},
		{"day_offset": 14, "action": "Cancel Subscription"},
	]

	def test_plan_is_sorted_by_day(self):
		plan = calc.dunning_plan(date(2026, 5, 1), self.STEPS)
		self.assertEqual([p["action"] for p in plan][:2], ["Email Reminder", "Retry Payment"])
		self.assertEqual(plan[-1]["date"], date(2026, 5, 15))

	def test_due_steps_skip_done_ones(self):
		due = calc.due_dunning_steps(date(2026, 5, 1), self.STEPS, 1, date(2026, 5, 8))
		self.assertEqual([d["step"] for d in due], [2, 3])

	def test_card_expiry(self):
		self.assertTrue(calc.card_expires_within(12, 2026, date(2026, 12, 12)))
		self.assertFalse(calc.card_expires_within(3, 2027, date(2026, 12, 12)))
		self.assertFalse(calc.card_expires_within(0, 0, date(2026, 12, 12)))


class TestStripe(UnitTestCase):
	def test_minor_units(self):
		self.assertEqual(calc.to_minor_units(19.99, "usd"), 1999)
		self.assertEqual(calc.to_minor_units(1.005, "EUR"), 101)
		self.assertEqual(calc.to_minor_units(1500, "JPY"), 1500)
		self.assertEqual(calc.from_minor_units(1999, "USD"), 19.99)
		self.assertEqual(calc.from_minor_units(1500, "jpy"), 1500.0)

	def test_form_encoding(self):
		form = calc.stripe_form(
			{
				"amount": 100,
				"confirm": True,
				"metadata": {"invoice": "SINV-1"},
				"methods": ["card"],
				"x": None,
			}
		)
		self.assertEqual(
			form,
			[("amount", "100"), ("confirm", "true"), ("metadata[invoice]", "SINV-1"), ("methods[0]", "card")],
		)
		nested = calc.stripe_form({"line_items": [{"price_data": {"unit_amount": 5}, "quantity": 1}]})
		self.assertEqual(nested[0], ("line_items[0][price_data][unit_amount]", "5"))

	def test_signature(self):
		body, secret, now = b'{"id":"evt_1"}', "whsec_test", 1_800_000_000
		sig = calc.stripe_signature(body, secret, now)
		header = f"t={now},v1=deadbeef,v1={sig}"
		self.assertTrue(calc.verify_stripe_signature(body, header, secret, now + 10))
		self.assertFalse(calc.verify_stripe_signature(body, header, secret, now + 1000))
		self.assertFalse(calc.verify_stripe_signature(body + b" ", header, secret, now))
		self.assertFalse(calc.verify_stripe_signature(body, "t=abc,v1=x", secret, now))
		self.assertFalse(calc.verify_stripe_signature(body, header, "", now))

	def test_access_key_is_stable(self):
		self.assertEqual(calc.access_key("s", "SINV-1"), calc.access_key("s", "SINV-1"))
		self.assertNotEqual(calc.access_key("s", "SINV-1"), calc.access_key("s", "SINV-2"))
		self.assertEqual(len(calc.access_key("s", 1)), 32)


class TestLedger(UnitTestCase):
	MOVES = [
		{"posting_date": date(2026, 1, 10), "customer": "A", "amount": 100, "movement_type": "New"},
		{"posting_date": date(2026, 1, 20), "customer": "B", "amount": 50, "movement_type": "New"},
		{"posting_date": date(2026, 2, 5), "customer": "A", "amount": 40, "movement_type": "Expansion"},
		{"posting_date": date(2026, 2, 12), "customer": "B", "amount": -50, "movement_type": "Churn"},
		{"posting_date": date(2026, 2, 20), "customer": "C", "amount": 30, "movement_type": "New"},
	]

	def test_customer_mrr_as_of(self):
		self.assertEqual(calc.customer_mrr(self.MOVES, date(2026, 1, 31)), {"A": 100.0, "B": 50.0})
		self.assertEqual(calc.customer_mrr(self.MOVES, date(2026, 2, 28)), {"A": 140.0, "C": 30.0})

	def test_period_summary(self):
		feb = calc.period_summary(self.MOVES, date(2026, 2, 1), date(2026, 2, 28))
		self.assertEqual(feb["bridge"]["Start"], 150.0)
		self.assertEqual(feb["bridge"]["End"], 170.0)
		self.assertEqual((feb["start_customers"], feb["end_customers"]), (2, 2))
		self.assertEqual((feb["churned_customers"], feb["new_customers"]), (1, 1))
		self.assertEqual(feb["customer_churn_rate"], 50.0)
		self.assertEqual(feb["net_revenue_retention"], 93.33)
