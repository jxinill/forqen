# Admin

The Admin section (Phase 4.3) keeps the staff directory, tasks and reminders. Code: `forqen/modules/admin`, pages in
`forqen/frontend/pages/admin`, the assistant plugin in `forqen/modules/admin/assistant_plugin.py`.

## Records

- **Staff:** name, job title, optional phone, joining date, active or inactive, and an optional link to an app member.
  Staff are the people who work in the business; most never sign in. No salary or payment data is kept.
- **Tasks:** title, optional notes, an optional assignee (a staff member or an app member, never both), optional due
  date, priority (normal or high), status (open or done, with the date and who completed it), who created it, and an
  optional link to one customer, supplier or product (read through the shared data layer).
- **Reminders:** title, due date, optional notes, and an optional repeat: weekly, monthly on a day, or yearly. Marking a
  repeating reminder done adds the next occurrence after the date just completed. Monthly reminders keep their day (the
  month's last day when it is shorter: 31 Jan, 28 Feb, 31 Mar); yearly ones keep their first date's day and month
  (29 Feb, then 28 Feb, then 29 Feb again in a leap year). Reminders appear only in ForQen: nothing is sent by
  WhatsApp, email or push notification.

Overdue means open with a due date before today. "This week" is Monday to Sunday.

## Permissions

`ADMIN_VIEW`: every role. `ADMIN_EDIT`: Owners and Admins. A member without `ADMIN_EDIT` can still mark a task assigned
to them as done (assigned to them directly, or to a staff record linked to them). Every create, edit, completion and
deletion is recorded in the activity log.

## Home and the assistant

Home shows a "Due today" panel (overdue and today's tasks and reminders, with their titles) to members with
`ADMIN_VIEW`, and Admin prompts when the business has Admin records. In the assistant, task and reminder titles and
notes never reach an AI provider: see `docs/AI_ASSISTANT.md` (Admin tools).

## Demo data

Demo Traders: 7 staff and invoice follow-ups, Diwali deliveries and supplier calls (some overdue, some done), with
monthly rent, electricity, salary day and GSTR-3B reminders. Demo Spice Kitchen: 9 staff, gas booking, deep cleaning
and menu changes, a weekly vegetable order, rent, salary on the 31st (each month's last day) and a yearly FSSAI renewal.
Demo New Shop has none. `tools/reset_demo_data.py` replaces Admin records for the demo businesses only.

## Payroll (Phase 6.4)

Payslip language (7.0): each staff member has an optional language, the business language when not set. The payslip PDF is produced in it.

`payroll.py` is pure calculation, `payroll_repository.py` the admin_* payroll tables, `payroll_service.py` the use cases, `payslip.py` the PDF and message.

- **Permissions.** PAYROLL_VIEW and PAYROLL_EDIT: Owner and Accountant. Attendance has no amounts and follows ADMIN_VIEW; ADMIN_EDIT or PAYROLL_EDIT may mark it. The activity log can be read without payroll permission, so its entries carry no amounts or reasons.
- **Proration.** A day that is not paid takes one day off the rule's month, so a fully paid month is exactly the salary under every rule. Under the 26 day rule only working days count. A pay change mid month is worked out day by day.
- **Daily wage.** Present and paid leave earn the wage, a half day half of it. Holidays and weekly offs earn nothing.
- **Unmarked days** up to today count as paid in a draft, are listed and block finalising. Later days are never unmarked. A configured weekly off is not unmarked. Staff not paid through payroll stay in attendance and tasks only.
- **Finance.** Through ports only: `services/salary_payments.py` (Finance implements it) and `services/payroll_reader.py` (Admin implements it). A payment's description never names the person. An advance's cash goes into Finance when the owner chooses, as a Salaries expense with no name, or by linking a transaction. Advance plus net pay equals gross pay.
- **AI.** Tools give totals, held back below two people. Individual figures stay in `local_rows`. `private_texts`, `private_amounts` and `totals_only_tools` block the rest, and individual amounts are removed from conversation history.
- **Samples.** `forqen/demo/payroll.py`, sample businesses only. A day's pay lost to an absence is made up by an "Extra shifts covered" addition so each month equals its transactions. The trader pays five people, with one family member not on payroll; `forqen/demo/story.py` sets its salaries and overheads, in the sample only, keeping the margin between 5% and 10%.

