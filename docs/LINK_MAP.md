# ForQen link map

Every page, where it is reached from, and where its links and buttons go. Checked by `tests/test_link_map.py`:
every link that names a page goes to a page the app has, no link points to `#`, and this file lists every page.
Last checked 22 November 2026 (Phase 8.3).

Addresses from before Phase 8.1 (for example `finance-forecast`, `admin-tasks`) still work: they open the page
that took their place (`forqen/frontend/pages/sections.py`, `old_addresses`).

## Before signing in

| Page | Address | Links and buttons |
|---|---|---|
| Welcome | `welcome` (the root) | Create account → `signup`; Log in → `login`; language picker (stays on the page) |
| Log in | `login` | Log in (signs in, opens Home); Sign in with Google (when set up); Forgot your password? → `forgot-password`; Create one → `signup`; Join your team → `signup?join=1` |
| Sign up | `signup` | Create account (signs in, opens business setup); Log in → `login` |
| About | `about` | Top bar and footer (below); Try ForQen free, Explore a sample business, Create a free account, Open a sample business → `signup`; Contact us → `contact` |
| Help | `help` | Top bar and footer; Contact us → `contact` |
| Contact | `contact` | Top bar and footer; Copy email (copies the address); Open in your email app (`mailto:contact.jainilm@gmail.com`); Connect on LinkedIn (new tab, `rel="noopener noreferrer"`); Forgot your password → `forgot-password`; Export or delete your data → `settings-data` when signed in, else `login`; Help centre → `help`; Privacy and terms → `legal` |
| Legal | `legal`, `legal?doc=terms`, `privacy`, `aup`, `ai`, `opensource`, `contact` | Top bar and footer; each card's links → its document; All legal pages → `legal`; On this page → the section on the same page |
| Forgot password | `forgot-password` | Send reset link (only when an email service is set up); Log in → `login`; Create an account → `signup` |
| Reset password | `reset-password` (with `?token=…`) | Update password; Log in → `login`; Send a new link → `forgot-password`; Create an account → `signup` |
| Page not found | any unknown address | Go to Home → `welcome` |

**Top bar** on About, Help, Contact and Legal: the ForQen logo; About → `about`; Help → `help`; Contact →
`contact`; Log in → `login` (signed in: Back to ForQen → `home`). The current page is marked.
**Footer**: About, Help, Contact, Privacy → `legal?doc=privacy`, Terms → `legal?doc=terms`, Open source notices →
`legal?doc=opensource`, Log in → `login` (not shown when signed in).

## Signed in

| Page | Address | Reached from |
|---|---|---|
| Home | `home` | sidebar, phone bottom bar, Back to ForQen, error pages |
| Assistant | `assistant` | sidebar, phone bottom bar, Home's Assistant card (a question opens it), Settings → Help and contact → Ask |
| To do | `todo`, `todo-reminders` | sidebar, phone bottom bar, Home's Due today → Tasks |
| Money | `money`, `money-forecast`, `money-bank`, `money-insights`, `money-metrics`, `money-ca` | sidebar, section tabs, "+ New" → Expense (`money-bank`), Home's cash card |
| Payments | `payments`, `payments-pay`, `payments-documents` | sidebar, section tabs, "+ New" (invoice, quotation, bill, payment received), Home's preview rows |
| Sales | `sales`, `sales-orders`, `sales-customers` | sidebar, section tabs, "+ New" → Customer |
| Products and stock | `stock`, `stock-purchases`, `stock-counts`, `stock-prices`, `stock-expiry`, `stock-item` | sidebar, section tabs, "+ New" (product, purchase), an item's row → `stock-item` |
| Team | `team`, `team-attendance`, `team-payroll` | sidebar, section tabs |
| Add data | `add-data` and its imports (`add-data-bank`, `add-data-tally`, `add-data-photo`, `add-data-sales`, `add-data-transactions`, `add-data-purchases`, `add-data-bills`, `add-data-counts`) | sidebar, Home's Getting started, empty pages' buttons |
| Alerts | the bell (a panel, no page of its own) | bell beside the logo; the old `alerts` address opens Home with the panel open |
| About, Help, Contact, Legal, Forgot password | the same addresses as above | Settings → ForQen, the footer of those pages |

**Sidebar**: the logo and the bell; the business switcher; Home, Assistant, To do, Money, Payments, Sales,
Products and stock, Team, Add data; Settings → `settings`; the person (photo or initials, name, ⋯ menu with Log out)
and the fold button.

## Settings (its own screen)

The sidebar becomes Settings' own list while a Settings page is open; **Back to ForQen** → `home`.

| Group | Page | Address | Who sees it |
|---|---|---|---|
| Your account | Account | `settings` | everyone signed in |
| | Password and security | `settings-security` | everyone signed in |
| | Preferences | `settings-preferences` | everyone |
| Business | Business profile | `settings-business` | everyone (owners and admins edit; owners edit logo, address, tax and bank) |
| | Members and roles | `settings-members` | owners |
| | Invoices and payments | `settings-invoices` | owners |
| | Payroll | `settings-payroll` | owners and accountants (owners change) |
| | Alerts | `settings-alerts` | everyone |
| Assistant | Assistant and AI | `settings-ai` | everyone (owners change) |
| Data and privacy | Your data | `settings-data` | everyone (owners export and delete) |
| | Privacy | `settings-privacy` | everyone |
| ForQen | Help and contact | `settings-help` | everyone: Help centre → `help`, Contact us → `contact`, Ask → `assistant` |
| | About ForQen | `settings-about` | everyone: About ForQen → `about` |
| | Terms and legal | `settings-legal` | everyone: each document → `legal?doc=…` |

Inside Settings: Account → Change password → `settings-security`; How you sign in → Change → `settings-security`;
Password and security → Forgot your password? → `forgot-password`; the Assistant's "AI and privacy settings" →
`settings-ai`.

## Error pages

Page not found and Something went wrong both offer **Go to Home** (`home` when signed in, `welcome` before), and
Try again where a retry can help (`forqen/frontend/pages/error_page.py`).
