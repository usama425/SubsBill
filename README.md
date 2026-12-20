<div align="center">

<img src="subs_bill/public/images/subsbill-logo.svg" width="72" alt="SubsBill logo">

# SubsBill

**Subscription billing and SaaS metrics on ERPNext**

Plans & Tiered Prices · Trials · Coupons · Proration · Metered Usage API · Sales Invoices per Cycle · Stripe Cards & Webhooks · Dunning · MRR, ARR, Churn, NRR & Cohorts

![Frappe](https://img.shields.io/badge/Frappe-v14%20%7C%20v15%20%7C%20v16-0089FF?logo=frappe&logoColor=white)
![ERPNext](https://img.shields.io/badge/ERPNext-required-2F9E44)
![Stripe](https://img.shields.io/badge/Stripe-optional-635BFF?logo=stripe&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-yellow)

</div>

---

SubsBill runs recurring billing for a software or service business on top of ERPNext. You define products and plans, customers subscribe from the desk or from a public pricing page, and every billing period becomes a normal ERPNext **Sales Invoice**. Plan changes are prorated to the day, metered usage arrives through an API and is billed at the end of the period, and cards are charged off-session through Stripe. When a payment fails, a dunning policy retries the card, reminds the customer and finally cancels the subscription.

Every change in monthly recurring revenue is written to a ledger. MRR, ARR, churn, net revenue retention, quick ratio, LTV and cohort retention are rebuilt from that ledger, for any month in the past.

## Table of contents

- [Features](#features)
- [How a subscription flows](#how-a-subscription-flows)
- [Modules and DocTypes](#modules-and-doctypes)
- [Installation](#installation)
- [Getting started](#getting-started)
- [Pricing models](#pricing-models)
- [Proration](#proration)
- [Metered usage API](#metered-usage-api)
- [Stripe](#stripe)
- [Dunning](#dunning)
- [SaaS metrics](#saas-metrics)
- [Customer portal](#customer-portal)
- [Accounting](#accounting)
- [Roles and permissions](#roles-and-permissions)
- [Reports and pages](#reports-and-pages)
- [Running tests](#running-tests)
- [Project structure](#project-structure)
- [Technical highlights](#technical-highlights)
- [Roadmap](#roadmap)
- [License](#license)

## Features

### Catalog
- **Products and plans** billed every N days, weeks, months or years, in any currency.
- **Five pricing models**: flat, per unit (seats), graduated tiers, volume tiers and packages of units.
- **Licensed or metered**: licensed plans are billed in advance for a quantity; metered plans are billed in arrears for the usage of the period, above the included units.
- **Free trials, setup fees, minimum and maximum quantities.**
- **Coupons**: percent or fixed amount, once, for N invoices or forever, limited to some plans, with dates and a redemption limit.

### Subscriptions
- **Several plans on one subscription** (e.g. seats plus API usage), on one shared billing day.
- **Billing-day anchors** that survive short months: a subscription started on 31 January renews on 28 February and then on 31 March.
- **Plan and quantity changes** with day-level proration. Upgrades apply at once; downgrades wait for the period end (configurable).
- **Cancel** at the period end (undo any time before) or immediately with credit for the unused time. **Pause** and **resume**, by hand or on a date.
- **Customer credit**: unused time and goodwill credit come off the next invoices automatically.
- **One-off charges** that go on the next invoice.

### Billing and payments
- **A daily billing run** that renews everything due, catches up missed periods and rolls back one subscription at a time on errors, with a full log.
- **ERPNext Sales Invoices** with the period, plan and line type on every line, taxes from a template, and coupons plus credit as the additional discount.
- **Stripe**: card capture with Checkout, off-session charges with idempotency keys, signed webhooks stored once per event, Payment Entries into a clearing account.
- **Dunning** with configurable steps: email reminders, card retries, pause, cancel. Paying in any way recovers the case.
- **Emails**: invoices with a pay link, receipts, failed payments, trial ending, yearly renewal, expiring cards and cancellation.

### Insight
- **SaaS Metrics page** with MRR, ARR, net new MRR, churn, NRR, quick ratio, LTV, ARPU, dunning and failed payments, and a 12-month MRR bridge.
- **8 reports** and a daily metrics snapshot.

## How a subscription flows

```
                         ┌──────────────── Change (prorated) ───────────────┐
                         ▼                                                  │
Draft ──Activate──► Trialing ──trial ends──► Active ──renewal──► Active ────┘
  │                                            │  ▲
  │ (website signup)                 payment   │  │ invoice paid
  ▼                                  fails     ▼  │
Incomplete ──card saved──► Trialing / Active   Past Due ──dunning──► Paused / Cancelled
  │                                                                   
  └── no card in 2 days ──► Ended          Cancel at period end ──renewal date──► Cancelled
```

On each renewal date the billing run:
1. applies changes that were waiting for the period end,
2. ends the subscription if it was set to cancel,
3. otherwise moves to the next period and makes one invoice with
   - the licensed plans for the new period (in advance),
   - the metered usage of the period that just closed (in arrears),
   - setup fees after a trial and any pending one-off charges,
   - the coupon and the customer's credit as a discount.
4. The invoice is then charged to the saved card, or emailed with a pay link.

## Modules and DocTypes

| Module | DocTypes |
|---|---|
| **SaaS Catalog** | SubsBill Settings, SaaS Product, SaaS Plan (+ Price Tier), SaaS Meter, SaaS Coupon (+ Coupon Plan), SaaS Dunning Policy (+ Dunning Step), SaaS Cancellation Reason |
| **SaaS Subscriptions** | SaaS Subscription (+ Subscription Item), SaaS Subscription Change (submittable), SaaS Usage Record |
| **SaaS Billing** | SaaS Billing Run (+ Run Log), SaaS Credit Entry, SaaS Pending Charge |
| **SaaS Payments** | SaaS Payment Method, SaaS Payment Attempt, SaaS Webhook Event, SaaS Dunning Case (+ Case Log) |
| **SaaS Metrics** | SaaS MRR Movement, SaaS Metrics Snapshot |

25 DocTypes in all. Everything is prefixed with "SaaS" because ERPNext ships its own Subscription, Subscription Plan and Dunning DocTypes; SubsBill does not touch them.

ERPNext gets custom fields on **Sales Invoice** (subscription, period, billing reason), **Sales Invoice Item** (plan, line type) and **Customer** (Stripe customer ID).

## Installation

Use the branch that matches your bench:

| Branch | Frappe / ERPNext | Python |
|---|---|---|
| [`version-16`](https://github.com/usama425/SubsBill/tree/version-16) | v16 | 3.14 |
| [`version-15`](https://github.com/usama425/SubsBill/tree/version-15) | v15 | 3.10 or newer |
| [`version-14`](https://github.com/usama425/SubsBill/tree/version-14) | v14 | 3.10 or newer |

```bash
cd ~/frappe-bench
bench get-app erpnext --branch version-15      # if not installed yet
bench get-app https://github.com/usama425/SubsBill --branch version-15

bench --site your-site.local install-app erpnext subs_bill
bench --site your-site.local migrate
```

On install, SubsBill adds:
- **Roles**: SubsBill Manager and SubsBill User, with read access to the ERPNext documents they need.
- **A Standard dunning policy**: remind at once, retry the card on days 3, 7 and 14, cancel on day 21.
- **Six cancellation reasons**, one of them involuntary ("Payment failed").
- **Custom fields** on Sales Invoice, Sales Invoice Item and Customer.
- **SubsBill Settings** pointing at the default company.

## Getting started

1. Open **SubsBill Settings**: check the company, pick an item for one-off charges and, if you charge tax, a Sales Taxes Template.
2. Create a **SaaS Product** with its ERPNext item, then a few **SaaS Plans**. Tick *Show on Pricing Page* for the public ones.
3. Create a **SaaS Subscription** for a customer, add plans and press **Activate**. Without a trial the first invoice is made at once.
4. The scheduler bills renewals every night. Press **Run Billing Now** in the settings to bill straight away.
5. Open the **SaaS Metrics** page or the **SubsBill** workspace.

To look around first, press **Load Demo Data** in SubsBill Settings. It creates a CloudDesk product with six plans, two coupons and 16 customers, and plays the last months of the current fiscal year through the real billing code day by day: trials, upgrades, extra seats, API usage, payments, an unpaid customer who goes through dunning, and cancellations.

## Pricing models

| Model | Price for 1,500 units with tiers ≤100 @ 1.00, ≤1,000 @ 0.80, above @ 0.50 |
|---|---|
| **Flat** | the price, whatever the quantity |
| **Per Unit** | quantity × price |
| **Tiered** (graduated) | 100 × 1.00 + 900 × 0.80 + 500 × 0.50 = **1,070.00** |
| **Volume** | all 1,500 × 0.50 = **750.00** (the tier the total reaches) |
| **Package** | price × started packages, e.g. 1,001 calls in packs of 1,000 = 2 packs |

Tiers can also carry a flat fee that is added when the quantity enters the tier. A metered plan prices only the usage above its included units. Use **Try a Quantity** on a plan to see the price for any quantity.

## Proration

A **SaaS Subscription Change** changes a plan, a quantity, or adds or removes a plan. While it is a draft, the form shows its effect:

```
share left = days from the change to the period end (inclusive) ÷ days in the period
credit     = old line amount × share left        (unused time)
charge     = new line amount × share left        (rest of the period at the new price)
net        = charge − credit
```

- **Upgrade (net > 0)**: invoiced at once (default), added to the next invoice, or not charged, as the settings or the change say.
- **Downgrade (net < 0)**: by default it waits for the period end, so nothing is prorated. Made immediately, the difference becomes customer credit.
- **In a trial** a change applies at once and nothing is prorated, because nothing has been billed yet.
- **MRR** moves on the change date: an expansion or a contraction.

## Metered usage API

Report usage from your product with the **X-SubsBill-Key** header (set the key in the settings), or with the API key of a Frappe user that has the SubsBill User role.

```bash
curl -X POST https://your-site/api/method/subs_bill.api.record_usage \
  -H "X-SubsBill-Key: $KEY" \
  -d meter="API Calls" -d customer="Northwind Labs" -d quantity=250 \
  -d idempotency_key="evt-2026-12-12-0001"
```

- `subscription` or `customer` (the running subscription that meters this meter is found for you), `meter` and `quantity` are required. `timestamp` defaults to now.
- A second call with the same **idempotency key** returns the first record and adds nothing.
- `record_usage_batch` takes up to 500 records and reports a result for each.
- `usage_summary?subscription=SUB-00001` returns usage, included units and the cost so far, for showing in your own product.
- Meters combine a period's records by **Sum** (API calls), **Max** (peak seats), **Last** (storage at the period end) or **Count** (events).
- Usage that arrives after its period was billed goes on the next invoice. Usage during a trial is free.

## Stripe

SubsBill talks to the Stripe REST API directly, so there is no SDK to install.

1. Enter the publishable and secret keys and a **Stripe Clearing Account** (Bank or Cash) in the settings.
2. In the Stripe dashboard, add a webhook endpoint pointing at `https://your-site/api/method/subs_bill.api.stripe_webhook`. Subscribe it to `checkout.session.completed`, `payment_intent.succeeded`, `payment_intent.payment_failed`, `payment_method.detached` and `charge.refunded`.
3. Paste the endpoint's signing secret into the settings.

| Flow | How it works |
|---|---|
| Website signup | Checkout in **setup mode** saves the card. The webhook stores it as a SaaS Payment Method and activates the subscription. |
| Renewal | An off-session PaymentIntent, confirmed at once, with the payment attempt as the idempotency key. The result is applied straight away and again by the webhook, without double-counting. |
| Pay link | Checkout in **payment mode** for one invoice. The card is kept for the next invoices. |
| Card update | "Update card" on the portal, or **Card Link for the Customer** on the desk. Open invoices are retried with the new card. |
| Refund | Commented on the invoice and sent to the managers, to be recorded in ERPNext. |

Webhooks are checked against the `Stripe-Signature` header with a 5-minute tolerance and stored once per event ID. A failed event can be processed again from its form.

## Dunning

A **SaaS Dunning Case** opens when:
- a card payment fails, or
- a sent invoice passes its due date unpaid.

The subscription becomes **Past Due**. Every day the case runs the steps of its policy whose day has come:

| Day | Step (Standard policy) |
|---|---|
| 0 | Email the customer with a pay link |
| 3 | Retry the card (skipped for subscriptions paid by invoice) |
| 5 | Email again |
| 7, 14 | Retry the card |
| 21 | Cancel the subscription (involuntary churn), case **Lost** |

Paying the invoice in any way closes the case as **Recovered** and lifts Past Due. That includes a card retry, the pay link, or a Payment Entry made by hand in ERPNext. The **SaaS Failed Payments** report shows the recovery rate.

## SaaS metrics

Every time a subscription's MRR changes, SubsBill writes a **SaaS MRR Movement**. The amount is in the company currency, at that day's exchange rate.

| Movement | When |
|---|---|
| New | first time the subscription has MRR (the first paid period, after any trial) |
| Expansion / Contraction | plan or quantity change, a recurring coupon ending |
| Churn | cancellation takes effect, pause |
| Reactivation | MRR returns after churn (resume, reactivation) |

Because MRR on any day is the sum of the movements up to it, every report can rebuild the past:
- **Customer churn**: customers paying at the start of a period and not at its end.
- **Revenue churn**: (churn + contraction) ÷ starting MRR.
- **Net revenue retention**: (start + expansion − contraction − churn) ÷ start.
- **Quick ratio**: (new + expansion + reactivation) ÷ (churn + contraction).
- **LTV**: ARPU ÷ monthly customer churn.
- **Cohorts**: share of each month's new subscriptions (by count or by starting MRR) still paying N months later.

MRR counts licensed plans net of recurring coupons. One-time coupons and metered usage are left out, as is usual.

## Customer portal

| Page | What it does |
|---|---|
| `/pricing` | Plans marked for the pricing page, with a monthly / yearly toggle, trial badge and features |
| `/subscribe?plan=…` | Quantity, coupon check and live price, then Stripe Checkout (login needed) |
| `/my-subscriptions` | Status, usage meters, next invoice, credit and card. Change plan or seats with a proration preview, update the card, cancel with a reason or undo it, and see invoices with pay links |
| `/pay-invoice?invoice=…&key=…` | The pay link from emails: invoice summary and card payment, no login needed (HMAC key) |

Website signups get an ERPNext Customer and Contact, and the Customer role, so they can open their invoices.

## Accounting

- Invoices are ordinary ERPNext Sales Invoices, so receivables, taxes, GL entries, statements and aging all work as usual. Draft or submitted is set in the settings.
- Card payments become **Payment Entries** into the Stripe clearing account. Transfer the payouts to the bank as usual.
- Coupons and credit are the invoice's additional discount on the net total, so taxes are computed after them.
- Cancelling an invoice puts its usage and one-off charges back in line for the next one, and gives back the credit it used.

## Roles and permissions

| Role | Can |
|---|---|
| **SubsBill Manager** | everything, including settings, goodwill credit and webhook replays |
| **SubsBill User** | run subscriptions: create, activate, change, cancel, record usage and charges |
| **Accounts Manager** | read billing documents and payments, charge cards and copy pay links on invoices |
| **Accounts User** | read billing documents and payments |
| **Customer** (website) | their own subscriptions and invoices on the portal |

## Reports and pages

| Report | Shows |
|---|---|
| SaaS MRR Movements | monthly bridge: start, new, expansion, reactivation, contraction, churn, end (stacked chart) |
| SaaS Metrics Trend | MRR, ARR, customers, ARPU, churn rates, NRR, quick ratio, LTV per month |
| SaaS Cohort Retention | retention matrix by signup month, by customers or revenue |
| SaaS Revenue by Plan | live MRR and ARR per plan (pie chart) |
| SaaS Churn Analysis | cancellations by reason, voluntary or involuntary, lost MRR and average lifetime |
| SaaS Upcoming Renewals | renewals, trial ends and cancellations due, with the expected invoice |
| SaaS Usage by Customer | usage per customer and meter, billable units and amount |
| SaaS Failed Payments | failed charges, decline codes, dunning outcome and recovery rate |

Also included:
- **SaaS Metrics** desk page
- **SubsBill** workspace with 6 number cards and 4 charts
- **SaaS Subscription Invoice** print format
- in the subscription form, a panel with the next invoice, usage so far, invoices and card payments

## Running tests

```bash
# pure logic: no site needed
python -m unittest subs_bill.tests.test_calculations

# integration tests on an ERPNext test site
bench --site test_site set-config allow_tests true
bench --site test_site run-tests --app subs_bill
```

The 35 pure tests cover anchored billing periods, proration, all pricing models, usage aggregation, coupons and credit, MRR classification and bridges, SaaS metrics, cohorts, dunning plans, minor currency units, Stripe form encoding and webhook signatures.

The integration tests cover:
- activation and trials
- usage billed in arrears, with idempotency keys
- prorated upgrades and scheduled downgrades
- cancellation at the period end, and immediate cancellation with credit
- repeating coupons in MRR
- invoice cancellation releasing usage
- dunning and recovery by payment
- the billing run log and webhook signatures

The billing clock is driven with `frappe.flags.subs_bill_today`.

## Project structure

```
subs_bill/
├── saas_catalog/        settings, products, plans, meters, coupons, dunning policies
├── saas_subscriptions/  subscriptions, changes, usage, workspace, cards, charts
├── saas_billing/        billing runs, credit, pending charges, print format, reports
├── saas_payments/       cards, payment attempts, webhooks, dunning cases, report
├── saas_metrics/        MRR movements, snapshots, SaaS Metrics page, reports
├── utils/
│   ├── calculations.py  pure maths (periods, prices, proration, metrics, Stripe helpers)
│   ├── subscriptions.py lifecycle
│   ├── changes.py       proration
│   ├── billing.py       invoices and the billing run
│   ├── usage.py         metered usage
│   ├── payments.py      card charges and Payment Entries
│   ├── stripe.py        Stripe REST client
│   ├── webhooks.py      Stripe events
│   ├── dunning.py       failed payment handling
│   ├── metrics.py       MRR ledger and snapshots
│   ├── credits.py · catalog.py · emails.py · erpnext.py · reports.py · demo.py
├── api.py               desk, usage API, webhook and portal endpoints
├── portal.py            signup, quotes and self-service changes
├── www/                 pricing, subscribe, my-subscriptions, pay-invoice
└── tests/
```

## Technical highlights

- **Calendar-correct periods**: billing anchors keep the 31st through February, and proration is counted in days with the change day billed at the new price.
- **One source of truth for MRR**: an append-only movement ledger. MRR and every metric for any past date are sums over it, so reports never drift from what happened.
- **Exactly-once payments**: Stripe idempotency keys per attempt, webhook events stored by ID, and Payment Entries only made once per attempt. A charge whose transaction rolled back is still recorded by its webhook.
- **Failure isolation**: the billing run, dunning and webhooks work in savepoints, so one bad subscription or event never blocks the rest.
- **ERPNext-native accounting**: no shadow ledger for money. Invoices, taxes, discounts and payments are ERPNext documents, and cancelling one reverses SubsBill's side effects.
- **Version-aware**: one code base for Frappe/ERPNext v14, v15 and v16. Only the pins and desk links differ per branch, and v16 adds the Dock.

## Roadmap

- [ ] Stripe Customer Portal and Apple Pay / Google Pay through Payment Element
- [ ] Usage alerts and spending caps per meter
- [ ] Revenue recognition schedules (deferred revenue per period)
- [ ] Multi-entity billing and per-country tax rules
- [ ] Quotes that convert to subscriptions

## Contributing

Bug reports, ideas and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup, code style and how to run the tests, and use the [issue forms](https://github.com/usama425/SubsBill/issues/new/choose) to report a bug or request a feature.

Security problems should be reported privately as described in [SECURITY.md](SECURITY.md).

## License

MIT. See [license.txt](license.txt).
