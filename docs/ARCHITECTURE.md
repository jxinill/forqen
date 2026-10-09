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

## Multi-business data separation

1. Every table holding business data has a non-null `business_id` column.
2. That data is only accessed through a `TenantScopedRepository` subclass, which is bound to one `business_id` at construction. Every one of its queries filters on that id.
3. Tenant repositories are obtained from a `BusinessContext`, which only `AccessControl.open_business()` can issue, and only after it confirms the user's membership.
4. Services take a `BusinessContext` and call `ctx.require(Permission.X)` before acting.
5. "Business not found" and "no access" return the same error, so business ids cannot be probed.

When Finance AI adds tables (accounts, invoices, ...), each gets a `business_id` column and a `TenantScopedRepository` subclass. Tests in `tests/test_access_control.py` show the pattern to copy.

## Adding or building a module

1. The module is already listed in `forqen/modules/registry.py`. Change its `status` when work starts.
2. Create `forqen/modules/<key>/` for its services and repositories (following the layer rules above).
3. Create its page in `forqen/frontend/pages/<key>.py` with `render(services, ctx)`.
4. Register the page in `MODULE_PAGES` in `forqen/frontend/pages/__init__.py`.

Navigation, dashboard cards and status badges update automatically.

## Database migrations

Migrations live in `MIGRATIONS` in `forqen/data/database.py` as `(version, statements)`. They are applied in order at startup inside a transaction. Never edit an applied migration; append a new version.

## AI providers

`forqen/ai/providers.py` defines one interface, `AIProvider.complete(messages) -> str`, with three implementations: `DisabledProvider` (default), `OllamaProvider` (free, local) and `OpenAICompatibleProvider`. Modules depend only on the interface. Provider errors never include response bodies or headers, so keys cannot leak into the UI or logs.

## Error handling

- Expected errors subclass `ForqenError` and carry a `user_message` that is safe to display.
- Invalid configuration fails at startup with a message naming the variable.
- Every page renders inside `guarded()`, which shows friendly messages for expected errors. It logs unexpected ones and shows details only outside production.
