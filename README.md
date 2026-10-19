# Forqen

**BusinessOS AI for Indian small and medium-sized businesses.** An AI-first platform: ask questions about your business in plain English, upload bank statements, and get answers built from your own verified records.

**Phase 0** (platform foundation), **Phase 1: Finance AI**, **Phase 3: Sales data and Sales AI**, **Phase 4.0: accounts and sign-in**, **Phase 4.1: Inventory data**, **Phase 4.2: Inventory AI**, **Phase 4.3: Admin**, **Phase 4.4: onboarding and data control** and **Phase 4.5: hardening** (security review, performance on large data, backups, privacy fixes) are complete. What remains before hosting is listed in [BACKLOG.md](BACKLOG.md).

> ⚠️ **Local prototype, not yet production-secure.** Forqen now has real accounts (email and password, server-side sessions, invite codes), but it is not hosted behind HTTPS and the database is not encrypted. Run it on your own computer only; it listens on `localhost` by default. **Demo mode** (`FORQEN_DEMO_MODE=true`) turns sign-in off entirely and must only be used with synthetic data. See [docs/AUTH_PLAN.md](docs/AUTH_PLAN.md).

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
| **Accounts and sign-in**: email and password (scrypt), lockout after failed attempts, server-side sessions with idle and absolute expiry, invite codes, Owner-managed members | ✅ Working and tested. Sessions are per browser tab for now (see [BACKLOG.md](BACKLOG.md)) |
| **Demo mode** (`FORQEN_DEMO_MODE=true`): no sign-in, switch between fictional users | 🟡 For local demos with synthetic data only; refused in production |
| **Dashboard snapshot** | ✅ Real Finance AI figures, or an empty state. No invented numbers |
| **Finance DEMO DATA** | 🟡 Optional, synthetic, labelled on every page, never mixed with real records |
| **Sales**: orders with items, customers and products; import from CSV/XLSX (items or totals only) with review and duplicate protection; Sales booked by period, channel, product and customer ([guide](docs/SALES.md)) | ✅ Working and tested |
| **Shared customers and products**, linked to Finance invoices | ✅ Working and tested |
| **Automatic backup before database upgrades** (`data/backups/`, newest 10 kept) | ✅ Working and tested |
| **Inventory**: purchases (CSV/XLSX with review), stock counts, adjustments with reasons; expected stock, stock value at weighted average cost, low, slow-moving and dead stock, usage of ingredients between counts ([guide](docs/INVENTORY.md)) | ✅ Working and tested. Assistant tools come in Phase 4.2 |
| **Admin**: staff, tasks, reminders, Due today on Home, Admin assistant answers ([guide](docs/ADMIN.md)) | ✅ Working and tested |
| **First-run setup**: business name and type, city, financial year start, and the AI choice (off by default) ([guide](docs/ONBOARDING_AND_DATA.md)) | ✅ Working and tested |
| **Getting started checklist** on Home, ticked from real records; example files for every import | ✅ Working and tested |
| **Sample businesses** ("Sample: Traders", "Sample: Restaurant"): synthetic data in a separate business, deleted in one step | ✅ Working and tested |
| **Your data**: export everything (ZIP of CSV files), delete a business, leave a business, delete your account; **Privacy** page | ✅ Working and tested |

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

The first run creates `data/forqen.db`. To start completely fresh, stop the app, delete `data\forqen.db` and start it again. **This also deletes every account and any records you imported.**

### Normal mode (sign-in), the default

With `FORQEN_DEMO_MODE` empty or `false`, every page needs a signed-in account:

1. **Create account**: your name, email, a password (at least 10 characters, not a common password, not your email) and your first business. You become its **Owner**.
2. **Invite your team** from **Workspace → Members** (Owners only): choose a role and click **Create invite code**. The code (for example `FQ-7KQM-X3RT-PZ9A`) is shown once, with a message ready to paste into WhatsApp. It works once and expires after 7 days; pending invites can be revoked.
3. The other person opens Forqen, chooses **Create account → Join with an invite code** (or, if they already have an account, **My account → Join a business**). One account can belong to several businesses; the sidebar switcher shows only those.
4. **Log out** from the sidebar card. Sessions also end after 2 hours without activity and after 7 days in any case (`FORQEN_SESSION_IDLE_MINUTES`, `FORQEN_SESSION_MAX_DAYS`).

Sign-in is per browser tab: opening Forqen in a new tab, or reloading the page, asks you to sign in again. After 5 wrong passwords in 15 minutes the account is locked for 15 minutes. Forqen never sends email.

**Forgotten passwords.** There is no "Forgot password" link:
- **Admins, Accountants and Viewers**: an Owner opens **Members** and clicks **Reset password**. Forqen shows a one-time password once; the person signs in with it and must choose a new password straight away. Their sessions end.
- **An Owner who is locked out**: on the computer where Forqen runs, use the reset tool. It shows the account, asks you to type `RESET`, then prints a one-time password, ends the account's sessions and clears any lock:

  ```powershell
  .\.venv\Scripts\python.exe tools\reset_password.py --email owner@example.com
  ```

