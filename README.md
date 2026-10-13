# Forqen

**BusinessOS AI for Indian small and medium-sized businesses.** An AI-first platform: ask questions about your business in plain English, upload bank statements, and get answers built from your own verified records.

**Phase 0** (platform foundation), **Phase 1: Finance AI** and **Phase 3.0: Sales data** are complete. Sales AI assistant tools, Inventory AI and Admin AI are planned.

> ⚠️ **Demo build, not production-secure.** There is no login. A "View as demo user" picker switches between fictional users, and the businesses are fictional. Finance figures come only from records you import, or from optional, clearly labelled DEMO DATA. Run it on your own computer only; it listens on `localhost` by default. See [docs/AUTH_PLAN.md](docs/AUTH_PLAN.md).

---

## What works and what is a placeholder

| Area | Status |
|---|---|
| **AI-first Home**: chat with the Forqen assistant, suggested prompts, attach statements, verified-figures strip, tool links | ✅ Working |
| **Gemini AI assistant** via Google's official SDK: read-only tools, grounded answers, grounding check, private by default ([guide](docs/AI_ASSISTANT.md)) | ✅ Working (needs `GEMINI_API_KEY`; verified-figures mode without it) |
| **Document ingestion**: bank statements, transaction exports, expense/sales reports (CSV, Excel, text PDF), P&L statements for reference ([guide](docs/DOCUMENTS.md)) | ✅ Working and tested |
| Financial insights page (rule-based observations + unusual transactions) | ✅ Working |
| Navigation, business switcher, premium dark theme with the Forqen logo | ✅ Working |
| Business profile: name, country, currency, type, state, city; validated editing | ✅ Working (stored in SQLite) |
| Multi-business data separation (data access scoped to one business per request) | ✅ Working and tested |
| Roles and permissions (Owner, Admin, Accountant, Viewer) per business | ✅ Working and tested |
| Activity (audit) log of profile, import, invoice and payment changes | ✅ Working |
| **Finance AI**: CSV/XLSX import with column mapping, validation, fixing and duplicate protection | ✅ Working and tested |
| **Finance AI**: revenue, expenses, net profit, margin, monthly trends, category breakdown, filters | ✅ Working and tested |
| **Finance AI**: invoices, partial payments, outstanding and overdue amounts | ✅ Working and tested |
| **Finance AI**: rule-based insights with explanations (no AI service or key needed) | ✅ Working and tested |
| **Finance AI → Metrics Center**: 49 business calculators in 6 categories, from typed values or imported records; saved calculations; CSV export ([guide](docs/METRICS_CENTER.md)) | ✅ Working and tested |
| Optional AI provider configuration (none / Ollama / OpenAI-compatible) + "Test connection" | ✅ Working; no provider is needed |
| Error handling (friendly messages, config validation, logging) | ✅ Working |
| **Authentication** | 🟡 **Demo placeholder.** Identity picker only; real login is planned |
| **Dashboard snapshot** | ✅ Real Finance AI figures, or an empty state. No invented numbers |
| **Finance DEMO DATA** | 🟡 Optional, synthetic, labelled on every page, never mixed with real records |
| **Sales**: orders with items, customers and products; import from CSV/XLSX (items or totals only) with review and duplicate protection; Sales booked by period, channel, product and customer ([guide](docs/SALES.md)) | ✅ Working and tested |
| **Shared customers and products**, linked to Finance invoices | ✅ Working and tested |
| **Automatic backup before database upgrades** (`data/backups/`, newest 10 kept) | ✅ Working and tested |
| **Inventory, Admin AI pages** | 🟡 **Placeholder.** Planned modules |

## Technology

All free and open source, and runs locally at no cost.

| Choice | Why |
|---|---|
| **Python 3.12** | Already installed; a strong AI and data ecosystem |
| **Streamlit** | The fastest way to build a professional UI in pure Python. Kept in `forqen/frontend` only, so it can be replaced later |
| **SQLite** (Python standard library) | Zero setup, zero cost. Accessed through a `Database` interface so PostgreSQL can be added later |
| **pytest** | Unit, integration and headless UI tests (Streamlit `AppTest`) |
| **No AI SDKs** | Providers are called with the standard library, so there are no vendor lock-in or extra dependencies |

## Setup (Windows, PowerShell)

Requires Python 3.12+. Run these from the project folder:

```powershell
cd $env:USERPROFILE\Forqen
python -m venv .venv                                   # skip if .venv already exists
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env                             # optional: every setting has a default
```

## Run the app

