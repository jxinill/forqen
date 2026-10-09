# Forqen

**BusinessOS AI for Indian small and medium-sized businesses.** Forqen will bring finance, sales, inventory and admin into one platform with a shared AI assistant.

This repository contains **Phase 0: the platform foundation**. Finance AI (Phase 1) is the next module to be built.

> ⚠️ **Demo build, not production-secure.** There is no login. A "View as demo user" picker switches between fictional users. All businesses and figures are synthetic. Run it on your own computer only; it listens on `localhost` by default. See [docs/AUTH_PLAN.md](docs/AUTH_PLAN.md).

---

## What works and what is a placeholder

| Area | Status |
|---|---|
| Dashboard with module cards, navigation, business switcher | ✅ Working |
| Business profile: name, country, currency, type, state, city; validated editing | ✅ Working (stored in SQLite) |
| Multi-business data separation (data access scoped to one business per request) | ✅ Working and tested |
| Roles and permissions (Owner, Admin, Accountant, Viewer) per business | ✅ Working and tested |
| Activity (audit) log of profile changes | ✅ Working |
| Optional AI provider configuration (none / Ollama / OpenAI-compatible) + "Test connection" | ✅ Working; no provider is needed |
| Error handling (friendly messages, config validation, logging) | ✅ Working |
| **Authentication** | 🟡 **Demo placeholder.** Identity picker only; real login is planned |
| **Dashboard figures and chart** | 🟡 **Demo placeholder.** Synthetic numbers, labelled "Demo data" |
| **Finance AI page** | 🟡 **Placeholder.** Shows Phase 1 scope; no features yet |
| **Sales, Inventory, Admin AI pages** | 🟡 **Placeholder.** Planned modules |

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

The first run creates `data/forqen.db` and loads demo data. To reset the demo data, stop the app, delete `data\forqen.db` and start it again.

## Development commands

| Task | Command |
|---|---|
| Run the app | `.\.venv\Scripts\python.exe -m streamlit run app.py` |
| Run all tests | `.\.venv\Scripts\python.exe -m pytest` |
| Run one test file | `.\.venv\Scripts\python.exe -m pytest tests\test_access_control.py -v` |
| Reset demo data | `Remove-Item data\forqen.db` (with the app stopped) |

## Configuration

Settings come from environment variables or a `.env` file (copy `.env.example`). Real environment variables take precedence. Invalid values stop the app with a clear message.

| Variable | Default | Purpose |
|---|---|---|
| `FORQEN_ENV` | `development` | `development`, `test` or `production` |
| `FORQEN_AUTH_MODE` | `demo` | `demo` (no login). `oidc` is planned. **`demo` is refused in production** |
| `FORQEN_DATABASE_PATH` | `data/forqen.db` | SQLite file (relative to the project folder) |
| `FORQEN_SEED_DEMO_DATA` | `true` (dev) | Load fictional businesses and users into an empty database |
| `FORQEN_LOG_LEVEL` | `INFO` | Logging verbosity |
| `FORQEN_AI_PROVIDER` | `none` | `none`, `ollama` or `openai_compatible` |
| `FORQEN_AI_MODEL` | — | Model name (required when a provider is set) |
| `FORQEN_AI_BASE_URL` | Ollama: `http://localhost:11434` | Provider endpoint |
| `FORQEN_AI_API_KEY` | — | Only for providers that need one. **Keep it in `.env`, never in code** |
| `FORQEN_AI_TIMEOUT_SECONDS` | `30` | Request timeout |

**Free local AI (optional):** install [Ollama](https://ollama.com), run `ollama pull llama3.2`, then set `FORQEN_AI_PROVIDER=ollama` and `FORQEN_AI_MODEL=llama3.2` in `.env` and restart. Use **Platform settings → Test connection** to check it.

## Demo users

| Demo user | Access |
|---|---|
| Asha Rao | Owner of Demo Traders Pvt. Ltd. and Demo Spice Kitchen |
| Ravi Menon | Accountant at Demo Traders Pvt. Ltd. (cannot edit the profile) |
| Meera Shah | Viewer at Demo Spice Kitchen (read-only) |
| Neha Gupta | Owner of Demo Textiles LLP. Nobody else can see this business |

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
│   ├── services/              # Business logic: access control, business profile, demo metrics
│   ├── ai/                    # Optional AI providers behind one interface
│   ├── modules/registry.py    # The list of modules and their status
│   └── frontend/              # Streamlit only
│       ├── main.py            # Page config, sidebar, navigation
│       ├── design/            # Design tokens, CSS, formatting, reusable components
│       └── pages/             # Dashboard, module overview, business profile, settings
├── tests/                     # pytest suite, including headless UI tests
├── docs/                      # ARCHITECTURE.md, AUTH_PLAN.md
├── assets/                    # Logo
├── .streamlit/config.toml     # Theme; binds to localhost
├── .env.example               # Configuration template (copy to .env)
├── requirements.txt           # Runtime dependencies
└── requirements-dev.txt       # + test dependencies
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the layer rules and how to add a module.

## Troubleshooting

- **"DLL load failed … An Application Control policy has blocked this file"**: Windows Smart App Control blocks some newly released compiled packages. `pandas` is pinned to 2.2.3 for this reason. Avoid upgrading compiled packages without testing that they still import.
- **Port 8501 already in use**: another Streamlit app is running. Stop it, or add `--server.port 8502` to the run command.
- **"Forqen could not start"**: a `.env` value is invalid. The message names the variable; compare it with `.env.example`.
