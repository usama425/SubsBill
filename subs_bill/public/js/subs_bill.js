frappe.provide("subs_bill");

// where the desk lives: /desk from Frappe v16, /app before
subs_bill.desk = "/desk";

subs_bill.COLORS = {
	Draft: "gray",
	Trialing: "blue",
	Active: "green",
	"Past Due": "orange",
	Paused: "gray",
	Cancelled: "red",
	Ended: "gray",
	Incomplete: "yellow",
	Scheduled: "blue",
	Applied: "green",
	Succeeded: "green",
	Failed: "red",
	Pending: "orange",
	"Requires Action": "orange",
	Open: "orange",
	Recovered: "green",
	Lost: "red",
	Processed: "green",
	Ignored: "gray",
	Received: "blue",
	New: "green",
	Expansion: "blue",
	Reactivation: "cyan",
	Contraction: "orange",
	Churn: "red",
};

subs_bill.e = (value) => frappe.utils.escape_html(value == null ? "" : String(value));

subs_bill.call = (method, args) => frappe.xcall(`subs_bill.api.${method}`, args || {});

subs_bill.money = (value, currency) => format_currency(value || 0, currency || frappe.defaults.get_default("currency"));

subs_bill.pct = (value) => (value == null ? "—" : `${flt(value, 1)}%`);

subs_bill.pill = (text, color) =>
	`<span class="indicator-pill ${color || subs_bill.COLORS[text] || "gray"}">${subs_bill.e(__(text))}</span>`;

subs_bill.indicator = (status, field = "status") => [__(status), subs_bill.COLORS[status] || "gray", `${field},=,${status}`];

subs_bill.url = (doctype, name) => `${subs_bill.desk}/${frappe.router.slug(doctype)}${name ? "/" + encodeURIComponent(name) : ""}`;

subs_bill.link = (doctype, name, label) => `<a href="${subs_bill.url(doctype, name)}">${subs_bill.e(label || name)}</a>`;

subs_bill.kpi = (label, value, color, href) => `
	<a class="sb-kpi ${color || ""}" ${href ? `href="${href}"` : ""}>
		<div class="sb-kpi-value">${value}</div>
		<div class="sb-kpi-label">${subs_bill.e(label)}</div>
	</a>`;
