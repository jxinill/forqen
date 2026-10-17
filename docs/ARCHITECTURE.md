# Forqen architecture (Phase 0)

## Layers

```
frontend (Streamlit)  →  services  →  data (repositories)  →  Database (SQLite)
        │                   │
        │                   └──→  models (pure Python)
        └──→  modules/registry, ai/providers (optional)
```

| Layer | Package | May import | Must not import |
|---|---|---|---|
| Models | `forqen/models` | standard library, `forqen.errors` | data, services, ai, frontend |
| Data | `forqen/data` | models | services, frontend, Streamlit |
| Services | `forqen/services` | models, data | frontend, Streamlit |
| AI | `forqen/ai` | config, errors | frontend, Streamlit |
| Modules | `forqen/modules` | models | frontend, Streamlit |
| Frontend | `forqen/frontend` | services, models, modules, ai | **data** (always go through services) |

These rules are enforced by `tests/test_architecture.py`. Because only `forqen/frontend` knows about Streamlit, the UI could later be replaced (for example by FastAPI + React) without rewriting business logic.

## Shared code between modules

Modules never import each other (an architecture test enforces this). What they share lives in the core:

- `forqen/models/parties.py`, `forqen/data/parties.py`, `forqen/services/parties.py`: customers, products (with their stock settings) and suppliers, used by Finance invoices, Sales orders and Inventory purchases.
- `forqen/services/importing/`: reading uploaded files (CSV, Excel, PDF text), dates and amounts, used by the Finance transaction import, Finance document uploads, the Sales import and the Inventory imports.
- **Ports.** When a module needs another module's data, or needs something changed in it, the core defines the interface, the owning module implements it, and `forqen/app_factory.py` connects them:
  - `forqen/services/sold_quantities.py` (read only): Sales implements quantities sold per product per day; Inventory uses them. `tests/test_architecture.py` checks that Inventory never reaches Sales' tables or code any other way.
  - `forqen/services/order_links.py`: Finance implements clearing invoice links to sales orders; Sales calls it when a sales import is deleted.

## Table ownership

Each module writes only its own tables (`finance_*`, `sales_*`, `inventory_*`). Shared tables (customers, products, suppliers, businesses, users, memberships, the activity log, ...) are written only by the shared data layer (`forqen/data`). Nothing else writes a module's tables; the only exception is the migrations in `forqen/data/database.py`. Reading is not restricted. Another module's tables change only through a port; a reset across modules calls each module's own repository (see `forqen/demo_reset.py`). `table_ownership_violations` in `tests/test_architecture.py` enforces this from the SQL in the source, including `f"DELETE FROM {table}"` loops over table names.

Every architecture guard in `tests/test_architecture.py` has a companion test that plants a violation in a temporary package and confirms the guard reports it: a guard that cannot fail is a bug.

## Showing money

Amounts are integer paise everywhere. One display rule, implemented once in `forqen/models/money.py`, applies to every
module tool, page and assistant answer: **figures shown together in one view (a card group, a table, a chart, a tool
output, an assistant answer) use one precision**. If any figure in the view has paise, all are shown with paise
(₹3,64,445.50, ₹7,34,793.00); otherwise whole rupees. Figures are never rounded separately and then shown next to a
figure computed from their exact values, so totals add up exactly as displayed.

- `format_money(paise)` formats at the current view's precision (a figure on its own is a view of one).
- Pages: `with money_view(amounts):` around a view, passing every amount it shows.
- Tool outputs: the registry builds each one as a view (`one_view`); an answer is one view, so if one output in it has
  paise, the others are rebuilt with paise. Charts and insight lists use `@as_one_view`.
- Tests: `tests/assistant/test_figures_add_up.py` and the Finance Overview test in `tests/finance/test_finance_ui.py`.

## Multi-business data separation

1. Every table holding business data has a non-null `business_id` column.
2. That data is only accessed through a `TenantScopedRepository` subclass, which is bound to one `business_id` at construction. Every one of its queries filters on that id.
3. Tenant repositories are obtained from a `BusinessContext`, which only `AccessControl.open_business()` can issue, and only after it confirms the user's membership.
4. Services take a `BusinessContext` and call `ctx.require(Permission.X)` before acting.
5. "Business not found" and "no access" return the same error, so business ids cannot be probed.

Finance AI follows this pattern: every finance table has `business_id`, and `FinanceRepository` is a `TenantScopedRepository` obtained via `ctx.repository(FinanceRepository)`. New modules should do the same. `tests/test_access_control.py` and `tests/finance/test_service.py` show the isolation tests to copy.

## Adding or building a module

1. The module is already listed in `forqen/modules/registry.py`. Change its `status` when work starts.
2. Create `forqen/modules/<key>/` for its services and repositories (following the layer rules above).
3. Create its page in `forqen/frontend/pages/<key>.py` with `render(services, ctx)`.
4. Register its pages in `MODULE_PAGES` in `forqen/frontend/pages/__init__.py`. The module gets its own sidebar section (see `pages/finance/__init__.py`).
5. To make its data available to the Home assistant, write an assistant plugin (`forqen/modules/<key>/assistant_plugin.py`) that returns a `ModuleManifest` with read-only tools, and add it to `build_registry()` in `forqen/assistant/plugins.py`. The assistant core never changes for a new module. See [AI_ASSISTANT.md](AI_ASSISTANT.md#how-modules-plug-in).

Navigation, dashboard cards and status badges update automatically.

## Finance AI module (example of a built module)

```
forqen/modules/finance/          pure Python + pandas, no Streamlit
  money.py          integer paise, Indian formatting
  models.py         TransactionType -> ProfitEffect rules, invoices, payments
  calculations.py   totals, monthly trend, categories, invoice status, receivables (pure functions)
  insights.py       InsightEngine interface + RuleBasedInsightEngine
  importer.py       read CSV/XLSX, column mapping, validation, duplicate fingerprints, ImportPlan
  repository.py     FinanceRepository(TenantScopedRepository): all finance SQL
  service.py        FinanceService: permission checks, demo-data separation, audit log
forqen/frontend/pages/finance/   Streamlit pages: overview, import, transactions, invoices
```

Finance tables (migration 2) all carry `business_id`. `UNIQUE (business_id, fingerprint)` on transactions is the database-level guard against double-counting imports. See [FINANCE_AI.md](FINANCE_AI.md).

## Database migrations

Migrations live in `MIGRATIONS` in `forqen/data/database.py` as `(version, statements)`. They are applied in order at startup inside a transaction. Never edit an applied migration; append a new version.

**Tests never open a real database.** Under pytest, `guard_database_path` (called wherever a SQLite database is opened) refuses any path outside the system temporary directory, and `tests/conftest.py` points default settings at a throwaway database. Added on 17 Oct 2026, after a test that set no database path migrated `data/forqen.db`.

## AI providers

`forqen/ai/providers.py` defines one interface, `AIProvider.complete(messages) -> str`, with three implementations: `DisabledProvider` (default), `OllamaProvider` (free, local) and `OpenAICompatibleProvider`. Modules depend only on the interface. Provider errors never include response bodies or headers, so keys cannot leak into the UI or logs.

## Error handling

- Expected errors subclass `ForqenError` and carry a `user_message` that is safe to display.
- Invalid configuration fails at startup with a message naming the variable.
- Every page renders inside `guarded()`, which shows friendly messages for expected errors. It logs unexpected ones and shows details only outside production.
