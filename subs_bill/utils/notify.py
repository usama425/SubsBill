"""Desk notifications for SubsBill Managers."""

import frappe

from subs_bill.utils.roles import MANAGER


def managers() -> list[str]:
	return [
		u
		for u in frappe.get_all(
			"Has Role", {"role": MANAGER, "parenttype": "User"}, pluck="parent", distinct=True
		)
		if u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled")
	]


def notify_managers(subject: str, doctype: str | None = None, name: str | None = None):
	for user in managers():
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"for_user": user,
				"type": "Alert",
				"subject": subject[:140],
				"email_content": subject,
				"document_type": doctype,
				"document_name": name,
			}
		).insert(ignore_permissions=True)
