"""Install SubsBill: roles, ERPNext custom fields, default dunning policy, cancellation reasons and settings."""

import frappe
from frappe import _

from subs_bill.utils.roles import MANAGER, ROLES, USER
from subs_bill.utils.settings import SETTINGS, clear_cache

REASONS = [
	("Too expensive", 1),
	("Missing features", 1),
	("Switched to a competitor", 1),
	("No longer needed", 1),
	("Poor support or quality", 1),
	("Payment failed", 0),
]
DUNNING_STEPS = [
	(0, "Email Reminder", "Tell the customer the payment failed"),
	(3, "Retry Payment", ""),
	(5, "Email Reminder", ""),
	(7, "Retry Payment", ""),
	(14, "Retry Payment", "Last try"),
	(21, "Cancel Subscription", "Involuntary churn"),
]
# ERPNext documents our roles must read for desk links and invoices made in their name
READ_ACCESS = ["Customer", "Item", "Company", "Currency", "Account", "Sales Invoice", "Payment Entry"]


def after_install():
	create_roles()
	sync_custom_fields()
	create_masters()
	setup_settings()
	frappe.db.commit()
	print(_("SubsBill installed. Open SubsBill Settings to pick the company, then add products and plans."))


def after_migrate():
	sync_custom_fields()


def sync_custom_fields():
	from subs_bill.utils.erpnext import sync_custom_fields as sync

	sync()


def before_uninstall():
	from subs_bill.utils.erpnext import get_custom_fields

	for doctype, fields in get_custom_fields().items():
		for field in fields:
			frappe.db.delete("Custom Field", {"dt": doctype, "fieldname": field["fieldname"]})


def before_tests():
	frappe.clear_cache()
	after_install()


def create_roles():
	from frappe.permissions import add_permission

	for role, desk_access in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": desk_access}).insert(
				ignore_permissions=True
			)
	for doctype in READ_ACCESS:
		for role in (MANAGER, USER):
			if not frappe.db.exists(
				"Custom DocPerm", {"parent": doctype, "role": role}
			) and not frappe.db.exists("DocPerm", {"parent": doctype, "role": role}):
				add_permission(doctype, role, 0)


def create_masters():
	for reason, voluntary in REASONS:
		if not frappe.db.exists("SaaS Cancellation Reason", reason):
			frappe.get_doc(
				{"doctype": "SaaS Cancellation Reason", "reason": reason, "is_voluntary": voluntary}
			).insert(ignore_permissions=True)
	if not frappe.db.exists("SaaS Dunning Policy", "Standard"):
		frappe.get_doc(
			{
				"doctype": "SaaS Dunning Policy",
				"policy_name": "Standard",
				"is_default": 1,
				"description": _(
					"Remind at once, retry the card three times over two weeks, cancel after three."
				),
				"steps": [{"day_offset": d, "action": a, "note": n} for d, a, n in DUNNING_STEPS],
			}
		).insert(ignore_permissions=True)


def setup_settings():
	settings = frappe.get_single(SETTINGS)
	if not settings.company:
		settings.company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {})
	if settings.company and not settings.default_currency:
		settings.default_currency = frappe.get_cached_value("Company", settings.company, "default_currency")
	if not settings.default_dunning_policy and frappe.db.exists("SaaS Dunning Policy", "Standard"):
		settings.default_dunning_policy = "Standard"
	settings.flags.ignore_mandatory = True
	settings.flags.ignore_permissions = True
	settings.save()
	clear_cache()
