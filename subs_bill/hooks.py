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