```powershell
cd $env:USERPROFILE\Forqen
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open <http://localhost:8501>. Stop the app with `Ctrl+C`.

The first run creates `data/forqen.db` with the fictional demo businesses and users (no finance records). To start completely fresh, stop the app, delete `data\forqen.db` and start it again. **This also deletes any finance records you imported.**

## Try Finance AI with sample data

All sample data is synthetic. See [docs/FINANCE_AI.md](docs/FINANCE_AI.md) for the full guide and calculation rules.

1. Open **Finance AI → Import records**, choose `samples\forqen_sample_transactions_SYNTHETIC.csv`, keep the suggested matches, click **Check rows**, then **Import 91 transactions**.
2. Open **Finance overview**: metrics, three charts and insights for June–September 2026. Change the date range or categories to see everything update.
3. Import the same file again: all 91 rows show **Already imported** and nothing is added.
4. Import `samples\sample_with_errors_SYNTHETIC.csv`: match **Transaction type** to the `Dr/Cr` column, choose a type for "Debit", then see each problem explained in the review table. Fix a cell or untick rows.
5. Open **Invoices & payments**: add an invoice with a past due date, record a partial payment, and watch Outstanding and Overdue update.
6. Or, on a business with no records, click **Load DEMO DATA** on the Finance overview, then **Remove demo data** when done.

To test with a different user's permissions, switch **View as demo user** to Meera (Viewer, read-only).

## Development commands

| Task | Command |
|---|---|
| Run the app | `.\.venv\Scripts\python.exe -m streamlit run app.py` |
| Run all tests | `.\.venv\Scripts\python.exe -m pytest` |
| Run one test file | `.\.venv\Scripts\python.exe -m pytest tests\test_access_control.py -v` |
| Run only Finance AI tests | `.\.venv\Scripts\python.exe -m pytest tests\finance -v` |
| Reset demo data | `Remove-Item data\forqen.db` (with the app stopped) |

## Turn on the AI assistant (optional)

1. Get a Gemini API key from Google AI Studio.
2. `Copy-Item .env.example .env`, then set `GEMINI_API_KEY=your-key` in `.env`. Never share or commit `.env`.
3. Restart Forqen. The Home page shows "AI: Google Gemini". Check with **Settings → Test connection**.

Without a key, everything else works, and the assistant answers with verified figures only, clearly labelled "no AI". Gemini usage is billed or rate-limited by Google according to your plan; it is not unlimited.

## Configuration

Settings come from environment variables or a `.env` file (copy `.env.example`). Real environment variables take precedence. Invalid values stop the app with a clear message.

| Variable | Default | Purpose |
|---|---|---|
| `FORQEN_ENV` | `development` | `development`, `test` or `production` |
| `FORQEN_AUTH_MODE` | `demo` | `demo` (no login). `oidc` is planned. **`demo` is refused in production** |
| `FORQEN_DATABASE_PATH` | `data/forqen.db` | SQLite file (relative to the project folder) |
| `FORQEN_SEED_DEMO_DATA` | `true` (dev) | Add the fictional demo businesses and users (any that are missing) |
| `FORQEN_SEED_DEMO_FINANCE` | `true` (dev only) | Fill Demo Traders and Demo Spice Kitchen with 12 months of synthetic finance data, ending today, when they have no records |
| `FORQEN_LOG_LEVEL` | `INFO` | Logging verbosity |
| `GEMINI_API_KEY` | — | Google Gemini API key. Setting it selects Gemini automatically |
| `FORQEN_AI_PROVIDER` | `none` (or `gemini` when a key is set) | `none`, `gemini`, `ollama` or `openai_compatible` |
| `FORQEN_AI_SHARE_NAMES` | `false` | Send customer/supplier names to the AI provider (otherwise replaced with labels) |
| `FORQEN_AI_MODEL` | Gemini: `gemini-3.8-flash` | Model name (required for Ollama/OpenAI-compatible) |
| `FORQEN_AI_BASE_URL` | Ollama: `http://localhost:11434` | Provider endpoint |
| `FORQEN_AI_API_KEY` | — | Only for providers that need one. **Keep it in `.env`, never in code** |
| `FORQEN_AI_TIMEOUT_SECONDS` | `30` | Request timeout |

