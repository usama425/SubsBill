"""Scheduled jobs: the daily billing run, dunning, reminders and the metrics snapshot."""

import frappe

from subs_bill.utils.settings import setting


def daily():
	"""Bill first, then chase failed payments, remind customers and take the snapshot of the day."""
	if not setting("company"):
		return
	from subs_bill.utils.billing import run_billing

	run_billing(triggered_by="Scheduler")
	for path in (
		"subs_bill.utils.dunning.run_dunning",
		"subs_bill.utils.emails.send_reminders",
		"subs_bill.utils.metrics.take_snapshot",
	):
		try:
			frappe.get_attr(path)()
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"SubsBill: {path} failed")