**Roles.** Owner: everything, including members. Admin: also edits the business profile. Accountant: imports and edits records. Viewer: read-only. **Since Phase 4.0 only Owners manage members** (invites, roles, removal, password resets); Admins no longer can. A business always keeps at least one Owner.

### Demo mode (no sign-in, synthetic data only)

Set `FORQEN_DEMO_MODE=true` in `.env` (or the environment) and restart. There is no sign-in: a **View as demo user** picker switches between the fictional users below, and every page shows a "Demo mode, not secure, synthetic data only" banner. Forqen refuses to start in demo mode when `FORQEN_ENV=production`. With `FORQEN_SEED_DEMO_DATA=true` (the default in development), the first run adds the fictional demo businesses and users.

## Try Finance AI with sample data

All sample data is synthetic. See [docs/FINANCE_AI.md](docs/FINANCE_AI.md) for the full guide and calculation rules.

1. Open **Finance AI → Import records**, choose `samples\forqen_sample_transactions_SYNTHETIC.csv`, keep the suggested matches, click **Check rows**, then **Import 91 transactions**.
2. Open **Finance overview**: metrics, three charts and insights for June–September 2026. Change the date range or categories to see everything update.
3. Import the same file again: all 91 rows show **Already imported** and nothing is added.
4. Import `samples\sample_with_errors_SYNTHETIC.csv`: match **Transaction type** to the `Dr/Cr` column, choose a type for "Debit", then see each problem explained in the review table. Fix a cell or untick rows.
5. Open **Invoices & payments**: add an invoice with a past due date, record a partial payment, and watch Outstanding and Overdue update.
6. Or, on a business with no records, click **Load DEMO DATA** on the Finance overview, then **Remove demo data** when done.

To test with a different user's permissions in demo mode, switch **View as demo user** to Meera (Viewer, read-only). In normal mode, invite a second account as a Viewer and sign in with it in another browser tab.

## Development commands

| Task | Command |
|---|---|
| Run the app | `.\.venv\Scripts\python.exe -m streamlit run app.py` |
| Run all tests (**required before every merge**; 8 processes in parallel, about 2 minutes) | `.\.venv\Scripts\python.exe -m pytest` |
| Quick test run while developing (skips tests marked `slow`, those taking 1 s or more) | `.\.venv\Scripts\python.exe -m pytest -m "not slow"` |
| Run tests in one process (for debugging one test) | `.\.venv\Scripts\python.exe -m pytest -n 0 tests\test_accounts.py` |
| Check dependencies for known vulnerabilities | `.\.venv\Scripts\python.exe -m pip_audit` |
| Back up the database (safe while the app runs) | `.\.venv\Scripts\python.exe tools\backup_db.py` |
| Time pages and answers on three years of generated data | `.\.venv\Scripts\python.exe tools\large_data_check.py` |
| Check for code errors (ruff, errors only: unused or undefined names, invalid code) | `.\.venv\Scripts\python.exe -m ruff check .` |
| Run only the normal-mode tests (demo mode off, as real users run it) | `.\.venv\Scripts\python.exe -m pytest tests\test_normal_mode.py -v` |
| Run one test file | `.\.venv\Scripts\python.exe -m pytest tests\test_access_control.py -v` |
| Run only Finance AI tests | `.\.venv\Scripts\python.exe -m pytest tests\finance -v` |
| Reset demo data | `Remove-Item data\forqen.db` (with the app stopped; also deletes accounts) |
| Reset a locked-out Owner's password | `.\.venv\Scripts\python.exe tools\reset_password.py --email owner@example.com` |

## Backups and restoring

