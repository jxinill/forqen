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
  (29 Feb, then 28 Feb, then 29 Feb again in a leap year). Reminders appear only in Forqen: nothing is sent by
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
