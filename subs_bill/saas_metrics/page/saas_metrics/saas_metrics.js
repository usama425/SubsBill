frappe.pages["saas-metrics"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("SaaS Metrics"), single_column: true });
	wrapper.board = new subs_bill.MetricsBoard(page);
	page.set_primary_action(__("Refresh"), () => wrapper.board.load(), "refresh");
	page.add_inner_button(__("MRR Movements"), () => frappe.set_route("query-report", "SaaS MRR Movements"));
	page.add_inner_button(__("Cohorts"), () => frappe.set_route("query-report", "SaaS Cohort Retention"));
	page.add_inner_button(__("Subscriptions"), () => frappe.set_route("List", "SaaS Subscription"));
};

frappe.pages["saas-metrics"].on_page_show = (wrapper) => wrapper.board && wrapper.board.load();

subs_bill.MetricsBoard = class MetricsBoard {
	constructor(page) {
		this.page = page;
		this.$root = $("<div></div>").appendTo(page.main);
	}

	load() {
		subs_bill.call("dashboard").then((d) => this.render(d));
	}

	render(d) {
		const k = d.kpis;
		const money = (v) => subs_bill.money(v, d.currency);
		const kpi = subs_bill.kpi;
		const list = (q) => `${subs_bill.url("SaaS Subscription")}?${q}`;
		const sign = (v) => (v > 0 ? "green" : v < 0 ? "red" : "");
		this.$root.html(`
			<div class="sb-kpis">
				${kpi(__("MRR"), money(k.mrr), "blue", `${subs_bill.desk}/query-report/SaaS%20Metrics%20Trend`)}
				${kpi(__("ARR"), money(k.arr), "")}
				${kpi(__("Net new MRR, 30 days"), money(k.net_new), sign(k.net_new), `${subs_bill.desk}/query-report/SaaS%20MRR%20Movements`)}
				${kpi(__("Paying customers"), k.customers, "")}
				${kpi(__("ARPU"), money(k.arpu), "")}
				${kpi(__("Customer churn, 30 days"), subs_bill.pct(k.customer_churn), k.customer_churn > 5 ? "red" : "green")}
				${kpi(__("Revenue churn, 30 days"), subs_bill.pct(k.revenue_churn), k.revenue_churn > 5 ? "red" : "green")}
				${kpi(__("Net revenue retention"), subs_bill.pct(k.nrr), k.nrr >= 100 ? "green" : "orange")}
				${kpi(__("Quick ratio"), flt(k.quick_ratio, 2), k.quick_ratio >= 4 ? "green" : k.quick_ratio >= 1 ? "orange" : "red")}
				${kpi(__("LTV"), money(k.ltv), "")}
				${kpi(__("Active"), k.active, "green", list("status=Active"))}
				${kpi(__("Trialing"), k.trialing, "blue", list("status=Trialing"))}
				${kpi(__("Past due"), k.past_due, k.past_due ? "orange" : "green", list("status=Past%20Due"))}
				${kpi(__("Open dunning"), `${k.dunning_cases} · ${money(k.dunning_amount)}`, k.dunning_cases ? "orange" : "green", `${subs_bill.url("SaaS Dunning Case")}?status=Open`)}
				${kpi(__("Failed payments, 30 days"), k.failed_30d, k.failed_30d ? "red" : "green", `${subs_bill.desk}/query-report/SaaS%20Failed%20Payments`)}
			</div>
			<div class="sb-panel"><h5>${__("MRR movements, last 12 months")}</h5><div class="sb-chart"></div></div>
			<div class="sb-grid-2">
				<div class="sb-panel"><h5>${__("Last 30 days")}</h5>${this.bridge(d.bridge_30, money, d.labels)}</div>
				<div class="sb-panel"><h5>${__("MRR by plan")}</h5>${this.plans(d.plans, money)}</div>
			</div>
			<div class="sb-grid-2">
				<div class="sb-panel"><h5>${__("Next 7 days")}</h5>${this.renewals(d.renewals)}</div>
				<div class="sb-panel"><h5>${__("Latest MRR changes")}</h5>${this.recent(d.recent, money)}</div>
			</div>
		`);
		this.chart(d);
	}

	chart(d) {
		if (!d.months.length) return;
		const parts = ["New", "Expansion", "Reactivation", "Contraction", "Churn"];
		new frappe.Chart(this.$root.find(".sb-chart")[0], {
			type: "axis-mixed",
			height: 280,
			data: {
				labels: d.months.map((m) => m.label),
				datasets: parts
					.map((p) => ({ name: d.labels[p], chartType: "bar", values: d.months.map((m) => m[p]) }))
					.concat([{ name: __("End MRR"), chartType: "line", values: d.months.map((m) => m.end) }]),
			},
			barOptions: { stacked: 1 },
			colors: ["#16a34a", "#2563eb", "#0891b2", "#f97316", "#dc2626", "#0f766e"],
			tooltipOptions: { formatTooltipY: (v) => subs_bill.money(v, d.currency) },
		});
	}

	bridge(b, money, labels) {
		const row = (label, v, cls) => `<tr class="${cls || ""}"><td>${label}</td><td class="num">${money(v)}</td></tr>`;
		return `<table class="sb-table">
			${row(__("Start MRR"), b.Start)}
			${["New", "Expansion", "Reactivation", "Contraction", "Churn"].map((p) => row(labels[p], b[p], b[p] > 0 ? "sb-up" : b[p] < 0 ? "sb-down" : "")).join("")}
			${row(__("End MRR"), b.End, "total")}
		</table>`;
	}

	plans(rows, money) {
		if (!rows.length) return `<div class="sb-empty">${__("No paying subscriptions yet.")}</div>`;
		return `<table class="sb-table"><tr><th>${__("Plan")}</th><th class="num">${__("Subscriptions")}</th><th class="num">${__("MRR")}</th></tr>
			${rows.map((r) => `<tr><td>${subs_bill.link("SaaS Plan", r.plan)}</td><td class="num">${r.subscriptions}</td><td class="num">${money(r.mrr)}</td></tr>`).join("")}
		</table>`;
	}

	renewals(rows) {
		if (!rows.length) return `<div class="sb-empty">${__("Nothing renews in the next 7 days.")}</div>`;
		return `<table class="sb-table">${rows
			.map(
				(r) => `<tr><td>${frappe.datetime.str_to_user(r.next_invoice_date)}</td><td>${subs_bill.link("SaaS Subscription", r.name, r.customer_name)}</td>
				<td>${subs_bill.e(r.plan_summary)}</td><td>${r.cancel_at_period_end ? subs_bill.pill(__("Ends"), "red") : subs_bill.pill(r.status)}</td></tr>`
			)
			.join("")}</table>`;
	}

	recent(rows, money) {
		if (!rows.length) return `<div class="sb-empty">${__("No MRR changes yet.")}</div>`;
		return `<table class="sb-table">${rows
			.map(
				(r) => `<tr><td>${frappe.datetime.str_to_user(r.posting_date)}</td><td>${subs_bill.link("SaaS Subscription", r.subscription)}</td>
				<td>${subs_bill.pill(r.movement_type)}</td><td class="num ${r.amount > 0 ? "sb-up" : "sb-down"}">${money(r.amount)}</td></tr>`
			)
			.join("")}</table>`;
	}
};
