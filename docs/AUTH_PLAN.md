# Authentication and authorisation plan

## Current state (Phase 0): NOT production-secure

| Aspect | Status |
|---|---|
| Authentication | **None.** `DemoAuthProvider` lets anyone pick a demo user. Principals are marked `authenticated=False` |
| Authorisation | **Implemented.** Per-business memberships, roles, permission checks in services, and data access scoped to one business |
| Network exposure | Bound to `localhost` via `.streamlit/config.toml` |
| Production guard | `FORQEN_ENV=production` with `FORQEN_AUTH_MODE=demo` refuses to start |
| Data | Synthetic only |

Because there is no authentication, the authorisation rules can be bypassed by switching the demo user. They are real and tested, but they only protect data once identity is verified.

## Target design

### Authentication (planned: `FORQEN_AUTH_MODE=oidc`)

- Use **OpenID Connect** through Streamlit's built-in `st.login()` / `st.user` (Streamlit ≥ 1.42; needs the free `Authlib` package).
- Identity provider options at no or low cost:
  - Google or Microsoft accounts (free)
  - Auth0 or Clerk free tiers
  - Self-hosted **Keycloak** (open source)
- Store OIDC client secrets in `.streamlit/secrets.toml` (git-ignored), never in code.
- Map the provider's stable subject id (`sub`) to `users.auth_subject`, a new migration with a unique index. Do not rely on email alone.
- `OIDCAuthProvider.current_principal()` returns the same `Principal` type with `authenticated=True`. Access control and services do not change.

### Authorisation (already in place, to be extended)

- **Deny by default.** A user sees a business only through a membership row.
- **Roles per business:** Owner, Admin, Accountant, Viewer. The permission map lives in `forqen/models/identity.py`. Revisit it when Finance AI defines its actions (e.g. approving invoices).
- **Every service method** takes a `BusinessContext` and calls `require()`.
- **Every business-owned table** has `business_id` and is accessed only via `TenantScopedRepository`.
- Add next:
  - invitations with expiry
  - Owner-only member and role management, with the last Owner protected
  - an audit entry for every permission change

### Before handling real customer data: checklist

- [ ] OIDC login implemented and demo mode disabled
- [ ] Served over HTTPS behind a reverse proxy; Streamlit not exposed directly
- [ ] Move to PostgreSQL, with **Row-Level Security** policies on `business_id` as defence in depth
- [ ] Encrypted backups, and encryption at rest for the database volume
- [ ] Secrets in a secret manager or environment, rotated; no secrets in the repository
- [ ] Session timeout and logout
- [ ] Rate limiting on login and AI endpoints
- [ ] Data Processing terms for any external AI provider. Prefer local models (Ollama) for financial data where possible
- [ ] Review against India's Digital Personal Data Protection Act, 2023 (consent, purpose limitation, breach notification)
- [ ] Penetration test or security review
- [ ] Encrypt the local database and stored documents (`data/documents/`) at rest; define retention and deletion
- [ ] Data-processing agreement for any external AI provider (e.g. Google Gemini); keep name redaction on by default
