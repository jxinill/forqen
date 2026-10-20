# Authentication and authorisation

## Current state (Phase 4.0): real accounts, local prototype

| Aspect | Status |
|---|---|
| Authentication | **Email and password**, local accounts (`forqen/services/accounts.py`). Principals are `authenticated=True` |
| Authorisation | Per-business memberships, roles, permission checks in services, data access scoped to one business |
| Sessions | Server-side in SQLite, per browser tab (see [Sessions](#sessions)) |
| Demo mode | Removed in Phase 4.6. The app always uses real sign-in; a demo user switcher exists only inside the test suite (`forqen.config.running_tests`). |
| Network exposure | Bound to `localhost` via `.streamlit/config.toml` |

## Accounts and passwords

- Accounts are identified by email (stored lowercase) and have a display name. Forqen never sends email.
- Passwords are hashed with `hashlib.scrypt` (n = 2¹⁵, r = 8, p = 1, 64-byte key, 16-byte random salt per user, explicit `maxmem` of 64 MB). The parameters are stored with the hash (`scrypt$n$r$p$salt$hash`), so they can be raised later: a weaker stored hash is re-hashed at the next sign-in. Comparison uses `hmac.compare_digest`.
- Rules: at least 10 characters, not in the bundled common-password list (`forqen/services/security/common_passwords.txt`), not equal to the email.
- **Lockout:** 5 failed sign-ins within 15 minutes lock the account for 15 minutes. The message is the same for a wrong password, an unknown email and a locked account, and an unknown email or a locked account still costs one scrypt hash, so neither the text nor the timing reveals whether an account exists.

## Sessions

- At each sign-in a new random token is created with `secrets`. The database stores only its SHA-256 hash.
- Every page run validates the session server-side. It ends after **2 hours idle** (`FORQEN_SESSION_IDLE_MINUTES`) and after **7 days** in any case (`FORQEN_SESSION_MAX_DAYS`). Expired sessions are deleted.
- **Log out** deletes the session on the server. **Changing the password** ends the user's other sessions. A password reset ends all of that user's sessions.
- **Tab-scoped for now.** Streamlit (1.65) can read cookies but cannot set them, so the token lives only in the tab's Streamlit session state, never in the URL: a reload or a new tab needs a new sign-in. When Forqen is hosted, a reverse proxy should set it as an `HttpOnly`, `Secure`, `SameSite` cookie ([BACKLOG.md](../BACKLOG.md), Hosting, priority high).

## Businesses, members and invites

- Signing up either creates the account and its first business, with the user as **Owner**, or joins a business with an invite code.
- **Invite codes** (`FQ-XXXX-XXXX-XXXX`, about 60 random bits) are single use, expire after 7 days and are stored only as a hash. The code is shown once, with a WhatsApp-ready message. Pending invites can be listed and revoked. Using one is a single atomic update, so a code cannot be used twice.
- One account can belong to several businesses. The switcher lists only those, and "remember last business" is checked against membership.
- **Only Owners manage members** (invites, role changes, removal, password resets). Admins lost this in Phase 4.0. A business always keeps at least one Owner.
- **Password resets:** an Owner can reset any non-Owner member from **Members**. Forqen shows a one-time password once, and the member must choose a new password at the next sign-in. A locked-out Owner is reset on the server with `tools/reset_password.py --email ...`, which asks for confirmation (type `RESET`).

## Audit

- Account events go to `security_events`: signup, login success, login failure, lockout, logout, password change, password reset, invite used.
- Business events go to the per-business `audit_log`: invite created, used and revoked; role changed; member removed; password reset by an Owner.
- Passwords, tokens and invite codes are never logged or stored in either; tests check this.

## Authorisation

- **Deny by default.** A user sees a business only through a membership row.
- **Roles per business:** Owner, Admin, Accountant, Viewer. The permission map lives in `forqen/models/identity.py`.
- **Every service method** takes a `BusinessContext` and calls `require()`.
- **Every business-owned table** has `business_id` and is accessed only via `TenantScopedRepository`.

## Possible later: single sign-on

OpenID Connect through Streamlit's `st.login()` (Google, Microsoft, Keycloak) could be added beside local accounts. It would map the provider's stable subject id to the user and return the same `Principal`, so access control and services would not change.

## Before handling real customer data: checklist

- [x] Real sign-in, with demo mode off by default and refused in production
- [x] Session timeout and logout
- [x] Sign-in rate limiting per account (lockout)
- [ ] Served over HTTPS behind a reverse proxy; Streamlit not exposed directly; session in a secure cookie
- [ ] Rate limiting by IP address at the proxy, and on AI requests
- [ ] Move to PostgreSQL, with **Row-Level Security** policies on `business_id` as defence in depth
- [ ] Encrypted backups, and encryption at rest for the database volume
- [ ] Secrets in a secret manager or environment, rotated; no secrets in the repository
- [ ] Encrypt the local database and stored documents (`data/documents/`) at rest; define retention and deletion
- [ ] Data-processing agreement for any external AI provider (e.g. Google Gemini); keep name redaction on by default; prefer local models (Ollama) for financial data where possible
- [ ] Review against India's Digital Personal Data Protection Act, 2023 (consent, purpose limitation, breach notification)
- [ ] Penetration test or security review
