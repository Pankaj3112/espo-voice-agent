"""Scripted call against the live agent: name a real record and a made-up one, with no context.

Regression check for a real call where the caller said only "Felix Hirsch" and Ava claimed a match without
looking anything up. Passes if each name starts a read-only lookup before Ava says anything about the record,
the real one is reported with its company, and the made-up one is reported as not found.

  uv run python evals/lookup_call.py
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import sys
import time
from datetime import timedelta
from pathlib import Path

import httpx
from livekit import api, rtc

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from espo_voice_agent import config  # noqa: E402
from sim_call import ESPO_API, ESPO_AUTH, Caller  # noqa: E402

REAL, FAKE = "Felix Hirsch", "Zara Quentin"


async def main() -> None:
    async with httpx.AsyncClient(auth=ESPO_AUTH) as c:  # ground truth for the real name
        rows = (await c.get(f"{ESPO_API}/Lead", params={"textFilter": REAL})).json().get("list", [])
    company = (rows[0].get("accountName") or "") if rows else ""
    print(f"ground truth: {REAL} -> {len(rows)} lead(s), company {company!r}")

    room_name = f"eval-lookup-{secrets.token_hex(3)}"
    token = (
        api.AccessToken().with_identity("sim-caller").with_ttl(timedelta(minutes=10))
        .with_grants(api.VideoGrants(room_join=True, room=room_name))
        .with_room_config(api.RoomConfiguration(agents=[api.RoomAgentDispatch(agent_name=config.AGENT_NAME)]))
        .to_jwt()
    )
    room = rtc.Room()
    log: list[tuple[float, str, str]] = []
    state = {"v": "initializing", "changed": asyncio.Event()}
    t0 = time.perf_counter()
    caller = Caller(room)

    def say_log(who, text):
        log.append((round(time.perf_counter() - t0, 1), who, text))
        print(f"{log[-1][0]:6.1f}s  {who:6s} {text}")

    def on_attrs(_c, p):
        if (s := p.attributes.get("lk.agent.state")) and s != state["v"]:
            state["v"] = s
            state["changed"].set()

    room.on("participant_attributes_changed", on_attrs)

    def on_text(reader, identity):
        async def _read():
            txt = await reader.read_all()
            if reader.info.topic == "agent-events":
                ev = json.loads(txt)
                if ev.get("type") == "task" and ev.get("kind") in ("start", "done", "failed"):
                    say_log("[job]", f"{ev['kind']}: {ev.get('text', '')[:120]}")
            elif identity != "sim-caller" and reader.info.attributes.get("lk.transcription_final") == "true":
                say_log("Ava", txt)

        asyncio.create_task(_read())

    room.register_text_stream_handler("lk.transcription", on_text)
    room.register_text_stream_handler("agent-events", on_text)

    async def settle(timeout=45.0, quiet=4.0):
        """Wait until Ava has spoken and stayed listening for `quiet` seconds (a lookup result comes later)."""
        end, spoke = time.perf_counter() + timeout, False
        while time.perf_counter() < end:
            state["changed"].clear()
            spoke = spoke or state["v"] in ("thinking", "speaking")
            if spoke and state["v"] == "listening":
                try:
                    await asyncio.wait_for(state["changed"].wait(), quiet)
                    continue
                except asyncio.TimeoutError:
                    return
            try:
                await asyncio.wait_for(state["changed"].wait(), 1.0)
            except asyncio.TimeoutError:
                pass

    http = httpx.AsyncClient()

    async def ask(line, wait_job=False):
        n = len(log)
        say_log("caller", line)
        await caller.say(line, http)
        await settle(60, quiet=6.0)
        if wait_job:  # a search that finds nothing checks several record types, so its result can come late
            end = time.perf_counter() + 60
            while time.perf_counter() < end and not any(w == "[job]" and not t.startswith("start") for _, w, t in log[n:]):
                await asyncio.sleep(0.5)
            await settle(30, quiet=3.0)
        return log[n + 1:]

    await room.connect(os.environ["LIVEKIT_URL"], token)
    await caller.start()
    await settle(30)
    real = await ask(f"{REAL}.", wait_job=True)
    fake = await ask(f"What about {FAKE}?", wait_job=True)
    await ask("Okay, that's all. Bye.")
    await room.disconnect()
    await http.aclose()

    claim = re.compile(r"\b(found|i see|there(?:'s| is)|in the (?:system|crm)|on file)\b", re.I)

    def before_job(turns):
        """What Ava said before the lookup started (must not describe the record)."""
        out = []
        for _, who, text in turns:
            if who == "[job]" and text.startswith("start"):
                break
            if who == "Ava":
                out.append(text)
        return " ".join(out)

    def ava_after(turns):
        return " ".join(t for _, w, t in turns if w == "Ava").lower()

    started = lambda turns: any(w == "[job]" and t.startswith("start") for _, w, t in turns)  # noqa: E731
    checks = {
        f"{REAL}: lookup started": started(real),
        f"{REAL}: no claim before the lookup": not claim.search(before_job(real)),
        f"{REAL}: reports the real company ({company})": bool(company) and company.lower() in ava_after(real),
        f"{FAKE}: lookup started": started(fake),
        f"{FAKE}: no claim before the lookup": not claim.search(before_job(fake)),
        f"{FAKE}: says nothing was found": bool(re.search(r"\b(no|not|couldn't|could not|didn't|can't)\b", ava_after(fake))),
    }
    print("\nCHECKS:")
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    out = Path(__file__).parent / "results" / "lookup_call.json"
    out.write_text(json.dumps({"checks": checks, "log": log, "ran_at": time.strftime("%Y-%m-%d %H:%M")}, indent=1))
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    asyncio.run(main())