**Free local AI (optional):** install [Ollama](https://ollama.com), run `ollama pull llama3.2`, then set `FORQEN_AI_PROVIDER=ollama` and `FORQEN_AI_MODEL=llama3.2` in `.env` and restart. Use **Platform settings → Test connection** to check it.

## Demo users

| Demo user | Access |
|---|---|
| Asha Rao | Owner of Demo Traders Pvt. Ltd., Demo Spice Kitchen and Demo New Shop |
| Ravi Menon | Accountant at Demo Traders Pvt. Ltd. (can import and manage invoices; cannot edit the profile) |
| Meera Shah | Viewer at Demo Spice Kitchen (read-only, including finance) |
| Neha Gupta | Owner of Demo Textiles LLP. Nobody else can see this business |

### Demo data

Each demo business has its own generated, fictional data (`forqen/demo/profiles.py`): Finance records and Sales orders, customers and products generated together, so their figures differ and any data leaking between businesses would be visible:

- **Demo Traders Pvt. Ltd.**: wholesale electrical and hardware. B2B invoices on 30–60 day credit, late and seriously overdue customers, a Diwali-season peak, stock purchases.
- **Demo Spice Kitchen**: restaurant and cloud kitchen. Daily cash and UPI takings, weekend peaks, a monsoon dip, delivery-platform commissions, occasional catering invoices.
- **Demo New Shop**: no records, to show empty states.

Both stocked businesses include a few deliberate anomalies (a supplier paid twice, one unusually large repair) for Financial Insights to find. All of it is labelled DEMO DATA.

To replace the demo businesses' records in an existing database (for example, one that has the same file imported into both), run the reset tool. It does a dry run unless you add `--apply`, refuses anything it cannot positively identify as a demo business, backs up to `data/backups/` first, and records the reset in the activity log. Stop the app before applying.

```powershell
.\.venv\Scripts\python.exe tools\reset_demo_data.py
.\.venv\Scripts\python.exe tools\reset_demo_data.py --apply
```

## Project structure

```
Forqen/
├── app.py                     # Entry point: streamlit run app.py
├── forqen/
│   ├── config.py              # Settings from env/.env, validated
│   ├── errors.py              # Error types with user-safe messages
│   ├── app_factory.py         # Wires all services together (no UI code)
│   ├── models/                # Data models + validation: business, identity, audit
│   ├── data/                  # Database interface, SQLite, migrations, repositories, demo seed
│   ├── services/              # Business logic: access control, business profile
│   ├── ai/                    # AI providers behind one interface (Gemini, Ollama, OpenAI-compatible)
│   ├── assistant/             # AI assistant: core/ (planner, router, grounding, privacy checks) + plugins.py (module list)
│   ├── modules/
│   │   ├── registry.py        # The list of modules and their status
│   │   └── finance/           # Finance AI: money, models, calculations, insights, importer, repository, service, assistant_plugin
│   │       ├── metrics/       # Metrics Center: engine, catalog of 49 metrics, imported-data sources, saved calculations
│   │       └── documents/     # Document ingestion: read, classify, extract, review, import
│   └── frontend/              # Streamlit only
│       ├── main.py            # Page config, sidebar, navigation
│       ├── design/            # Design tokens, CSS, formatting, reusable components
│       └── pages/             # Dashboard, module overview, business profile, settings, finance/
├── tests/                     # pytest suite, including headless UI tests
├── docs/                      # ARCHITECTURE.md, AUTH_PLAN.md, FINANCE_AI.md, METRICS_CENTER.md, AI_ASSISTANT.md, DOCUMENTS.md
├── tools/                     # make_brand_assets.py (dark-theme versions of the provided logo)
├── samples/                   # Synthetic CSV/Excel/PDF statements and files for trying imports
├── assets/                    # Logo
├── .streamlit/config.toml     # Theme; binds to localhost
├── .env.example               # Configuration template (copy to .env)
├── requirements.txt           # Runtime dependencies
└── requirements-dev.txt       # + test dependencies
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the layer rules and how to add a module.

## Production blockers (not yet done)

Forqen is a local prototype. Before it holds real customer data it needs:
- real authentication and per-user access ([docs/AUTH_PLAN.md](docs/AUTH_PLAN.md)). Today a demo picker lets anyone switch users;
- encryption of the database and stored documents, backups, and HTTPS hosting;
- a data-processing agreement and privacy review for any external AI provider;
- OCR for scanned statements, and multi-currency support.

## Troubleshooting

- **"DLL load failed … An Application Control policy has blocked this file"**: Windows Smart App Control blocks some newly released compiled packages. `pandas` is pinned to 2.2.3 for this reason. If you set up the project before Finance AI, run `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt` again to add `openpyxl`. Avoid upgrading compiled packages without testing that they still import.
- **Records seem to be missing**: every business has its own transactions and invoices. Check the business shown in the sidebar and in each Finance page header. After a restart Forqen reopens the business you last used.
- **Port 8501 already in use**: another Streamlit app is running. Stop it, or add `--server.port 8502` to the run command.
- **"Forqen could not start"**: a `.env` value is invalid. The message names the variable; compare it with `.env.example`.

## Known issues

- **Intermittent test collection error in `tests/assistant/test_gemini_provider.py`**: confirmed on 2026-10-13. Windows Smart App Control sometimes blocks the compiled `pydantic_core` library that Google's Gemini SDK uses (`ImportError: DLL load failed while importing _pydantic_core: An Application Control policy has blocked this file.`). It happened after the machine had been idle, lasted a few minutes, and then cleared by itself; the same file then loaded normally and all tests passed. While it lasts, the app still runs (AI answers fall back to verified figures) but that test file cannot be imported. Wait and rerun; do not change Windows security settings. Output is kept in `logs/` (git-ignored).
