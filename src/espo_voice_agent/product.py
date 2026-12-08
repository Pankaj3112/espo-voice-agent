"""Per-product sandbox config: what the agent may do in the product, and how a session starts.

One JSON file per product (products/<name>.json), chosen with PRODUCT (default "espocrm"). The keys follow a
small, product-agnostic shape, so a new product is a new file rather than new code:

  url          where the sandbox lives
  greeting     the first thing Ava says
  starters     up to 4 tap-able suggestions shown with the greeting
  places       named pages the agent can jump to ({name, url})
  never        controls the agent must never press (matched on the control's text/action, case-insensitive)
  confirm      controls pressed only in a job the caller said yes to (never in a read-only lookup)
  neverType    fields the agent must never type into
  hide         CSS selectors hidden in the sandbox for the whole call
  mail         domain for made-up email addresses ("just use a dummy email")
  max_call_seconds   hard stop for a call
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

PRODUCTS = Path(__file__).parent / "products"


@dataclass(frozen=True)
class Product:
    name: str
    url: str
    greeting: str
    starters: list[str] = field(default_factory=list)
    places: list[dict] = field(default_factory=list)
    never: list[str] = field(default_factory=list)
    confirm: list[str] = field(default_factory=list)
    neverType: list[str] = field(default_factory=list)  # noqa: N815 (matches the JSON key)
    hide: list[str] = field(default_factory=list)
    mail: str = "example.com"
    max_call_seconds: int = 600

    def _words(self, words: list[str]) -> re.Pattern | None:
        if not words:
            return None
        return re.compile(r"\b(" + "|".join(re.escape(w.lower()) for w in words) + r")\b")

    @property
    def never_re(self) -> re.Pattern | None:
        return self._words(self.never)

    @property
    def confirm_re(self) -> re.Pattern | None:
        return self._words(self.confirm)

    @property
    def never_type_re(self) -> re.Pattern | None:
        return self._words(self.neverType)

    def hide_css(self) -> str:
        return ",".join(self.hide) + " { display: none !important; }" if self.hide else ""

    def places_text(self) -> str:
        return ", ".join(f"{p['name']} at {p['url']}" for p in self.places)


def load(name: str | None = None) -> Product:
    name = name or os.environ.get("PRODUCT", "espocrm")
    if not re.fullmatch(r"[a-z0-9_-]+", name):
        raise ValueError(f"bad product name {name!r}")
    data = json.loads((PRODUCTS / f"{name}.json").read_text())
    data["starters"] = data.get("starters", [])[:4]
    return Product(**data)


PRODUCT = load()
