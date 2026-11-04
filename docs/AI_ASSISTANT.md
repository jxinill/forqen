# Forqen AI Assistant

The **Home** page is a chat with an assistant that answers questions from your own verified records.

## How an answer is produced

1. **You ask** a question, for example "Why did my net profit decrease?"
2. **Planning.** The AI model chooses from Forqen's **read-only tools** (below). Without AI, a built-in rule-based router chooses instead.
3. **Retrieval and calculation.** Each tool reads only what it needs and calculates with the same Python functions as the dashboard: `FinanceService.overview`, the calculations module, the insights rules, unusual-transaction detection and the Metrics Center engine. A net profit discussed by the AI is therefore the same number the Finance overview shows.
4. **Explanation.** Only the tools' results go to the model: summarised figures with their period, source and calculation. The model must use only those figures, copy each one exactly as written (never rounding it or converting it to lakh or crore), say what is missing, and separate facts, interpretation and suggestions.
5. **Grounding check.** Every amount or percentage in the AI's answer is compared with the exact values behind the verified results (the typed amounts and the exact percentages and ratios, never their rounded display text). A figure passes only if the exact value, rounded half up to the precision the figure is written in, equals it: "₹9.86 lakh" and "₹9.9 lakh" pass for ₹9,85,875, "₹9.8 lakh" and "₹9,87,654" do not; "16.3%" passes for 16.25%. If any does not match, the AI's answer is **not shown**: the user sees the verified figures, labelled "AI answer could not be verified · verified figures shown". The rejected AI text appears only in the answer details, in a section marked "Rejected AI answer (not verified, not used)", for checking the problem.
6. **Display.** Each answer is labelled ("AI-written · Google Gemini" with "Figures checked against your records", "Verified figures · no AI", "AI unavailable", or "AI answer could not be verified"). **Verified data used** lists every figure with its period, source and calculation.

The model never runs SQL or code, cannot change records and cannot make payments.

## Template answers and tool preselection (Phase 3.2)

- **Template answers.** About 16 common questions (every Home suggested prompt among them) are answered by Forqen itself,
  without AI, from fixed tool calls: performance, revenue and expenses, profit, top expenses, why expenses went up,
  receivables, unusual transactions, monthly trend, data coverage, sales summary, best products, top customers, channels,
  busiest days, lapsed customers, and sales booked vs revenue received. Each module declares its own intents in its
  manifest (`intents`: phrasings, tools, how to write the answer); the core (`forqen/assistant/core/templates.py`) only
  decides, conservatively, whether a question is one of them. The whole question must match a phrasing once polite
  words and one clear period ("last month", "this financial year") are taken out; comparisons, "why" (except where the
  template explains changes), conditions ("only", "except"), names, other dates and follow-ups go to the AI instead.
- **What a template answer says.** Its first sentence names the period ("In September 2026, ..."). A question with no
  period covers the reporting period selected on Home (elsewhere the last complete month). Figures are inserted only
  exactly as the tools display them, and the answer still goes through the grounding check; a template that fails it is
  not shown. Real customer names are used, because nothing is sent anywhere. The label is "Verified answer · written by
  Forqen from your records", never "AI-written". Templates also answer when AI is not configured.
- **Names in the conversation history.** When an earlier answer (a template answer shows real names) is sent to an AI
  provider as history, customer and supplier names in it are replaced with the same labels the tool results of that
  request use, and the leak check scans the history as well as the tool results. History that cannot be checked is
  withheld.
- **Tool preselection.** For other questions each module's declared `topics` are scored (`forqen/assistant/core/scoring.py`).
  When a question is clearly about one module, the planner is offered only that module's tools (plus bridge tools when
  two modules score); when scoring is unsure, it gets every tool, so a question can never become unanswerable. The same
  scoring keeps no-AI routing to the relevant modules.
- **Weeks and named months (Phase 4.2).** An intent may opt in (`Intent.extra_periods`) to "this week" / "last week"
  (Monday to Sunday) and "in <month>" (the most recent month of that name that has started; the current month is month
  to date and the answer says it is still in progress). They resolve to fixed dates (`forqen/assistant/core/periods.py`)
  passed to the tools as a custom period, and the answer's first words state them ("Last week (28 September to 4
  October 2026)", "In September 2026"). Anything more ("in September 2026", "last year", a range, "before Diwali") is
  not matched. They are not `PeriodName` values, so the tools' period lists are unchanged.
- **A template may decline.** Its `render` may return nothing when its results do not fit the question (the loss
  template below when stock did not rise); the question then takes the normal path.
