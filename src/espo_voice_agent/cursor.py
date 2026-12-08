"""Ava's visible cursor.

The CRM runs in a headless browser and reaches the caller as a video stream, which updates at roughly 10 fps
while things change. A cursor painted inside that page would stutter at the same rate. So the page only works
out *where* Ava is about to act; we send that point to the caller's page as a small "pointer" event, and the
caller's page draws the cursor over the video at full frame rate: a curved glide, a press, then the real
action lands in the video a moment later, reading as cause and effect.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable

from playwright.async_api import Page

log = logging.getLogger(__name__)

# Kept as an init script on every page; it draws nothing, it only measures targets.
CURSOR_JS = r"""
(() => {
  if (window.__avaCursor) return;
  window.__avaCursor = {
    // Where Ava will act on this element (0..1 of the viewport), and how long the caller's cursor should glide.
    to(target, dx) {
      let x, y, kind = 'button';
      if (Array.isArray(target)) { [x, y] = target; }
      else {
        const r = target.getBoundingClientRect();
        if (!r.width && !r.height) return null;
        const tag = target.tagName;
        const field = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
        if (field) { kind = 'field'; x = r.left + Math.min(18, r.width * 0.2); y = r.top + r.height * 0.55; }
        else if (dx !== undefined) { kind = 'link'; x = r.left + Math.min(r.width * dx, 60); y = r.top + r.height / 2; }
        else { x = r.left + r.width * (0.45 + Math.random() * 0.1); y = r.top + r.height * (0.45 + Math.random() * 0.1); }
      }
      const vw = window.innerWidth, vh = window.innerHeight;
      const old = window.__avaCursorPos || [vw * 0.5, vh * 0.55];
      const d = Math.hypot((x - old[0]) / vw, (y - old[1]) / vh);
      window.__avaCursorPos = [x, y];
      const ms = d < 0.004 ? 0 : Math.round(Math.max(300, Math.min(900, 260 + 780 * d)));
      return { x: x / vw, y: y / vh, ms, kind };
    },
  };
})();
"""

# Before an action: mark the element, bring it into view, and work out the pointer for it.
FOCUS_SELECTOR_JS = """(sel) => {
  document.querySelectorAll('.va-focus').forEach(e => e.classList.remove('va-focus'));
  const el = document.querySelector(sel); if (!el) return null;
  el.classList.add('va-focus'); el.scrollIntoView({block: 'center', behavior: 'instant'});
  return window.__avaCursor ? window.__avaCursor.to(el) : null;
}"""

LEAD_MS = 120  # the caller's page waits this long before it starts gliding (first fade-in)
PRESS_MS = 140  # arrow squish + ripple start, then the real click
NET_MS = 60  # the event and the video both travel to the caller; keep the click just behind the cursor

_sink: Callable[[dict], object] | None = None
_tasks: set[asyncio.Task] = set()


def set_sink(fn: Callable[[dict], object] | None) -> None:
    """Where pointer events go (the call's UI event channel). Without one the cursor is simply not shown."""
    global _sink
    _sink = fn


def _send(event: dict) -> None:
    if _sink is None:
        return
    try:
        r = _sink(event)
        if asyncio.iscoroutine(r):
            t = asyncio.ensure_future(r)
            _tasks.add(t)
            t.add_done_callback(_tasks.discard)
    except Exception:
        log.debug("pointer event not sent", exc_info=True)


async def point(page: Page, p: dict | None) -> None:
    """Show Ava's cursor gliding to `p` and pressing; return when the real action should happen."""
    if not p or _sink is None:
        return
    _send({"type": "pointer", "x": round(p["x"], 4), "y": round(p["y"], 4), "ms": p["ms"], "kind": p.get("kind")})
    await page.wait_for_timeout(LEAD_MS + int(p["ms"]) + NET_MS + PRESS_MS)


def hide() -> None:
    _send({"type": "pointer", "hide": True})


async def glide_to_selector(page: Page, selector: str) -> None:
    try:
        p = await page.evaluate(FOCUS_SELECTOR_JS, selector)
    except Exception:
        return
    await point(page, p)


async def glide_to_nav(page: Page, hash_: str) -> None:
    """Point at the sidebar link for a list (e.g. #Contact) before opening it, like a person would."""
    try:
        p = await page.evaluate(
            """(h) => { const a = document.querySelector(`#navbar a[href="${h}"]`);
                        if (!a || !a.offsetParent) return null; return window.__avaCursor ? window.__avaCursor.to(a, 0.35) : null; }""",
            hash_,
        )
    except Exception:
        return
    await point(page, p)
