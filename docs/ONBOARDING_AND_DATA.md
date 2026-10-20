# Onboarding and data control (Phase 4.4)

## First run

After **Create account**, the Owner sees one step, **Set up your business**, before anything else:

- business name, business type (Trader or wholesaler, Shop or retail, Restaurant or food, Manufacturer, Services, Other), optional city, and the month the financial year starts (April by default). Amounts are always in ₹.
- **Use AI to write explanations?** Off by default. The page says what is sent when it is on (the question and summarised, verified figures; names replaced with labels unless the Owner shares them; task and reminder text never) and that every page, figure and verified answer works without AI.

The business type only changes the order of suggested questions on Home and of the Getting started steps. It never hides a module.

Invited members never see this step; businesses that existed before Phase 4.4 count as set up.

## AI on or off, per business

`businesses.ai_enabled` (migration 12). Seeded demo businesses keep AI on; every real and sample business starts with it off.

When it is off:

- `Assistant.answer` takes the offline path before any provider call: templates and verified figures, with a note that nothing was sent;
- the document AI helpers (`ai_extract`, `ai_categorise`) refuse before reading the document;
- the Finance documents page offers no AI help.

`tests/test_onboarding_and_data.py` checks this with a provider that records every request: none are made.

The Owner changes it in **Settings**, along with name sharing (now a per-business choice, off by default) and the financial year start. Other roles see the choices read-only. Every change is in the activity log.

## Getting started

A card on Home for the Owner of a new real business. Each item ticks itself from real records, never from a click:

| Step | Done when | Opens |
|---|---|---|
| Import a bank statement or transactions | a real Finance transaction exists | Finance import |
| Import your sales | a real sales order exists | Sales import |
| Add products and stock | a real Inventory record, or a real product that tracks stock | Inventory purchases |
| Add staff or tasks | a real Admin record | Staff |
| Invite your team | another member, or a pending invite | Members |

The Owner can dismiss it. It is not shown for sample or demo businesses, or once every step is done.

Every import page offers an **Example file** with the expected columns and two or three rows marked EXAMPLE.

## Sample businesses

In normal mode, the Load demo data buttons are replaced by **Explore a sample business**, which creates a separate business:

- it is named "Sample: Traders" or "Sample: Restaurant", is owned by the user, and is filled with the synthetic demo data;
- it is marked on every page by a banner and by its name in the switcher;
- it can be deleted in one step (Settings → Your data).

`load_demo` refuses any business that is not a sample outside demo mode, so sample data never enters a real business.

The app has no demo mode (Phase 4.6): seeded demo businesses and the demo user switcher exist only inside the test suite.

## Your data (Settings → Your data)

### Export (Owner)

A ZIP file containing:

- one CSV per table that holds the business's records;
- `business.csv` and `members.csv`;
- the uploaded documents;
- a README describing each file.

Formats: money is in rupees with paise, dates are YYYY-MM-DD, and flags are yes/no. Internal keys (business id, invite code hashes, duplicate fingerprints) are left out.

Any cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading apostrophe, so spreadsheet programs treat it as text. Every export is recorded in the activity log.

### Delete a business (Owner)

The Owner confirms by typing the exact business name; a sample business is deleted in one step. Each module deletes its own records through its own repository, in one transaction. Then the shared records go: customers, products, suppliers, the activity log, invites, memberships, preferences pointing at the business, and the business row. The uploaded files go last.

A security event records the deletion by business id, with no business data. Seeded demo businesses cannot be deleted here.

### Leave a business

Any member can leave, except the last Owner.

### Delete my account

Confirmed with the password; a wrong password counts as a failed sign-in. The user, their sessions, memberships and preferences are deleted, and records they created stay without their name. A security event records it with no link to the person.

It is refused while the user is the last Owner of any business, including a business where they are the only member: hand the business over or delete it first, so no business is ever left without an Owner. Nothing sends email.

### Backups

Backup copies in `data/backups` can still contain deleted data until they are removed:

- migration backups are rotated (the newest 10 are kept);
- demo-reset backups are kept until someone deletes them.

Both delete screens and the Privacy page say so.

## Privacy page (Workspace → Privacy)

Plain words for a small business owner, built from `privacy_facts`, which reads the live configuration, so tests check that the statements match it. It covers:

- what is stored and where (one unencrypted SQLite file and a documents folder);
- when anything is sent to the AI and what is sent;
- that names are hidden by default, and task and reminder text is never sent;
- that the AI's tools are read only;
- the configured provider, and Gemini's free and paid tier difference (free tier: Google may use and people may read
  what is sent; paid tier: not used to improve Google's products);
- that nothing else leaves the computer (the Inter font is bundled since Phase 4.5);
- the owner's controls and backups;
- that Forqen is a management view, not accounting or GST compliance.
