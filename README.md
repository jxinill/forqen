# ForQen

Live demo: https://forqen.streamlit.app

A business assistant for Indian small and medium sized businesses. Owners import their bank statements, sales, purchases and stock counts, see verified figures for Finance, Sales, Inventory and Admin, and ask questions in plain English. Every answer is built from the business's own records.

I built ForQen on my own as a side project and tested it with 25 to 30 small business owners and startup founders, who found it useful.

## Try it

1. Open the live demo above.
2. Choose Explore a sample business. It is a separate business filled with synthetic records, so you can look at every page without entering anything. You can delete it in one step.
3. Please do not enter real financial data in the public demo. The demo can be reset at any time.

## What it does

* **Finance:** import bank statements and see money in and out, what is due today, and what needs attention.
* **Sales:** overview, orders and customers.
* **Products and stock:** all items, purchases, counts and adjustments, supplier prices and expiry.
* **Admin:** members, roles and business settings. Owners invite their team with an invite code.
* **Assistant:** ask questions about your business in plain English. You can also ask in Hindi or Gujarati. Answers come with a Show the numbers option, so you can see exactly where each figure comes from.
* **Alerts:** a slide out panel from the bell icon, with unread counts and a Mark as read option for each alert.
* **Your data, your control:** owners can export everything or delete it.

## Principles

* **Verified figures first.** Every figure is calculated by ForQen from the business's records. AI only writes explanations, and an AI answer is shown only if every figure in it matches the records.
* **AI is optional and off by default.** With AI off, nothing is ever sent to an AI service, and every page and verified answer still works. With AI on, only summarised figures are sent. Names are hidden unless the Owner shares them, and task and reminder text is never sent. The AI can only read records, never change them.
* **Each business's data is its own.** Records are separated by business and role. Owners can export everything or delete it.
* **No invented numbers.** Empty means empty. Sample data is always labelled and kept in a separate business.

## Built with

Python and Streamlit, with Google Gemini for the optional AI explanations. Developed with Claude Code and deployed on Streamlit Community Cloud.

## Run it on your own computer (Windows, PowerShell)

You need Python 3.12 or newer and Git.

git clone https://github.com/jxinill/forqen.git
cd forqen
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item .env.example .env

Optional AI: set GEMINI_API_KEY in .env (see .env.example). Without a key, ForQen works fully, without AI explanations.

Start the app:

.\.venv\Scripts\python.exe -m streamlit run app.py

Open http://localhost:8501. Choose Create account, enter your name, email, a password and your business name, then finish Set up your business (type, city, financial year start, and whether to use AI). To look around first, use Explore a sample business.

Invite your team from Members (Owners only). Each person signs up with their invite code.

## What is next

Tester feedback asked for a detailed performance report at the end of each month. That is the next feature planned.

## About

Built by Jainil Majmundar, BSc Management student at ISCTE Business School, Lisbon.

LinkedIn: https://www.linkedin.com/in/jainilmajmundar
Email: contact.jainilm@gmail.com

Copyright 2026 Jainil Majmundar. All rights reserved. Viewing for evaluation is welcome. Copying or reuse needs written permission.
