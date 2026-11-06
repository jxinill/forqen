# Architecture

Python 3.12, Streamlit for the interface, SQLite through a `Database` interface, pytest. Everything lives in the
`forqen` package; `app.py` only calls `forqen.frontend.main.run()`.

## Layers

| Layer | Folder | May import |
|---|---|---|
| Models | `forqen/models` | nothing above it (plain dataclasses, validation, money and wording helpers) |
| Data | `forqen/data` | models (database, migrations, shared repositories, backups) |
| Services | `forqen/services` | data, models (accounts, access control, business profile, importing, read cache) |
| AI | `forqen/ai` | models (providers, resilience: retries, time budget, circuit breaker) |
| Modules | `forqen/modules/<name>` | services, data, models, the assistant core contracts; **never another module** |
| Assistant | `forqen/assistant` | `core` is module-agnostic; `plugins.py` wires modules and bridges |
| Frontend | `forqen/frontend` | services and modules, **never `forqen.data`** directly; Streamlit lives only here |

`forqen/app_factory.py` builds `AppServices` (one per process) and wires everything. Orchestration code that needs
several modules (demo reset, data export and deletion, samples, onboarding) lives at the package top level.

## Modules and plugins

Finance, Sales, Inventory and Admin each have a `models.py`, `repository.py` (their tables), `service.py` (permission
checks, audit log), `calculations.py`, an importer where they import files, and `assistant_plugin.py`.

A plugin returns a `ModuleManifest` (`forqen/assistant/core/contracts.py`): its read-only tools (`ToolSpec` with a JSON
schema), template intents (`Intent`), routing topics, prompt rules, the names it may expose (`party_names`, checked for
leaks) and private texts that must never be sent (`private_texts`, e.g. task titles). `forqen/assistant/plugins.py`
registers all manifests in a `ToolRegistry`.

## Ports

Where one module needs another's data, a small read-only port in `forqen/services` defines the shape and the app factory
plugs in the implementation: Inventory reads quantities sold through `SoldQuantities` (implemented by Sales); deleting a
sales import clears invoice links through `OrderLinks` (implemented by Finance); Finance's Collections page creates
follow-up tasks through `FollowUpTasks` (implemented by Admin, `forqen/services/followup_tasks.py`); an Inventory
purchase on credit creates its Finance bill through `SupplierBills` (implemented by Finance,
`forqen/services/supplier_bills.py`); a purchase from Tally adds its stock through `StockImport` (implemented by Inventory, `forqen/services/stock_import.py`); an accepted quotation becomes a Sales order through `OrderEntry` (implemented by Sales,
`forqen/services/order_entry.py`); Finance's CA pack reads stock at a period's end through `StockReader` (implemented by
Inventory, `forqen/services/stock_valuation.py`). Modules never import each other.

Alerts (`forqen/services/alerts.py`): each module declares an `AlertManifest` of read-only rules in its own
`alert_rules.py`; the app factory hands them to the `AlertCenter`, which never names a module. Alert settings, states and
history live in shared tables written only by `forqen/data/alerts.py`.

## Bridges

Questions that span modules (why Sales booked differs from money received; a loss explained by stock) are answered by
bridge plugins in `forqen/assistant/bridges`. A bridge calls other modules' tools only through the core's invoker, for
tools it declares in `depends_on`; it never imports module code, and bridges cannot call bridges.

## Table ownership

Each table has one owner (its module, or `forqen/data` for shared tables such as customers, products and suppliers).
Only the owner's repository writes to it. Deleting a business asks every owner to delete its own rows.

## The assistant flow

1. `Assistant.answer` (`forqen/assistant/core/assistant.py`) sets the business's financial year and opens a read cache.
2. **Template**: if the question matches an intent in full, ForQen runs the intent's fixed tools and writes the answer
   itself ("Verified answer"). No AI.
3. If the business has AI off, or no provider is set up: a deterministic router picks tools and the verified figures are
   shown ("Verified figures").
4. Otherwise the question (names replaced with labels), the redacted history and only the relevant modules' tools go to
   the AI, which plans tool calls. Tools run with the user's permissions; the results are checked for raw names and
   private texts (fail closed).
5. The AI writes the answer from the results. **Grounding**: every figure must match a verified figure exactly at the
   precision written, or the AI text is rejected and the verified figures are shown instead.
6. Labels are mapped back to real names in what the user sees. Provider failures fall back to verified figures.

