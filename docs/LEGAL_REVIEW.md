# Legal review needed before public launch

> **A qualified person must review the Terms of use, Privacy policy, Acceptable use, AI and numbers, Questions and
> complaints and Open source notices pages before ForQen is offered to the public.** The wording was written from the
> approved mockup (docs/design/mockups/Legal.dc.html) on 22 November 2026 and has not been checked by a lawyer. The
> Hindi and Gujarati versions are machine-assisted drafts marked "to review" in the translation catalogs.

## What to check

- Terms of use: age limit (18), who may act for a business, liability for figures, changes to the terms.
- Privacy policy: the Digital Personal Data Protection Act, 2023 (consent, notice, grievance officer, data
  principal rights, retention), what is shared with hosting and AI providers, and where data is stored.
- Acceptable use: what may lead to an account being paused, and how people are told.
- AI and numbers: that the description of the number check matches the product.
- Open source notices: the full licence texts each library and font requires to be shipped.
- Contact: whether a named grievance officer and a postal address are required.

## Where the text lives

- English, Hindi and Gujarati: `forqen/i18n/catalogs/*.json`, keys `public.legal_*`.
- The page: `forqen/frontend/pages/public.py` (`LEGAL_UPDATED` holds the "Last updated" date).
