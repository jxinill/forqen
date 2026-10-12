# Forqen AI Assistant

The **Home** page is a chat with an assistant that answers questions from your own verified records.

## How an answer is produced

1. **You ask** a question, for example "Why did my net profit decrease?"
2. **Planning.** The AI model chooses from Forqen's **read-only tools** (below). Without AI, a built-in rule-based router chooses instead.
3. **Retrieval and calculation.** Each tool reads only what it needs and calculates with the same Python functions as the dashboard: `FinanceService.overview`, the calculations module, the insights rules, unusual-transaction detection and the Metrics Center engine. A net profit discussed by the AI is therefore the same number the Finance overview shows.
4. **Explanation.** Only the tools' results go to the model: summarised figures with their period, source and calculation. The model must use only those figures, say what is missing, and separate facts, interpretation and suggestions.
5. **Grounding check.** Every amount or percentage in the AI's answer is compared with the verified results. Anything that doesn't match is shown in a warning above the answer.
6. **Display.** Each answer is labelled ("AI-written · Google Gemini", "Verified figures · no AI", or "AI unavailable"). **Verified data used** lists every figure with its period, source and calculation.

The model never runs SQL or code, cannot change records and cannot make payments.

## How modules plug in

The assistant is split into a module-agnostic **core** and **plugins**:

- `forqen/assistant/core/` holds the planner, the rule-based router, the summariser, the grounding check, period handling and the privacy checks. It never imports or names a module (an architecture test enforces this).
- Each module describes itself in a `ModuleManifest`: an id, a short description for the planner, its status (`available` or `coming_soon`), its read-only `ToolSpec`s, its routing rules, and the module-specific wording for the prompts.
- `forqen/assistant/plugins.py` → `build_registry()` is the one explicit list of plugins. Finance AI (`forqen/modules/finance/assistant_plugin.py`) is the first.
- The `ToolRegistry` checks every manifest centrally. Tool names are namespaced (`finance.get_receivables`) and unique, every tool must be explicitly read-only, coming-soon modules are never offered, and each tool is offered and run only if the user's role has its `required_permission`.
- AI providers see `finance__get_receivables` (some providers do not allow dots in function names). `wire_name()` maps one way and `ToolRegistry.resolve()` maps back.
- Tool results carry each figure as display text plus a typed `amount` (integer paise or `Decimal`, never a float), with the period, source and calculation it came from.

To add a module to the assistant: write its manifest and tools in the module's package, then add one `registry.register(...)` line to `build_registry()`. No core change is needed (`tests/assistant/test_plugin_system.py` proves this with a test-only second module).

## Tools

Finance AI tools (all prefixed `finance.`):

| Tool | What it returns |
|---|---|
| `get_financial_summary` | Revenue, expenses, net profit, margin, and amounts excluded from profit, for a period |
| `compare_periods` | The two latest complete months: revenue, expenses, profit, and the categories that changed most |
| `get_expense_breakdown` | Expenses by category |
| `get_revenue_breakdown` | Revenue by category and top customers (names hidden by default) |
| `get_monthly_trend` | Month-by-month figures |
| `get_receivables` | Outstanding and overdue invoices as of today |
| `find_unusual_transactions` | Rule-based anomalies |
| `get_advertising_performance` | Ad spend from your records. ROAS, CPC and similar are only calculated from platform figures you state |
| `calculate_metric` | Any Metrics Center metric, from values you state |
| `get_financial_insights` | Rule-based observations |
| `get_data_coverage` | Date range, record counts and unclassified bank movements |
| `get_reported_statements` | Totals from uploaded P&L documents, labelled *as reported, not reconciled* |

Periods: this month (in progress), last month, last 3 or 6 complete months, this or last financial year (1 April – 31 March), all dates, or custom dates.

## Configuring Gemini

1. Get an API key from Google AI Studio.
2. Copy `.env.example` to `.env` and set `GEMINI_API_KEY=...`.
3. Optionally set `FORQEN_AI_MODEL`. The default is `gemini-3.8-flash`, Google's current stable Flash model; pin a specific model in production.
4. Restart Forqen, then use **Settings → Test connection**.

Without a key, Forqen shows "AI not configured" and answers with verified figures only, never with simulated AI text. Gemini usage is billed or rate-limited by Google according to your plan. Rate-limit, quota, invalid-key, model-not-found, timeout and empty-answer errors are each shown as a clear message, and the answer falls back to verified figures.

The SDK is called through `forqen/ai/providers.py` (`GeminiProvider`). The same interface supports Ollama (runs locally) and OpenAI-compatible servers, so the provider can be changed without touching the assistant.

## Privacy

- Sent to the provider: your question, recent conversation turns, and **summarised** tool results.
- Not sent: individual transactions, descriptions, or the database. Customer and supplier names are replaced with labels ("Customer A") unless you turn on **AI settings → Share names**, or set `FORQEN_AI_SHARE_NAMES=true`.
- **Fail-closed name check.** While name sharing is off, the core scans the summarised results for the business's customer and supplier names (each plugin lists them) before anything is sent to the AI. If one is found, nothing is sent: the answer shows the verified figures labelled "no AI", and a warning is logged naming the tool responsible, never the customer. If the names cannot be read, the check also blocks.
- Document text is sent only when you ask for AI help on a document and tick the consent box.
- API keys are read from the environment and are never shown or logged. Logs record only the provider, model and number of tools.

## Limitations

- Conversations are kept for the browser session only, not saved.
- The grounding check matches numbers, not meaning. A correct number in a wrong sentence is not caught, so read the "Verified data used" section for anything important.
- Answers depend on how well your records are classified. Unclassified bank movements are excluded from profit until you classify them.
