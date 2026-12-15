# Contributing to SubsBill

Thanks for helping improve SubsBill. Bug reports, ideas and pull requests are all welcome.

## Branches

| Branch | Frappe / ERPNext |
|---|---|
| `version-16` (default) | v16 |
| `version-15` | v15 |
| `version-14` | v14 |

Open pull requests against `version-16`. Fixes that also apply to older releases are cherry-picked to `version-15` and `version-14`.

## Development setup

```bash
bench init --frappe-branch version-16 frappe-bench && cd frappe-bench
bench get-app erpnext --branch version-16
bench get-app https://github.com/usama425/SubsBill --branch version-16
bench new-site dev.localhost
bench --site dev.localhost install-app erpnext
bench --site dev.localhost install-app subs_bill
bench --site dev.localhost set-config developer_mode 1
bench start
```

## Code style

The project uses [ruff](https://docs.astral.sh/ruff/) with the settings in `pyproject.toml` (tabs, line length 110):

```bash
ruff check .
ruff format .
```

## Tests

```bash
bench --site dev.localhost set-config allow_tests true
bench --site dev.localhost run-tests --app subs_bill
```

Test modules:

- `subs_bill.tests.test_calculations`
- `subs_bill.tests.test_subsbill`

Add or update tests for any behaviour you change.

## Reporting issues

Use the [issue forms](https://github.com/usama425/SubsBill/issues/new/choose) and include your branch, Frappe version and the full traceback from the Error Log.
