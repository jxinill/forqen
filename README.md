# Forqen

**A business assistant for Indian small and medium-sized businesses.** Owners import their bank statements, sales,
purchases and stock counts, see verified figures for Finance, Sales, Inventory and Admin, and ask questions in plain
English. Every answer is built from the business's own records.

Version 1.0. A local application: run it on your own computer. What remains before hosting it for customers is in
[BACKLOG.md](BACKLOG.md) under "Before hosting".

## Principles

- **Verified figures first.** Every figure is calculated by Forqen from the business's records. AI only writes
  explanations, and an AI answer is shown only if every figure in it matches the records.
- **AI is optional and off by default.** With AI off nothing is ever sent to an AI service, and every page and
  verified answer still works. With AI on, only summarised figures are sent; names are hidden unless the Owner shares
  them; task and reminder text is never sent. The AI can only read records, never change them.
- **Each business's data is its own.** Records are separated by business and role; owners can export everything or
  delete it.
- **No invented numbers.** Empty means empty; sample data is always labelled and kept in a separate business.

## Install (Windows, PowerShell)

Requires Python 3.12+.

```powershell
cd $env:USERPROFILE\Forqen
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

Optional AI: set `GEMINI_API_KEY` in `.env` (see `.env.example`). Without a key Forqen works fully, without AI
explanations.

## Run

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open http://localhost:8501. Choose **Create account**, enter your name, email, a password and your business name, then
finish **Set up your business** (type, city, financial year start, and whether to use AI). To look around first, use
**Explore a sample business**: a separate business with synthetic records that you can delete in one step.

Invite your team from **Members** (Owners only); each person signs up with their invite code.

## Tests

| What | Command |
|---|---|
| Quick run while working (about 1 minute) | `.\.venv\Scripts\python.exe -m pytest -m "not slow"` |
| Full suite, required before every merge (about 1.5 minutes, 8 processes) | `.\.venv\Scripts\python.exe -m pytest` |
| One test file, one process (for debugging) | `.\.venv\Scripts\python.exe -m pytest -n 0 tests\test_accounts.py` |
| Code errors | `.\.venv\Scripts\python.exe -m ruff check .` |
| Known vulnerabilities in dependencies | `.\.venv\Scripts\python.exe -m pip_audit` |
| Pages and answers on three years of generated data | `.\.venv\Scripts\python.exe tools\large_data_check.py` |

Tests never open the real database (a guard refuses any database outside the temporary folder while pytest runs) and
never call a real AI service.

### Assistant evaluation (real AI, on demand)

`tools\eval_assistant.py` asks the real AI provider a fixed set of questions against generated demo data and reports
tool choice, grounding and timing. It uses your `GEMINI_API_KEY` and quota, so run it only after changing assistant
logic or the AI model:

```powershell
.\.venv\Scripts\python.exe tools\eval_assistant.py
```

## Back up and restore

```powershell
.\.venv\Scripts\python.exe tools\backup_db.py            # a checked copy in data\backups, safe while the app runs
.\.venv\Scripts\python.exe tools\backup_db.py --dry-run  # what rotation would remove
```

Rotation keeps the newest copy of each of the last 7 days and 4 weeks that have a backup; Forqen also backs up before
every database update. Rename a copy (for example `keep-before-import.db`) to keep it forever. Schedule the command
daily with Windows Task Scheduler, and copy backups to another place you trust.

**To restore:** stop the app, then run

```powershell
.\.venv\Scripts\python.exe tools\backup_db.py --restore data\backups\forqen-backup-20261018-020000.db
```

The current database is first saved as `data\backups\forqen-before-restore-<date>-<time>.db`. Start the app again; an
older backup is updated automatically (and backed up first).

## More

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the code is organised.
- [docs/HOW_TO_CONTINUE.md](docs/HOW_TO_CONTINUE.md): adding modules, tools, templates and migrations; the release checklist.
- [CHANGELOG.md](CHANGELOG.md) and [BACKLOG.md](BACKLOG.md).
- Module guides: [Finance](docs/FINANCE_AI.md), [Metrics Center](docs/METRICS_CENTER.md), [Documents](docs/DOCUMENTS.md),
  [Sales](docs/SALES.md), [Inventory](docs/INVENTORY.md), [Admin](docs/ADMIN.md), [Assistant](docs/AI_ASSISTANT.md),
  [Onboarding and data](docs/ONBOARDING_AND_DATA.md), [Accounts](docs/AUTH_PLAN.md).