- **Which modules a prompt describes.** A module's description and planner rules are in the planner prompt when its
  tools are offered, and its answer rules in the answer prompt when its tools' results are in the answer
  (`ModuleManifest.in_every_prompt=False`, the default). Finance, Sales and their bridge keep `in_every_prompt=True`,
  so their prompts are exactly as before Inventory was added.

## How modules plug in

The assistant is split into a module-agnostic **core** and **plugins**:

- `forqen/assistant/core/` holds the planner, the rule-based router, the summariser, the grounding check, period handling and the privacy checks. It never imports or names a module (an architecture test enforces this).
- Each module describes itself in a `ModuleManifest`: an id, a short description for the planner, its status (`available` or `coming_soon`), its read-only `ToolSpec`s, its routing rules, and the module-specific wording for the prompts.
- `forqen/assistant/plugins.py` → `build_registry()` is the one explicit list of plugins. Finance AI (`forqen/modules/finance/assistant_plugin.py`) is the first.
- The `ToolRegistry` checks every manifest centrally. Tool names are namespaced (`finance.get_receivables`) and unique, every tool must be explicitly read-only, coming-soon modules are never offered, and each tool is offered and run only if the user's role has its `required_permission`.
- AI providers see `finance__get_receivables` (some providers do not allow dots in function names). `wire_name()` maps one way and `ToolRegistry.resolve()` maps back.
- Tool results carry each figure as display text plus a typed `amount` (integer paise or `Decimal`, never a float), with the period, source and calculation it came from. Every percentage and ratio is computed as an exact `Decimal` and shown through `format_percent` / `format_number` in `forqen/models/money.py`, which round half up; float formatting and `round()` are not allowed anywhere else (an architecture test enforces this).

To add a module to the assistant: write its manifest and tools in the module's package, then add one `registry.register(...)` line to `build_registry()`. No core change is needed (`tests/assistant/test_plugin_system.py` proves this with a test-only second module).

## Tools

Finance AI tools (all prefixed `finance.`):

| Tool | What it returns |
|---|---|
| `get_financial_summary` | Revenue, expenses, net profit, margin, and amounts excluded from profit, for a period |
| `compare_periods` | Revenue, expenses, profit and the categories that changed most, between `period_a` (default: last month) and `period_b` (default: the period just before) |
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
| `get_billing_status` | Invoices issued in a period: invoiced, paid within the period, still unpaid; money received for earlier invoices; refunds |

Periods: this month (in progress), last month, last 3 or 6 complete months, this or last financial year (1 April – 31 March), all dates, or custom dates.

**A tool uses exactly the period it is asked for, or refuses.** A missing or unknown period, dates given with a named period that are not exactly that period's own dates (a planner restating `last_3_months` as 1 July – 30 September is accepted; any other date is refused), or a period argument the tool does not take (for example a period for the as-of-today receivables) is refused with a clear message; the tool is not run, and no figures for all dates or another period are shown in its place. Compare tools take `period_a` and `period_b`; `period_b=previous_period` (the default) is the same number of calendar months just before `period_a` (Jul–Sep → Apr–Jun), or the same number of days for a part month. All dates cannot be compared. `tests/assistant/test_tool_periods.py` runs every tool with every period value the planner can produce.

## Sales tools

All prefixed `sales.`, all read-only and requiring Sales view access. Every figure is **Sales booked** (completed orders placed), never money received; cancelled orders are excluded and each result says so.

| Tool | What it returns |
|---|---|
| `get_sales_summary` | Sales booked, orders, average order value; change vs the previous period of the same length only when that period has orders |
| `get_sales_trend` | Sales booked by day (latest 31 days), week (latest 16) or month |
| `get_top_products` | Best sellers by value or quantity; orders imported as totals only are left out, with a note |
| `get_top_customers` | Named customers (labels unless you share names) plus a line for sales with no named customer; no ranking when fewer than 3 named customers or under 20% of Sales booked |
| `get_sales_by_channel` | Counter, phone, WhatsApp, delivery platform, B2B |
| `get_sales_by_weekday` | Each weekday's total and average, busiest day, weekend share |
| `get_lapsed_customers` | Customers with at least 3 orders 365–61 days ago and none in the last 60 days (rule fixed in code, returned with the result) |
| `compare_periods` | `period_a` against `period_b` (default: the period just before), overall and by product and named customer |
| `get_product_performance` | One product: Sales booked, quantity, monthly trend, channels (exact name; similar names offered, never guessed) |

## Comparing figures across modules

