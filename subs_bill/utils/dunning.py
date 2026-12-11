"""Dunning: what happens after a payment fails or a sent invoice goes overdue.

A case follows its policy's steps (reminders, card retries, pause, cancel). Paying the invoice in any
way, by card or by a Payment Entry entered in ERPNext, recovers the case and lifts Past Due.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from subs_bill.utils import calculations as calc
from subs_bill.utils.settings import setting
from subs_bill.utils.settings import today as get_today


def policy_for(subscription: str) -> str | None:
	return (
		frappe.db.get_value("SaaS Subscription", subscription, "dunning_policy")
		or setting("default_dunning_policy")
		or frappe.db.get_value("SaaS Dunning Policy", {"is_default": 1, "is_active": 1})
	)


def open_case(subscription: str, sales_invoice: str, note: str | None = None, day=None):
	"""The open case of an invoice, opened now if there is none. Marks the subscription Past Due."""
	from subs_bill.utils.payments import amount_due
	from subs_bill.utils.subscriptions import set_past_due

	day = getdate(day or get_today())
	name = frappe.db.get_value("SaaS Dunning Case", {"sales_invoice": sales_invoice, "status": "Open"})
	if name:
		case = frappe.get_doc("SaaS Dunning Case", name)
		if note:
			_log(case, day, _("Payment failed"), "Failed", note)
			case.save(ignore_permissions=True)
		return case
	policy = policy_for(subscription)
	sub = frappe.get_doc("SaaS Subscription", subscription)
	set_past_due(sub, day)
	if not policy:
		return None
	si = frappe.get_doc("Sales Invoice", sales_invoice)
	case = frappe.get_doc(
		{
			"doctype": "SaaS Dunning Case",
			"subscription": subscription,
			"sales_invoice": sales_invoice,
			"policy": policy,
			"status": "Open",
			"amount_due": amount_due(si),
			"currency": si.currency,
			"started_on": day,
			"steps_done": 0,
		}
	)
	_log(case, day, _("Case opened"), "Done", note)
	case.insert(ignore_permissions=True)
	_plan_next(case)
	return case


def _log(case, day, action, result, note=None):
	case.append("log", {"date": getdate(day), "action": action, "result": result, "note": (note or "")[:500]})


def _steps(case) -> list[dict]:
	return [s.as_dict() for s in frappe.get_cached_doc("SaaS Dunning Policy", case.policy).steps]


def _plan_next(case):
	plan = calc.dunning_plan(getdate(case.started_on), _steps(case))
	upcoming = plan[case.steps_done] if case.steps_done < len(plan) else None
	case.db_set("next_action_on", upcoming["date"] if upcoming else None)


def payment_failed(attempt):
	"""A card charge failed: open (or add to) the case and run the steps already due."""
	if attempt.dunning_case:
		return  # the case that retried the card logs the result itself
	case = open_case(attempt.subscription, attempt.sales_invoice, attempt.failure_message)
	if case:
		run_case(case.name)
	if setting("notify_managers"):
		from subs_bill.utils.notify import notify_managers

		notify_managers(
			_("Payment failed for {0}: {1}").format(attempt.sales_invoice, attempt.failure_message or ""),
			"Sales Invoice",
			attempt.sales_invoice,
		)


def run_case(name: str, day=None):
	"""Carry out the steps of a case whose date has come."""
	from subs_bill.utils.payments import amount_due

	day = getdate(day or get_today())
	case = frappe.get_doc("SaaS Dunning Case", name)
	if case.status != "Open":
		return
	si = frappe.get_doc("Sales Invoice", case.sales_invoice)
	if si.docstatus != 1 or amount_due(si) <= 0:
		invoice_settled(case.sales_invoice, day)
		return
	for step in calc.due_dunning_steps(getdate(case.started_on), _steps(case), case.steps_done, day):
		result, note = _do(case, step["action"], day)
		case.reload()
		_log(case, day, _(step["action"]), result, note)
		case.steps_done = step["step"]
		case.save(ignore_permissions=True)
		if case.status != "Open":
			break
	_plan_next(case)


def _do(case, action: str, day) -> tuple[str, str | None]:
	from subs_bill.utils import stripe
	from subs_bill.utils.emails import send_payment_failed
	from subs_bill.utils.payments import charge_invoice
	from subs_bill.utils.subscriptions import cancel, pause

	sub = frappe.get_doc("SaaS Subscription", case.subscription)
	if action == "Email Reminder":
		send_payment_failed(case.sales_invoice)
		return "Done", sub.billing_email
	if action == "Retry Payment":
		if sub.collection_method != "Charge Card" or not sub.payment_method or not stripe.enabled():
			return "Skipped", _("No card to charge")
		attempt = charge_invoice(case.sales_invoice, dunning_case=case.name)
		status, message = frappe.db.get_value("SaaS Payment Attempt", attempt, ["status", "failure_message"])
		if status == "Succeeded":
			return "Done", _("Paid by {0}").format(attempt)
		return "Failed", message
	if action == "Pause Subscription":
		if sub.status in ("Active", "Past Due"):
			sub.flags.no_credit = True
			pause(sub, today=day)
			return "Done", None
		return "Skipped", _("Subscription is {0}").format(_(sub.status))
	if action == "Cancel Subscription":
		if sub.status not in ("Cancelled", "Ended"):
			sub.flags.no_credit = True
			reason = frappe.db.get_value("SaaS Cancellation Reason", {"is_voluntary": 0})
			cancel(
				sub,
				immediately=True,
				reason=reason,
				note=_("Unpaid invoice {0}").format(case.sales_invoice),
				today=day,
			)
		frappe.db.set_value("SaaS Dunning Case", case.name, {"status": "Lost", "closed_on": day})
		return "Done", None
	return "Skipped", None


def invoice_settled(sales_invoice: str, day=None):
	"""The invoice is paid: recover its cases and lift Past Due when nothing else is owed."""
	from subs_bill.utils.subscriptions import set_recovered

	day = getdate(day or get_today())
	subscription = frappe.db.get_value("Sales Invoice", sales_invoice, "saas_subscription")
	for name in frappe.get_all(
		"SaaS Dunning Case", {"sales_invoice": sales_invoice, "status": "Open"}, pluck="name"
	):
		case = frappe.get_doc("SaaS Dunning Case", name)
		case.status = "Recovered"
		case.closed_on = day
		case.next_action_on = None
		_log(case, day, _("Invoice paid"), "Done")
		case.save(ignore_permissions=True)
	if not subscription:
		return
	still_open = frappe.db.exists("SaaS Dunning Case", {"subscription": subscription, "status": "Open"})
	if not still_open:
		set_recovered(frappe.get_doc("SaaS Subscription", subscription), day)


def overdue_without_case(day) -> list[dict]:
	"""Submitted subscription invoices past their due date with no case yet (sent invoices nobody paid)."""
	return frappe.db.sql(
		"""select si.name, si.saas_subscription from `tabSales Invoice` si
		where si.docstatus = 1 and si.saas_subscription is not null and si.outstanding_amount > 0
			and si.due_date < %s
			and not exists (select 1 from `tabSaaS Dunning Case` c where c.sales_invoice = si.name)""",
		getdate(day),
		as_dict=True,
	)


def run_dunning(day=None):
	day = getdate(day or get_today())
	for row in overdue_without_case(day):
		frappe.db.savepoint("subs_bill_dunning")
		try:
			open_case(row.saas_subscription, row.name, _("Invoice overdue"), day)
		except Exception:
			frappe.db.rollback(save_point="subs_bill_dunning")
			frappe.log_error(title=_("SubsBill: dunning {0} failed").format(row.name))
	for name in frappe.get_all(
		"SaaS Dunning Case", {"status": "Open", "next_action_on": ("<=", day)}, pluck="name"
	):
		frappe.db.savepoint("subs_bill_dunning")
		try:
			run_case(name, day)
			if not frappe.flags.in_test:
				frappe.db.commit()
		except Exception:
			frappe.db.rollback(save_point="subs_bill_dunning")
			frappe.log_error(title=_("SubsBill: dunning {0} failed").format(name))
