# How to continue

Short recipes for the common changes. Read [ARCHITECTURE.md](ARCHITECTURE.md) first. Run the quick tests often and the
full suite before every merge.

## Add a module

1. Create `forqen/modules/<name>/` with `models.py`, `repository.py` (subclass `TenantScopedRepository`; every query
   filters by `business_id`), `service.py` (each method calls `ctx.require(Permission...)`; writes record an audit entry),
   and `calculations.py`.
2. Add its tables in a new migration (below) and add the table names to its repository's delete method, so deleting a
   business removes them. Add each new table of business records to the `data_revision` triggers (a test checks this).
3. Add permissions in `forqen/models/identity.py` and give them to roles.
4. Register the module in `forqen/modules/registry.py`, build its pages under `forqen/frontend/pages/<name>/` and list
   them in `MODULE_PAGES` (`forqen/frontend/pages/__init__.py`).
5. Wire the service in `forqen/app_factory.py`. If it needs another module's data, define a port in `forqen/services`.
6. Tests: service, permissions, tenant isolation, a normal-mode page test. `tests/test_architecture.py` must stay green.

## Add an assistant tool

In the module's `assistant_plugin.py`, add a handler `(ctx, args, names) -> ToolResult` and a `ToolSpec` in the manifest.
Tools only read. Every money value is a `Fact` with `amount` in paise; names go through `names(name, "Customer")` so
they can be hidden. Then:

- add the tool's name to `NEW_FINANCE_TOOLS` (or the module's equivalent) if Finance-only baselines must not change;
- re-record baselines with `FORQEN_UPDATE_BASELINE=1` and check that the diff adds only the new tool definition;
- add tests: an empty business returns no figures, results stay inside the business.

## Add a template intent

In `assistant_templates.py`, add an `Intent(id, phrasings, tools, render, period=...)`. Phrasings must match the **whole**
question (lower-cased, period phrase removed). `render` writes plain sentences that insert figures exactly as the tools
display them, opening with the period (`inp.when`). Add the question to `MATCHES` and a near miss to `NEAR_MISSES` in
`tests/assistant/test_templates.py`.

## Add a migration

Append `(N, (statements...))` to `MIGRATIONS` in `forqen/data/database.py`. Never edit a migration that has shipped (a
real database may already have run it); add a new one instead. Existing databases are backed up automatically before
the update. Add a test that upgrades an older schema if data is transformed.

## Change the AI model

Set `FORQEN_AI_MODEL` (and optionally `FORQEN_AI_FALLBACK_MODEL`) in `.env` and restart. Run the evaluation
(`tools\eval_assistant.py`) before relying on it: tool choice and grounding should stay at the previous level. The
interface never names the provider or a model; only the Privacy page's single provider sentence does
(`forqen/frontend/pages/privacy.py: provider_sentence`). If the provider changes, update that sentence.

## Change a colour, or the look of dark mode
Colours live only in `forqen/frontend/design/tokens.py`: the sixteen named tokens in `THEME` (light and dark), which the
page receives as `--bg`, `--surface`, `--text` and so on. Older `--fq-<name>` variables point at them through `ALIASES`.
Change a value there, run `python tools/build_theme.py` (Streamlit's own widgets), and `tests/test_design_tokens.py`
checks contrast in both modes. Never write a colour in a page or in theme.py.

## Interface language
The interface is English only (Phase 8.4): `main.py` sets English for every page whatever a person saved earlier. Add
new interface text to `en.json` only. Hindi and Gujarati hold just the words the Assistant and documents use: anything
named by code outside `forqen/frontend`, plus the prefixes in `review.ANSWER_PREFIXES` (words the Assistant finds by their
English text). `review.translated_keys()` is the rule; `tests/test_i18n_pages.py` checks the catalogs match it. When
backend code gets a new key, add its Hindi and Gujarati too (`tests/test_i18n.py::test_no_key_is_missing`).

## Add a setting
Settings pages are in `forqen/frontend/pages/settings_screen.py`, listed in `SETTINGS` and `SETTINGS_GROUPS`
(`forqen/frontend/pages/sections.py`). A setting is one `row(key, title, description)` inside a `card(title, key)`;
put its control in the returned container. Only add a row when a real setting stands behind it, and let the service
enforce who may change it. Explain a setting or a page with `info=` (a small (i) beside the title: `page_header`,
`section_title`), never with a caption at the bottom of the page.

## Turn on password reset emails
Nothing is chosen yet: choosing an email service means signing up with an outside company and adding its key to `.env`,
which the owner decides. Implement `EmailSender` (`forqen/services/email.py`) for that service and pass it as
`AccountService(db, settings, email=...)` in `forqen/app_factory.py`. The Forgot password page then shows its form and
sends links; until then it tells people to ask their business owner (Settings → Members and roles → Reset password).

## Public pages
About, Help, Contact and Legal are in `forqen/frontend/pages/public.py`; the password pages in `password.py`. They are
registered both before and after sign-in (`public_pages` in `forqen/frontend/pages/__init__.py`). Every link must go
somewhere real: `tests/test_link_map.py` checks it, and `docs/LINK_MAP.md` lists every page.

## Release checklist

1. On a feature branch: `ruff check .`, the full suite, and (if assistant logic changed) the evaluation.
2. Check the real database's checksum before and after the suite (tests must never touch it).
3. Boot the app on a temporary database: sign up, Home, ask a question, Settings, Your data, Privacy, phone width.
4. Update `CHANGELOG.md` and `BACKLOG.md`.
5. `git merge --no-ff` into `main`, run the full suite on `main`, tag `vX.Y.Z`, confirm `.env`, `logs/` and
   `data/backups/` are not tracked, push `main`, the branch and the tag.
