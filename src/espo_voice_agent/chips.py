"""Next-step chips: after each of Ava's replies, up to three short things the caller might say next.

A small, fast model call (Gemini Flash-Lite, no thinking) on the last few turns. It runs beside the conversation
and never delays a reply; if it's slow or fails, the screen keeps the product's starters.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from google import genai
from google.genai import types

from . import config
from .product import PRODUCT

log = logging.getLogger("chips")

_PROMPT = """\
You suggest tap-able replies for a visitor on a live call with Ava, an assistant who works inside {product} \
(a CRM) for them: she adds and updates leads, contacts, accounts and deals, schedules meetings and calls, looks \
records up, and shows parts of the CRM.

Given the end of the conversation, return up to 3 short things the VISITOR might say next, in their voice, \
2 to 5 words each, no punctuation at the end. They must fit what Ava just said:
- If Ava asked a yes/no question (e.g. "Shall I add that?"), the first chip is "Yes" and another is a natural \
alternative ("Change the email", "No, cancel").
- If Ava asked for a value (a name, an email, a date), suggest at most one chip like "Use a dummy email" if it \
fits, otherwise return an empty list: the visitor has to type or say the real value.
- Otherwise suggest useful next steps in {product} related to what just happened (e.g. after adding a lead: \
"Schedule a call with her", "Show me the lead"), plus "Something else" as the last chip.
Never suggest deleting anything or logging out. Return JSON only: {{"chips": ["...", "..."]}}

Conversation (most recent last):
{turns}
"""

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        _client = genai.Client(vertexai=True, project=config.GCP_PROJECT, location=config.GCP_LOCATION)
    return _client


def _clean(items) -> list[str]:
    out = []
    for c in items if isinstance(items, list) else []:
        c = re.sub(r"\s+", " ", str(c)).strip().rstrip(".!?")
        if c and len(c) <= 40 and not re.search(r"\b(delete|remove|log ?out)\b", c, re.I) and c not in out:
            out.append(c)
    return out[:3]


async def next_chips(turns: list[tuple[str, str]], timeout: float = 4.0) -> list[str]:
    """turns: [(role, text)], role in {"user", "assistant"}. Returns [] on any problem."""
    text = "\n".join(f"{'Visitor' if r == 'user' else 'Ava'}: {t}" for r, t in turns[-6:] if t)
    if not text:
        return []
    cfg = types.GenerateContentConfig(
        temperature=0.3,
        max_output_tokens=80,
        response_mime_type="application/json",
        thinking_config=types.ThinkingConfig(thinking_level="minimal"),
    )
    try:
        resp = await asyncio.wait_for(
            _get_client().aio.models.generate_content(
                model=config.BROWSER_LLM_MODEL, contents=_PROMPT.format(product=PRODUCT.name, turns=text), config=cfg),
            timeout=timeout,
        )
        return _clean(json.loads(resp.text or "{}").get("chips", []))
    except Exception:
        log.warning("chips failed", exc_info=True)
        return []
