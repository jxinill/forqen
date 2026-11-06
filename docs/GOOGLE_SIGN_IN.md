# Sign in with Google

ForQen can offer **Continue with Google** on Log in and Sign up. It is off until you add three settings to `.env`;
without them the button does not appear at all. These steps are for you to do in your own Google account: ForQen never
creates anything in Google for you.

## What ForQen asks Google for

- Only the person's **name** and **email address**, and whether Google has **verified** that email
  (scopes `openid email profile`; "profile" is what carries the name).
- ForQen keeps the Google account's id ("subject") and email, to recognise the person next time. It does not keep
  Google's access token or ID token: they are checked and dropped at once, and never written to the log.
- A Google email that is not verified is refused.
- A verified email that already has a ForQen account is linked only after the person enters their ForQen password once.
- A new email gets a new ForQen account and a new business, which the person sets up first (name, type, financial year).

The Privacy page says the same in plain words.

## 1. Create a Google Cloud project

1. Open <https://console.cloud.google.com/> and sign in with the Google account that should own the setting.
2. At the top, open the project picker and choose **New project**. Name it, for example, `ForQen sign-in`, and create it.
3. Make sure the new project is selected in the project picker.

## 2. Set up the consent screen (Google Auth Platform)

1. In the menu, open **Google Auth Platform** (older consoles: **APIs & Services → OAuth consent screen**).
2. Choose **Get started** and fill in:
   - **App name**: `ForQen`
   - **User support email**: your email
   - **Audience**: **External** (anyone with a Google account can sign in; ForQen still decides who sees which business)
   - **Contact information**: your email
3. Under **Data access** (or **Scopes**), add only these three: `openid`, `.../auth/userinfo.email`,
   `.../auth/userinfo.profile`. Add nothing else.
4. While the app is in **Testing**, only the people listed under **Test users** can sign in: add your own Google
   address and anyone else who will test. Publish the app (**Publish app**) when you host ForQen for real; Google may
   ask for verification of the app name and logo, which is not needed for these basic scopes in most cases.

## 3. Create the OAuth client for testing on this computer

1. In **Google Auth Platform → Clients** (older consoles: **APIs & Services → Credentials → Create credentials →
   OAuth client ID**), choose **Create client**.
2. **Application type**: **Web application**. Name: `ForQen on this computer`.
3. **Authorised JavaScript origins**: leave empty.
4. **Authorised redirect URIs**: add exactly the address ForQen runs at, with the trailing slash:
   `http://localhost:8501/`
5. Create it. Google shows the **Client ID** and **Client secret**. Copy both now (you can also download them as JSON).

## 4. Add the settings to `.env`

Add these lines to `.env` in the ForQen folder (they are in `.env.example` with empty values):

```
FORQEN_GOOGLE_CLIENT_ID=paste the client id here
FORQEN_GOOGLE_CLIENT_SECRET=paste the client secret here
FORQEN_GOOGLE_REDIRECT_URI=http://localhost:8501/
```

- All three are needed together. If only some are set, ForQen stops at startup and says which are missing.
- The redirect address must match the one in Google exactly, including the trailing slash.
- Keep the secret private, like the Gemini key. ForQen hides it from the log.

Restart ForQen. Log in and Sign up now show **Continue with Google**.

## 5. Try it

1. Sign out, open `http://localhost:8501/`, choose **Log in**, then **Continue with Google**.
2. Pick a Google account listed as a test user. Google asks to share your name and email with ForQen; allow it.
3. You come back to ForQen:
   - a new email: signed in, with a new business to set up;
   - an email that already has a ForQen account: enter your ForQen password once to link them;
   - next time: signed straight in.
4. Settings → Account shows the linked Google email. Security events record each Google sign-in, link and failure
   (never a token).

## 6. Later: the hosted address

When ForQen is hosted (Phase 7.1), add a second client or extend this one:

1. In the same project, open the client (or create **ForQen hosted**, Web application).
2. Add the hosted address as an **Authorised redirect URI**, for example `https://forqen.example.in/`.
   It must be **https**; ForQen refuses an http redirect address that is not localhost, and in production any http one.
3. Put that client's id and secret and the hosted address in the hosted copy's settings
   (`FORQEN_GOOGLE_CLIENT_ID`, `FORQEN_GOOGLE_CLIENT_SECRET`, `FORQEN_GOOGLE_REDIRECT_URI`).
4. Publish the consent screen (step 2.4) so people other than test users can sign in.

## Turning it off

Remove the three lines (or leave them empty) and restart. The button disappears. Accounts that were created with Google
have no ForQen password; their Owner can still sign in after the button returns, or another Owner of the business can
set a one-time password for them from the Members page.

## How it works (for developers)

`forqen/services/google_sign_in.py`: OpenID Connect authorization code flow with PKCE (S256). A one-time state and a
nonce are kept on the server for ten minutes; a random binding value goes into a short-lived `SameSite=Lax` cookie so
the person who returns from Google is the one who left. The code is exchanged at Google's token endpoint over HTTPS with
the client secret and the PKCE verifier, and the ID token is checked with `google-auth` (signature against Google's keys,
audience, issuer, expiry) plus the nonce. Only the subject, email, `email_verified` and name reach
`AccountService.external_sign_in`; identities live in the `user_identities` table (migration 32) and are deleted with
the account. Tests use a fake provider (`tests/test_google_sign_in.py`); nothing in the tests talks to Google.

Streamlit's own `st.login` was considered: it needs the Authlib package (not installed), reads its settings from
`secrets.toml` instead of `.env`, and keeps its own identity cookie apart from ForQen's tab sessions, so it does not
fit. This flow needs no new package: `httpx` and `google-auth` are already installed with the Gemini SDK.
