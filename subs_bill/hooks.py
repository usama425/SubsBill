app_name = "subs_bill"
app_title = "SubsBill"
app_publisher = "Usama Abdullah"
app_description = "Subscription billing and SaaS metrics on ERPNext: plans, trials, coupons, proration, metered usage, Stripe payments, dunning and MRR reports"
app_email = "uabdullah425@gmail.com"
app_license = "MIT"
required_apps = ["frappe", "erpnext"]

add_to_apps_screen = [
	{
		"name": "subs_bill",
		"logo": "/assets/subs_bill/images/subsbill-logo.svg",
		"title": "SubsBill",
		"route": "/desk/subsbill",
		"has_permission": "subs_bill.utils.roles.has_app_permission",
	}
]

# Assets
app_include_css = "/assets/subs_bill/css/subs_bill.css"
app_include_js = "/assets/subs_bill/js/subs_bill.js"
web_include_css = "/assets/subs_bill/css/subs_bill_web.css"

doctype_js = {"Sales Invoice": "public/js/sales_invoice.js"}

# Installation
after_install = "subs_bill.install.after_install"
after_migrate = "subs_bill.install.after_migrate"
before_uninstall = "subs_bill.install.before_uninstall"
before_tests = "subs_bill.install.before_tests"

doc_events = {
	"Sales Invoice": {
		"on_submit": "subs_bill.utils.erpnext.on_invoice_submit",
		"on_cancel": "subs_bill.utils.erpnext.on_invoice_cancel",
		"on_trash": "subs_bill.utils.erpnext.on_invoice_trash",
	},
	"Payment Entry": {"on_submit": "subs_bill.utils.erpnext.on_payment_submit"},
}

# The usage ledger and payment attempts point at invoices; they must not block deleting a cancelled one
ignore_links_on_delete = ["SaaS Usage Record", "SaaS Payment Attempt", "SaaS Credit Entry"]

scheduler_events = {
	"daily": ["subs_bill.tasks.daily"],
}

# The customer side
portal_menu_items = [
	{"title": "My Subscriptions", "route": "/my-subscriptions", "role": "Customer"},
]

jinja = {"methods": ["subs_bill.utils.emails.pay_url:subs_bill_pay_url"]}