The core compares figures from different tools only when they have the **same unit, the same period dates and the same business**: difference, percentage difference and ratio, each naming its two source figures. The model can ask for a comparison (`core.compare_figures`), and comparison questions ("higher than", "vs", ...) compare the main figures of different modules automatically. "All dates" is never compared, because each module's records cover different dates. These derived figures are part of the verified data; any other number in an answer still fails the grounding check.

## Why Sales booked differs from revenue received

`insights.explain_booked_vs_received` is a **bridge**: it owns no data and uses no module code. It asks the Sales and Finance tools for their figures through the core (same business, same permission checks, same customer labels) and explains the gap: invoices still unpaid, refunds to customers, payments for invoices issued earlier, and the part **not explained** by these, always shown to the paisa. It needs both Finance and Sales view access, and says it cannot explain the gap (with no figures) if anything it needs is missing.

## Inventory tools (Phase 4.2)

`forqen/modules/inventory/assistant_plugin.py`; all read-only, require `INVENTORY_VIEW`, and return exact Decimal
quantities and integer paise with their source and calculation. Supplier names go through the redactor and the leak
check; product names are not redacted.

| Tool | Parameters | Returns |
|---|---|---|
| `inventory.get_stock_summary` | `as_of` (optional, YYYY-MM-DD) | Stock value at cost (weighted average purchase cost), products tracked, low, never counted, cost unknown, dead stock value, date stock records begin. With `as_of`, stock as it was at the end of that day (movements and costs up to it). |
| `inventory.get_low_stock` | | At or below the reorder level: expected stock, reorder level, days of stock left (estimate). No reorder quantities. |
| `inventory.get_slow_moving` | | Sold and tracked, with stock, no sales in the configured window (60 days), with value. |
| `inventory.get_product_stock` | `product` | One product: expected stock, last count, average cost, value, days left, last 10 movements. |
| `inventory.get_count_variances` | `period` | Counted minus expected for sold and tracked products, with value at cost. |
| `inventory.get_usage` | `period` | "Used between counts" for stock items that are not sold, with value at cost. |
| `inventory.get_purchases_summary` | `period` | Total purchased (Inventory purchase records), by product and by supplier. |

Every result states its limits: no reorder levels set, products never counted, products with unknown cost left out of
values, expected stock below zero ("check with a count"), and businesses whose sold items do not track stock (usage is
shown instead; Forqen has no recipes). Days of stock left is the only estimate; nothing forecasts demand or suggests
reorder quantities. Templates answer "What is running low?" / "What should I reorder?", "What isn't selling?" / "Do I
have dead stock?", "What is my stock worth?", "How much did I buy last month?", "What did we use most this week?" and
"Is any stock missing?". "How much did I spend on stock purchases?" is deliberately not a template: "spend" is Finance's
word, so scoring offers Finance and Inventory tools together.

## How much of a loss is still held as stock (Phase 4.2)

`profitstock.explain_loss_with_stock` (`forqen/assistant/bridges/finance_inventory.py`) needs `FINANCE_VIEW` and
`INVENTORY_VIEW` and calls only `finance.get_financial_summary`, `inventory.get_purchases_summary` and
`inventory.get_stock_summary` (twice: as of the end of the day before the period and as of its last day) through the
core invoker. For a period with a net loss it shows the loss, stock purchases (Inventory purchase records), stock value
at cost at the start and the end, the change, and **not explained = loss − change in stock value**, always shown and
computed. It is a management view of how much of the spending is still held as stock, not an accounting adjustment:
the answer says so and never calls anything an adjusted profit. Purchases recorded in Inventory can differ from payments
in Finance (credit, timing); that difference is part of what is not explained. It refuses, with no figures, when there
was no loss, for all dates, when stock records begin after the period starts, or when either module has no records.
The template "Why did I make a loss (in September / last month)?" uses it only when there was a loss and stock value
rose; otherwise it declines and the question takes the normal path.

## Admin tools (Phase 4.3)

`forqen/modules/admin/assistant_plugin.py`; read-only, `ADMIN_VIEW`: `admin.get_tasks_summary` (open, overdue, due today,
due from today to Sunday, high priority, done in the last 7 days, assigned to the person asking, open tasks by
assignee), `admin.get_overdue_tasks` (oldest first), `admin.get_upcoming_reminders` (`days`, 0 to 90, default 14) and
`admin.get_staff_summary`.

