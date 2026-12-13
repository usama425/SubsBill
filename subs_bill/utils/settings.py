"""SubsBill Settings, cached for the request, and a few site-wide helpers."""

from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, flt, get_url, getdate, nowdate

SETTINGS = "SubsBill Settings"

# Where the desk lives: /desk from Frappe v16, /app before
DESK = "/desk"


def today():
	"""Today, or the day a simulation (demo data, tests) has set in frappe.flags.subs_bill_today."""
	return getdate(frappe.flags.subs_bill_today or nowdate())


def get_settings():
	return frappe.get_cached_doc(SETTINGS)


def setting(fieldname: str, default=None):
	value = get_settings().get(fieldname)
	return default if value in (None, "") else value


def setting_int(fieldname: str, default: int = 0) -> int:
	value = get_settings().get(fieldname)
	return default if value in (None, "") else cint(value)


def setting_float(fieldname: str, default: float = 0.0) -> float:
	value = get_settings().get(fieldname)
	return default if value in (None, "") else flt(value)


def require_setting(fieldname: str, label: str):
	value = setting(fieldname)
	if not value:
		frappe.throw(_("Set {0} in {1} first.").format(_(label), settings_link()))
	return value


def password(fieldname: str) -> str | None:
	"""A Password field of the settings, decrypted (None when empty)."""
	if not get_settings().get(fieldname):
		return None
	return get_settings().get_password(fieldname, raise_exception=False)


def get_company() -> str:
	company = setting("company") or frappe.defaults.get_global_default("company")
	if not company:
		frappe.throw(_("Set the Company in {0}.").format(settings_link()))
	return company


def desk_url(path: str = "", full: bool = False) -> str:
	"""A link into the desk, e.g. desk_url("saas-subscription") → /desk/saas-subscription."""
	url = DESK + ("/" + path.lstrip("/") if path else "")
	return get_url(url) if full else url


def settings_link() -> str:
	url = desk_url("subsbill-settings")
	label = _("SubsBill Settings")
	return f'<a href="{url}">{label}</a>'


def brand_name() -> str:
	return setting("brand_name") or "SubsBill"


def site_secret() -> str:
	"""Secret for links sent by email: the site's encryption key, never shown anywhere."""
	from frappe.utils.password import get_encryption_key

	return get_encryption_key()


@contextmanager
def run_as(user: str = "Administrator"):
	"""Do ERPNext work (payment entries, invoices) that checks the session user's permissions, from a
	webhook or a guest page, then switch back."""
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		yield
	finally:
		frappe.set_user(previous)


def _cache() -> dict:
	if not hasattr(frappe.local, "subs_bill_cache"):
		frappe.local.subs_bill_cache = {}
	return frappe.local.subs_bill_cache


def request_cache(key: str) -> dict:
	"""A dict that lives for the current request (or test), for lookups done many times."""
	return _cache().setdefault(key, {})


def clear_cache():
	if hasattr(frappe.local, "subs_bill_cache"):
		del frappe.local.subs_bill_cache