`tools\backup_db.py` copies the database into `data\backups\` (for example `forqen-backup-20261018-020000.db`). It uses
SQLite's online backup API, so it is safe while the app is running, and checks every copy before keeping it. To back up
every day, schedule it with Windows Task Scheduler.

After each new backup, older copies are rotated: the newest copy of each of the last **7 days** and of each of the last
**4 weeks** that have a backup is kept (`FORQEN_BACKUP_KEEP_DAILY`, `FORQEN_BACKUP_KEEP_WEEKLY`). Forqen also copies the
database before every update of its structure, and the demo reset tool copies it before a reset; those copies are
rotated the same way. Only Forqen's own copies are rotated: **to keep a copy forever, rename it** (for example to
`keep-before-big-import.db`). `tools\backup_db.py --dry-run` shows what would be removed, without removing anything.

**Restoring a backup**

1. Stop the app (close the terminal running Streamlit, or press Ctrl+C there).
2. Run, with the backup you want:
   ```powershell
   .\.venv\Scripts\python.exe tools\backup_db.py --restore data\backups\forqen-backup-20261018-020000.db
   ```
   The current database is first saved as `data\backups\forqen-before-restore-<date>-<time>.db`, so nothing is lost
   if you picked the wrong backup. A damaged backup is refused.
3. Start the app again. If the backup is from an older version of Forqen, the app updates it on start (and backs it up
   first).

Without the tool: stop the app, copy the backup file over `data\forqen.db` (keep the old file somewhere first), delete
any `data\forqen.db-wal` or `data\forqen.db-shm` file next to it, and start the app.

Backups are files on this computer. Copy them somewhere else (an external drive or cloud storage you trust) to survive a
lost or broken laptop. Backups also keep deleted data until the rotation removes them (see the Privacy page).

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
| `FORQEN_DEMO_MODE` | `false` | `true` = no sign-in, demo user picker, banner on every page. **Refused in production.** (`FORQEN_AUTH_MODE` is no longer used and is ignored) |
| `FORQEN_SESSION_IDLE_MINUTES` | `120` | Sign-in sessions end after this long without activity |
| `FORQEN_SESSION_MAX_DAYS` | `7` | Sign-in sessions end after this long in any case |
| `FORQEN_DATABASE_PATH` | `data/forqen.db` | SQLite file (relative to the project folder) |
| `FORQEN_SEED_DEMO_DATA` | `true` (dev) | Add the fictional demo businesses and users (any that are missing) |
| `FORQEN_SEED_DEMO_FINANCE` | `true` (dev only) | Fill Demo Traders and Demo Spice Kitchen with 12 months of synthetic finance data, ending today, when they have no records |
| `FORQEN_INVENTORY_SLOW_MOVING_DAYS` | `60` | Sold and tracked products with stock but no sales for this many days are "slow moving" |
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

Demo users exist only for demo mode; they have no password and cannot sign in in normal mode.

| Demo user | Access |
|---|---|
| Asha Rao | Owner of Demo Traders Pvt. Ltd., Demo Spice Kitchen and Demo New Shop |
| Ravi Menon | Accountant at Demo Traders Pvt. Ltd. (can import and manage invoices; cannot edit the profile) |
| Meera Shah | Viewer at Demo Spice Kitchen (read-only, including finance) |
| Neha Gupta | Owner of Demo Textiles LLP. Nobody else can see this business |

### Demo data

Each demo business has its own generated, fictional data (`forqen/demo/profiles.py` and `forqen/demo/stock.py`): Finance records, Sales orders, customers, products and Inventory generated together, so their figures differ and any data leaking between businesses would be visible:

- **Demo Traders Pvt. Ltd.**: wholesale electrical and hardware. B2B invoices on 30–60 day credit, late and seriously overdue customers, a Diwali-season peak. Stock purchases (the large majority of its costs, gross margin about 15–22%) come from an inventory simulation, with a September stock build-up before Diwali, quarterly counts, dead stock and reorder levels.
- **Demo Spice Kitchen**: restaurant and cloud kitchen. Daily cash and UPI takings, weekend peaks, a monsoon dip, delivery-platform commissions, occasional catering invoices. Ingredients are stock items bought several times a week and counted every Sunday; menu items do not track stock (Forqen does not know recipes).
- **Demo New Shop**: no records, to show empty states.

Both stocked businesses include a few deliberate anomalies (a supplier paid twice, one unusually large repair) for Financial Insights to find. All of it is labelled DEMO DATA.

To replace the demo businesses' records in an existing database (for example, one that has the same file imported into both, or one created before Phase 4.1 that has no demo inventory), run the reset tool. It covers Finance, Sales and Inventory. It does a dry run unless you add `--apply`, refuses anything it cannot positively identify as a demo business, backs up to `data/backups/` first, and records the reset in the activity log. Stop the app before applying. Applying works only in demo mode (`FORQEN_DEMO_MODE=true`).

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
- HTTPS hosting behind a reverse proxy, with the session in a secure cookie instead of per tab ([docs/AUTH_PLAN.md](docs/AUTH_PLAN.md), [BACKLOG.md](BACKLOG.md));
- encryption of the database and stored documents, and off-machine copies of the backups;
- a data-processing agreement and privacy review for any external AI provider;
- OCR for scanned statements, and multi-currency support.

## Troubleshooting

- **"DLL load failed … An Application Control policy has blocked this file"**: Windows Smart App Control blocks some newly released compiled packages. `pandas` is pinned to 2.2.3 for this reason. If you set up the project before Finance AI, run `.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt` again to add `openpyxl`. Avoid upgrading compiled packages without testing that they still import.
- **Records seem to be missing**: every business has its own transactions and invoices. Check the business shown in the sidebar and in each Finance page header. After a restart Forqen reopens the business you last used.
- **Port 8501 already in use**: another Streamlit app is running. Stop it, or add `--server.port 8502` to the run command.
- **"Forqen could not start"**: a `.env` value is invalid. The message names the variable; compare it with `.env.example`.

## Known issues

- **Intermittent test collection error in `tests/assistant/test_gemini_provider.py`**: confirmed on 2026-10-13. Windows Smart App Control sometimes blocks the compiled `pydantic_core` library that Google's Gemini SDK uses (`ImportError: DLL load failed while importing _pydantic_core: An Application Control policy has blocked this file.`). It happened after the machine had been idle, lasted a few minutes, and then cleared by itself; the same file then loaded normally and all tests passed. While it lasts, the app still runs (AI answers fall back to verified figures) but that test file cannot be imported. Wait and rerun; do not change Windows security settings. Output is kept in `logs/` (git-ignored).