**Free text is never sent to an AI provider.** Task titles, task notes and reminder titles and notes are what the user
wrote. Tools put them only in `ToolResult.local_rows`, which is not part of what a model receives; template answers
(run locally) read them and may show full titles and real names. The module declares them as `private_texts`: the core
replaces them in conversation history ("[private text not shared]") and withholds any request whose history or tool
payload would still contain one, failing closed when they cannot be read. Staff and member names go through the
redactor and the leak check. Templates: "What is due today?", "What tasks are overdue?", "What do I need to do this
week?", "Which reminders are coming up?", "Who has the most open tasks?". "Today" is an opt-in period like weeks and
months, and `Intent.extra_period_required` keeps "What is due?" from matching "What is due today?".

## When the AI provider has trouble

`forqen/ai/resilience.py` wraps the configured provider (the app builds it in `forqen/app_factory.py`):

- **Retries.** HTTP 429, 500, 503 and 504 and timeouts are retried, up to 3 attempts in all, waiting 1 s then 2 s
  (exponential backoff with jitter). When the provider says how long to wait (a Retry-After header, or Gemini's
  RetryInfo), that wait is used. Other errors (a rejected key, a bad request) are not retried.
- **Time budget.** Each question gets 20 s in all (`FORQEN_AI_TIME_BUDGET_SECONDS`). Requests are cut to what is left,
  and no retry starts that could not finish in time. When the budget runs out the Home page shows verified figures
  with the usual "AI unavailable" label. The budget is a hard wall-clock limit: each call runs in a worker thread that
  is abandoned when the budget ends, because the SDK's own timeout is httpx's, which applies to each phase of a request
  (connect, write, each read) and not to the whole request, so a stalled or trickling connection could run far past
  it (one eval question once took 266 s against a 60 s budget). An abandoned call's late result is discarded, it never
  touches the question's record or the circuit breaker, and while 4 abandoned calls are still running no new call is
  started (verified figures straight away).
- **Fallback model.** If `FORQEN_AI_FALLBACK_MODEL` is set and the main model still fails after its retries (a
  temporary error, or the model is not found), the fallback model is tried once, within the same budget. Its answer
  goes through exactly the same privacy redaction, leak check and grounding check. The answer keeps the usual labels
  ("AI-written · ...", "Figures checked against your records"), naming the model that wrote it, and its details say
  that the fallback model wrote it; the "Sent to" note lists every model the question was sent to.
- **Gemini's minimum deadline.** The SDK sends each request's timeout to the API as its deadline (`X-Server-Timeout`,
  whole seconds; the SDK's `HttpOptions.timeout` is in milliseconds). Gemini rejects a deadline under 10 s with HTTP 400
  INVALID_ARGUMENT, so a request is never sent with less: when under 10 s of the budget is left (for example after a
  slow plan step), the question goes straight to verified figures. Diagnosed on 14 Oct 2026.
- **Errors you can diagnose.** The provider's code and message (for example `HTTP 400 INVALID_ARGUMENT: Manually set
  deadline 5s is too short...`) are written to the server log and shown in the answer details when the AI could not
  answer. They are made safe first (`forqen/ai/secrets.py`): the API key, `key=` parameters and quoted values (which
  could echo a question, a figure or a name) are removed. Every log handler also removes the API key from every log
  line, whichever library wrote it.
- **Circuit breaker.** After 3 failed questions in a row (`FORQEN_AI_BREAKER_FAILURES`), AI calls are skipped for
  2 minutes (`FORQEN_AI_BREAKER_COOLDOWN_SECONDS`) and questions go straight to verified figures. The first question
  after the pause tries the AI again; if it fails, the pause starts again.

## Checking the assistant against the real AI (on demand)

`tools/eval_assistant.py` asks 50 fixed questions (10 Finance, 10 Sales, 6 Inventory, 5 Admin, 7 across modules, and 12 in Hindi, Gujarati and mixed language, which `--languages` runs alone) on freshly generated demo data in a temporary database, and records the tools chosen and whether they match, the grounding result, the answer label, the latency and which model answered. It uses the app's provider, so the same retries, time budget and fallback model apply; `--model NAME` runs it against one model with no fallback, `--time-budget SECONDS` sets the budget per question (default 60 s for evals, so slow but working models are measured; the app keeps 20 s), and the summary counts provider errors by type. The planning request is about 5,600 tokens, about 95% of it the tool definitions. It waits between questions, records a failed question and goes on, stops cleanly after 3 failed questions in a row, never runs inside the test suite, and saves results to `logs/eval-*.json`.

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

## Template questions naming one thing

`Intent.subject_phrasings` match the whole lower-cased question with a `(?P<subject>...)` group ("who is cheapest for
<product>"), keeping digits and dots ("1.5 sq mm") that would stop an ordinary template. The subject reaches the tool as
`subject`: the tool accepts only an exact name, and the render declines otherwise, so the question takes the normal path.

