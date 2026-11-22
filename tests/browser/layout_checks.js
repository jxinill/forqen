// Phase 8.2 layout checks, run in a real browser on a drawn ForQen page (tests/test_layout_browser.py and the
// screenshot sweep). Returns {wrapped: [...], overflowing: [...], doubled: [...], fields: n, buttons: n}.
//  - wrapped: a button whose label breaks onto a second line ("Ope / n").
//  - overflowing: a button that sticks out of its column or the screen.
//  - sideways: the page scrolls sideways (something is wider than the screen).
//  - doubled: a form field with more than one visible border between the field and its widget container.
(() => {
  const visible = (el) => { const b = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return b.width > 0 && b.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'; };
  const name = (el) => (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim().replace(/\s+/g, ' ').slice(0, 40);
  // Buttons meant to hold several lines: the topic cards (title and description) and the alert cards.
  const MULTILINE = ".st-key-fq-topic-cards, [class*=\"st-key-fq-new-item-\"], [class*=\"st-key-fq-multiline\"]";
  const wrapped = [], overflowing = [];
  let buttons = 0;
  for (const b of document.querySelectorAll('[data-testid="stMain"] button, [data-testid="stSidebar"] button, [data-testid="stBottom"] button, [data-testid="stMain"] [data-testid="stPageLink"] a')) {
    if (!visible(b) || b.closest(MULTILINE)) continue;
    const label = b.querySelector('[data-testid="stMarkdownContainer"] p') || b.querySelector('p');
    if (!label || !label.textContent.trim()) continue;
    buttons += 1;
    const range = document.createRange();
    range.selectNodeContents(label);
    const tops = new Set([...range.getClientRects()].filter(r => r.width > 1).map(r => Math.round(r.top)));
    if (tops.size > 1) wrapped.push(name(label));
    const box = b.getBoundingClientRect();
    const holder = b.parentElement && b.parentElement.closest('[data-testid="stColumn"], [data-testid="stVerticalBlock"]');
    const edge = Math.min(window.innerWidth, holder ? holder.getBoundingClientRect().right : window.innerWidth);
    if (box.right > edge + 2 && !b.closest('[data-testid="stSidebar"]')) overflowing.push(name(label));
  }
  const bordered = (el) => { const cs = getComputedStyle(el);
    const sides = ['Top', 'Right', 'Bottom', 'Left'].filter(s => parseFloat(cs[`border${s}Width`]) > 0 && cs[`border${s}Style`] !== 'none'
      && !/rgba\(\d+, \d+, \d+, 0\)|transparent/.test(cs[`border${s}Color`]));
    return sides.length >= 3; };
  const doubled = [];
  let fields = 0;
  for (const f of document.querySelectorAll('[data-testid="stMain"] input:not([type=checkbox]):not([type=radio]):not([type=file]), [data-testid="stMain"] textarea, [data-testid="stMain"] [data-baseweb="select"] [role="combobox"]')) {
    if (!visible(f) || f.closest('[data-testid="stDataFrame"], [data-testid="stDataEditor"], [data-testid="stChatInput"]')) continue;
    fields += 1;
    let n = 0;
    const which = [];
    for (let el = f; el && !el.matches('[data-testid="stElementContainer"], [data-testid="stForm"], [data-testid="stVerticalBlock"]'); el = el.parentElement) {
      if (bordered(el)) { n += 1; which.push(el.dataset.testid || el.dataset.baseweb || el.tagName.toLowerCase()); }
    }
    if (n > 1) {
      const box = f.closest('[data-testid="stElementContainer"]');
      const label = box && box.querySelector('[data-testid="stWidgetLabel"]');
      doubled.push((label ? name(label) : f.getAttribute('aria-label') || f.placeholder || 'field') + ` (${which.join(' in ')})`);
    }
  }
  const main = document.querySelector('[data-testid="stMain"]') || document.documentElement;
  const sideways = Math.max(main.scrollWidth - main.clientWidth, document.documentElement.scrollWidth - window.innerWidth) > 1;
  return {wrapped, overflowing, doubled, fields, buttons, sideways};
})()