The Assistant page (`forqen/frontend/pages/assistant.py`) only displays answers; Home and other pages hand questions to
it.

## The question log

After each answer, the Assistant page records a question log entry (`forqen/assistant/question_log.py: build_entry`,
outside the core, so answering is unchanged): the question with names replaced by the shared redactor's labels and
task text removed (fail closed: a placeholder if it cannot be checked), each tool with its arguments (stamped on
`ToolResult.arguments` by the registry) and exact dates, the answer path, grounding and leak-check results, latency,
model and provider error kinds. Never the answer text. The table `question_log` is shared (written only by
`forqen/data/question_log.py`); `QuestionLogService` checks permissions (Owner-only reading) and applies retention.

## Languages

`forqen/i18n`: catalogs in `catalogs/{en,hi,gu,hi_latn}.json`, English as the fallback. `tr(key, **values)` gives text in the current language; `lt(key)` is for a module-level constant, read when used. A `Lazy` is a `str` whose raw value is English, so C code (protobuf, Arrow) sees the English: **in pages, turn one into text with `str()` before handing it to Streamlit or a table**, and build dicts keyed by text at render time. `tests/test_i18n_pages.py` catches a miss.

- Tools always run in English, because templates find figures by English fact label; answers render in `answer_language(question, setting)`. So a template looks figures up with literal English labels, never `tr()`, and `from_english` shows a tool's fixed note in the answer's language.
- PDFs (7.0): `models/pdf_fonts.py` lays text out with ReportLab Paragraphs shaped by uharfbuzz (both pinned; the hooks touch ReportLab internals, so upgrade them together), one font per word, and writes each word's original letters as /ActualText. Plain pypdf extraction still sees shaped glyphs for joined letters; `pdf_text` reads the /ActualText. Bold faces are generated locally by `tools/build_bold_fonts.py` from the bundled variable fonts. Payslips use the staff member's language, invoices and quotations their document language.
- `i18n/tool_words.py`: tools still run in English; `localize` turns their finished text into the reader's language by catalog match, carrying figures across exactly, before grounding.
- English on purpose: CA pack contents, file templates (`in_english`), the audit log, stored records (categories, descriptions), state names, AI prompts and tool descriptions. WhatsApp messages choose their language per message with `tr(key, lang=...)`.
- Words in a table's columns or a chart's data frame: a chart's frame keeps literal column names, with `title=tr(...)` on the encoding.

## Guard tests

- `tests/test_i18n.py`, `tests/test_i18n_pages.py`, `tests/assistant/test_languages.py`, `tests/assistant/test_language_answers.py`: nothing written outside the catalogs, no missing key, placeholders agree, WhatsApp unchanged, every page rendered in Hindi and Gujarati, identical figures in three languages.
- `tests/test_architecture.py`: layer rules, modules not importing each other, bridges, table ownership, no float
  rounding outside `forqen/models/money.py`.
- `tests/assistant/test_behaviour_baseline.py`: recorded prompts, tool calls and answers; any change must be deliberate
  (`FORQEN_UPDATE_BASELINE=1`) and reviewed line by line.
- `tests/test_tenant_isolation.py` (businesses never see each other), `tests/test_security_xss.py` (escaping),
  `tests/test_stale_permissions.py` (writes re-check the role), `tests/test_no_external_hosts.py`,
  `tests/test_no_provider_names.py`.
- `forqen/data/database.py: guard_database_path`: under pytest, any database outside the temporary folder is refused.
  The demo user switcher and seeded demo businesses exist only under pytest (`forqen.config.running_tests`).

## Data and performance

Money is integer paise; percentages are exact decimals. Migrations live in `forqen/data/database.py` (`MIGRATIONS`), with
a backup before every update. Records are read once per page run (`read_cache`) and kept between page runs until a
business record changes (`forqen/data/recent.py`, driven by the `data_revision` triggers).

## Design system (Phase 8.0)

`forqen/frontend/design/tokens.py` holds every colour, glow, radius, spacing and type value (light, dark, and the night
pages); `theme.py` builds the stylesheet from them for the reader's appearance and language, and puts the same mode's
values in the theme Streamlit sends each page run, so Streamlit's own tables and menus match. `tools/build_theme.py`
writes `.streamlit/config.toml` and the brand mark from the tokens. Pages never write a colour (tests/test_design_tokens.py).
The five designed pages follow docs/design/mockups/; DESIGN.md wins where they differ.

