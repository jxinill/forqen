# ForQen design system: Navy sunset

Locked on 6 November 2026. Every page in the app follows this file. The approved page
mockups live next to it in docs/design/mockups/.

## Brand name
Always written **ForQen** (capital F, capital Q) wherever people can see it: page titles,
the logo text, the browser tab, PDFs, WhatsApp messages, emails, docs and translations.
Code names stay as they are (the forqen package, FORQEN_ settings, file names, the database).

## Modes
- Light mode is the default, because it reads well in a bright shop.
- Dark mode is chosen in Settings → Preferences → Theme (Light, Dark, Follow my device), saved per user. There is no other switch.
- Light and dark are two different schemes of the same brand.

## Colour tokens (Phase 8.3, from mockups/Theme.dc.html)
Every colour in the app comes from these sixteen named CSS variables. Dark mode swaps only their values; layout,
spacing and fonts stay the same. They are defined once in `forqen/frontend/design/tokens.py` (THEME); the older
`--fq-<name>` variables in the stylesheet point at them (ALIASES), and no page writes a colour of its own
(tests/test_design_tokens.py).

| Token | Used for | Light | Dark |
|---|---|---|---|
| `--bg` | Page background | #F4EDE0 | #0A1226 |
| `--surface` | Cards, panels, menus | #FFFBF4 | #121C36 |
| `--surface-sunk` | Bands, chips, selected rows | #EADFCB | #18244A |
| `--border` | Card and divider lines | #E6DAC6 | #26335A |
| `--input` | Text boxes | #FFFFFF | #0E1730 |
| `--input-border` | Text box border (one border only) | #D8CCB6 | #3A4878 |
| `--text` | Main text | #14213D | #F4EDE0 |
| `--text-muted` | Second line of headlines, descriptions | #56607A | #AEB6CB |
| `--link` | Links | #14213D | #8FA8E8 |
| `--accent` | The one primary button (navy text on it in both modes) | #FFB070 | #FFB070 |
| `--btn-navy` | Secondary solid button | #14213D | #F4EDE0 |
| `--glow` | Glow around boxes, never inside | rgba(255,107,91,0.22) | rgba(255,107,91,0.38) |
| `--urgent` | Late, overdue, danger | #C42B1C | #FF5C7A |
| `--important` | Needs attention soon | #8A5A00 | #FFD166 |
| `--good` | Paid, done, healthy | #1E7A46 | #4ADE80 |
| `--focus` | Keyboard focus ring | rgba(255,176,112,0.6) | rgba(255,176,112,0.7) |

Notes from the contrast check (WCAG AA, 4.5:1): in light mode urgent, important and good text on `--surface-sunk`
measure 4.29, 4.49 and 4.05:1, so rows that can hold such text use `--bg`; `--surface-sunk` is kept for chips, bands
and the selected row, which carry `--text` (12.1:1). The theme is chosen only in Settings → Preferences → Theme
(Light, Dark, Follow my device) and saved per person; pages before sign-in follow the device.

## Light mode
| Token | Value |
|---|---|
| Background | #F4EDE0 cream |
| Surface (cards) | #FFFBF4 |
| Border | #E6DAC6 |
| Text | #14213D navy |
| Secondary text | #56607A |
| Assistant hero | navy #14213D with a coral #FF6B5B glow from below and dusk blue #2B4A8F from the top |
| Hero text | #F4EDE0, secondary #D9D2C4 |
| Accent (buttons) | #FFB070 apricot, text on it #14213D |
| Strong secondary button | #14213D navy, text #F4EDE0 |
| Chart series | first #14213D, second #8FA8E8 |

## Dark mode
| Token | Value |
|---|---|
| Background | #0A1226 night navy, coral glow from below, dusk blue glow from the top |
| Surface (cards) | rgba(255,255,255,0.05) glass, border rgba(200,190,170,0.18) |
| Text | #F4EDE0, secondary #A9B1C6 |
| Assistant hero | #101C3A with coral #FF6B5B and dusk blue #2B4A8F glows |
| Accent (buttons) | #FFB070 apricot, text on it #14213D |
| Chart series | first #F4EDE0, second #8FA8E8, each with a soft edge glow |

## Meaning colours (never decoration)
| Meaning | Light | Dark |
|---|---|---|
| Urgent, overdue, loss | #C42B1C | #FF5C7A |
| Important | #8A5A00 deep ochre | #FFD166 |
| Good, money in | #1E7A46 | #4ADE80 |

Always paired with a word or an icon ("Urgent", "Important"), never colour alone.

## Exceptions we agreed
1. Coral #FF6B5B is light only: glows and gradients. Never on buttons, text, numbers or icons.
2. Apricot is the only accent button colour. Warnings use deep ochre, never apricot.
3. The glow goes AROUND boxes, never inside them. Card, table and chart interiors stay solid.
4. Three glow levels:
   - Strong (Assistant, Needs attention, the log in card, the Assistant question box)
     Light: 0 14px 40px rgba(255,107,91,0.18) · Dark: 0 0 48px rgba(255,107,91,0.22)
   - Subtle (ordinary cards, tables, charts)
     Light: 0 10px 30px rgba(20,33,61,0.10) · Dark: 0 0 32px rgba(143,168,232,0.12)
   - Alert (only urgent alerts): dark 0 0 32px rgba(255,92,122,0.25); light uses no glow
5. Bar charts: soft edge glow on each bar in dark mode only; crisp in light mode.
   Line charts glow along the line in dark mode only.
6. Light mode glows are soft coloured shadows, never neon.
7. Page background glow only behind the header area and the Assistant. Table heavy pages
   (Transactions, registers, CA pack) keep a calm, plain background.
8. Fluted glass stripes only on the Assistant hero card, the welcome page and the log in page.

## Type
- The interface is in English (Inter). Assistant answers and documents in Hindi or Gujarati use Noto Sans Devanagari
  and Noto Sans Gujarati (already in the font stack).
- Tabular numbers wherever figures appear.
- Headline style (inspired by Mobbin): Inter Display, extra bold, letter spacing about
  -0.035em, two tone (first line in text colour, the follow up in secondary colour).
  Use it on: welcome, sign in, sign up and setup pages; the Home greeting; the Assistant
  empty screen; main page titles (smaller); empty states; error pages; big ₹ figures.
  Never on tables, lists, form labels, buttons, alerts, chart labels, notes or answers.
- At most one big headline per screen.

## Layout (Phase 8.4, docs/design/mockups/Shell.dc.html)
- Sidebar 264px, a little darker than the page, a thin right border; groups Today and Business; 36px rows.
- Every page: title and a one line subtitle, actions on the right of the title, tabs, then content cards. No text under
  the last card: an explanation goes in the (i) beside the title.
- Tables: sentence case headers, no column that is all zero, "Not set" in the muted colour for an empty cell.

## Shape and spacing
- Corners: Assistant hero 22px, cards 20px, inputs and buttons 14px, pills fully round.
- 4px spacing grid. Touch targets at least 44px.

## Accessibility
- Every text and background pair meets WCAG AA (4.5:1 for normal text).
- Respect reduced motion: no animated glow for people who ask for less motion.
- Real buttons, links and labels everywhere.

## Approved page designs (docs/design/mockups/)
- Welcome.dc.html: the page before sign in
- Login.dc.html: log in
- Error.dc.html: page not found and something went wrong
- Home.dc.html: Home
- Assistant.dc.html: Assistant, empty and conversation states
These are design mockups (HTML with inline styles), not app code. The sample figures in
them come from the trader sample; bar heights are illustrative.
