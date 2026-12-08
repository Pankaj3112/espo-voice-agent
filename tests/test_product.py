"""The per-product sandbox config loads and its rules are enforced by the browser agent's code policy."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from espo_voice_agent import browser_agent as ba  # noqa: E402
from espo_voice_agent.product import load  # noqa: E402


def test_espocrm_config_loads():
    p = load("espocrm")
    assert p.url.startswith("https://") and p.greeting and 1 <= len(p.starters) <= 4
    assert p.never_re.search("log out") and p.confirm_re.search("save") and not p.never_re.search("save")
    assert "display: none" in p.hide_css()


class _Tools:
    def __init__(self, d):
        self.d = d

    async def describe(self, ref):
        return self.d


def _policy(desc, name="click", writes=True):
    agent = ba.BrowserAgent.__new__(ba.BrowserAgent)
    agent.tools = _Tools(desc)
    task = ba.BrowserTask.__new__(ba.BrowserTask)
    task.writes = writes
    return asyncio.run(agent._policy(task, name, 1))


def test_never_list_blocks_logout():
    assert "never-press" in _policy({"text": "Log Out", "action": "logout"})


def test_confirm_controls_blocked_in_lookups_only():
    assert _policy({"text": "Save", "action": "save"}, writes=False).startswith("BLOCKED")
    assert _policy({"text": "Save", "action": "save"}, writes=True) is None


def test_never_type_fields():
    assert "never-type" in _policy({"name": "password", "type": "password"}, name="type_text")
