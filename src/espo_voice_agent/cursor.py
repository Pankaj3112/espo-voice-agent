"""Ava's visible cursor: an arrow with an "Ava" label drawn inside the CRM page.

The browser runs headless, so Playwright's clicks leave no trace on screen. Before each action we glide this
cursor to the element, so the caller watching the screen stream sees where she is about to click or type. It
lives in the page (an init script on every document), so the existing CDP screencast picks it up for free.
"""

from __future__ import annotations

from playwright.async_api import Page

CURSOR_JS = r"""
(() => {
  if (window.__avaCursor) return;
  const install = () => {
    if (document.getElementById('ava-cursor') || !document.body) return;
    const st = document.createElement('style');
    st.textContent = `
      #ava-cursor { position: fixed; left: 0; top: 0; z-index: 2147483647; pointer-events: none;
        transform: translate(640px, 420px); transition: transform var(--d, 420ms) cubic-bezier(.22,.8,.26,1);
        will-change: transform; }
      #ava-cursor svg { width: 22px; height: 22px; display: block; filter: drop-shadow(0 2px 3px rgba(0,0,0,.25)); }
      #ava-cursor b { position: absolute; left: 16px; top: 20px; font: 600 11.5px/1 system-ui, -apple-system, sans-serif;
        color: #fff; background: #6d28d9; padding: 4px 8px; border-radius: 999px; white-space: nowrap;
        box-shadow: 0 2px 6px rgba(109,40,217,.35); letter-spacing: .01em; }
      #ava-cursor i { position: absolute; left: -5px; top: -5px; width: 14px; height: 14px; border-radius: 50%;
        background: rgba(124,58,237,.55); box-shadow: 0 0 0 2px rgba(124,58,237,.25); opacity: 0; transform: scale(.5); }
      #ava-cursor.tap i { animation: ava-tap .32s ease-out; }
      @keyframes ava-tap { 0% { opacity: 0; transform: scale(.5); } 30% { opacity: 1; transform: scale(1); }
                           75% { opacity: 1; transform: scale(.9); } 100% { opacity: 0; transform: scale(.7); } }`;
    document.head.appendChild(st);
    const c = document.createElement('div');
    c.id = 'ava-cursor';
    c.innerHTML = '<i></i><svg viewBox="0 0 24 24"><path d="M3 2l7.5 19 2.6-7.9L21 10.5z" fill="#7c3aed" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg><b>Ava</b>';
    document.body.appendChild(c);
    const p = window.__avaCursorPos;
    if (p) c.style.transform = `translate(${p[0]}px, ${p[1]}px)`;
  };
  window.__avaCursor = {
    // Glide to an element (or a point) and return how long the glide takes, in ms.
    to(target, dx = 0.5) {
      install();
      const c = document.getElementById('ava-cursor');
      if (!c) return 0;
      let x, y;
      if (Array.isArray(target)) { [x, y] = target; }
      else {
        const r = target.getBoundingClientRect();
        if (!r.width && !r.height) return 0;
        x = r.left + Math.min(r.width * dx, 60); y = r.top + r.height / 2;
      }
      const old = window.__avaCursorPos || [640, 420];
      const dist = Math.hypot(x - old[0], y - old[1]);
      const ms = dist < 4 ? 0 : Math.round(Math.min(650, 220 + dist * 0.45));
      c.style.setProperty('--d', ms + 'ms');
      c.style.transform = `translate(${x}px, ${y}px)`;
      window.__avaCursorPos = [x, y];
      return ms;
    },
    tap() {
      const c = document.getElementById('ava-cursor');
      if (!c) return;
      c.classList.remove('tap'); void c.offsetWidth; c.classList.add('tap');
    },
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install); else install();
})();
"""

# JS run before an action: highlight the element, bring it into view, glide the cursor to it.
# Takes a CSS selector; returns the glide time in ms (0 if the element isn't there).
FOCUS_SELECTOR_JS = """(sel) => {
  document.querySelectorAll('.va-focus').forEach(e => e.classList.remove('va-focus'));
  const el = document.querySelector(sel); if (!el) return 0;
  el.classList.add('va-focus'); el.scrollIntoView({block: 'center', behavior: 'instant'});
  return window.__avaCursor ? window.__avaCursor.to(el) : 0;
}"""


DWELL_MS = 250  # rest on the target before pressing, so the eye can catch up
PRESS_MS = 220  # the press dot shows at the cursor tip, then the real click lands


async def glide(page: Page, ms: int | float | None) -> None:
    """Wait for the cursor to arrive, rest a beat, then show the press dot just before the action."""
    await page.wait_for_timeout(int(ms or 0) + DWELL_MS)
    try:
        await page.evaluate("() => window.__avaCursor && window.__avaCursor.tap()")
    except Exception:
        return
    await page.wait_for_timeout(PRESS_MS)


async def glide_to_selector(page: Page, selector: str) -> None:
    try:
        ms = await page.evaluate(FOCUS_SELECTOR_JS, selector)
    except Exception:
        return
    await glide(page, ms)


async def glide_to_nav(page: Page, hash_: str) -> None:
    """Point at the sidebar link for a list (e.g. #Contact) before opening it, like a person would."""
    try:
        ms = await page.evaluate(
            """(h) => { const a = document.querySelector(`#navbar a[href="${h}"]`);
                        if (!a || !a.offsetParent) return 0; return window.__avaCursor ? window.__avaCursor.to(a, 0.35) : 0; }""",
            hash_,
        )
    except Exception:
        return
    if ms:
        await glide(page, ms)
