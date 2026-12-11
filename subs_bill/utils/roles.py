"""SubsBill roles and the checks every endpoint makes."""

import frappe
from frappe import _

MANAGER = "SubsBill Manager"
USER = "SubsBill User"
STAFF = (MANAGER, USER)

# (role, desk access)
ROLES = [(MANAGER, 1), (USER, 1)]


def roles(user: str | None = None) -> set[str]:
	return set(frappe.get_roles(user or frappe.session.user))


def has_any(*wanted, user: str | None = None) -> bool:
	mine = roles(user)
	return "System Manager" in mine or bool(mine & set(wanted))


def is_manager(user: str | None = None) -> bool:
	return has_any(MANAGER, "Accounts Manager", user=user)


def is_staff(user: str | None = None) -> bool:
	return has_any(*STAFF, "Accounts Manager", user=user)


def require(*wanted) -> None:
	if not has_any(*wanted):
		frappe.throw(
			_("You need one of these roles: {0}.").format(", ".join(_(r) for r in wanted)),
			frappe.PermissionError,
		)


def require_staff() -> None:
	require(*STAFF, "Accounts Manager")


def require_manager() -> None:
	require(MANAGER, "Accounts Manager")


def has_app_permission() -> bool:
	return is_staff()
