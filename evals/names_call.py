"""Scripted call: add leads with Indian names, the email said in a later turn (as in a real call on 16 Dec,
where "Ramesh" in the email was heard as "namish"). Checks name and email via the EspoCRM REST API, then deletes.

  AGENT_NAME=espo-intake-dev uv run python evals/names_call.py            # all names
  AGENT_NAME=espo-intake-dev uv run python evals/names_call.py Ramesh      # one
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
import numpy as np
from livekit import api, rtc

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from espo_voice_agent import config  # noqa: E402
from sim_call import ESPO_API, ESPO_AUTH, SR, Caller  # noqa: E402

# (first, last, company as spoken, company, email local part as spoken, email)
PEOPLE = [
    ("Ramesh", "Singh", "Stackwise dot I O", "stackwise.io", "ramesh", "ramesh@gmail.com"),
    ("Harpreet", "Kaur", "Bright Path", "Bright Path", "harpreet", "harpreet@gmail.com"),
    ("Gurpreet", "Dhillon", "Lumen Labs", "Lumen Labs", "gurpreet", "gurpreet@gmail.com"),
    ("Sandeep", "Bhatia", "Northwind", "Northwind", "sandeep", "sandeep@gmail.com"),
    ("Lakshmi", "Narayanan", "Acme", "Acme", "lakshmi", "lakshmi@gmail.com"),
]


async def one_call(person) -> dict:
    first, last, co_said, company, local_said, email = person

    room_name = f"eval-names-{secrets.token_hex(3)}"
    token = (
        api.AccessToken().with_identity("sim-caller").with_ttl(timedelta(minutes=10))
        .with_grants(api.VideoGrants(room_join=True, room=room_name))
        .with_room_config(api.RoomConfiguration(agents=[api.RoomAgentDispatch(agent_name=config.AGENT_NAME)]))
        .to_jwt()
    )
    room = rtc.Room()
    log: list[tuple[float, str, str]] = []
    events: list[dict] = []
    state = {"v": "initializing", "changed": asyncio.Event()}
    lat: list[float] = []
    arm = {"on": False, "t": 0.0}
    t0 = time.perf_counter()
    caller = Caller(room)

    def say_log(who, text):
        log.append((round(time.perf_counter() - t0, 1), who, text))
        print(f"{log[-1][0]:6.1f}s  {who:6s} {text}")

    def on_attrs(_c, p):
        s = p.attributes.get("lk.agent.state")
        if s and s != state["v"]:
            state["v"] = s
            state["changed"].set()

    room.on("participant_attributes_changed", on_attrs)

    async def watch_audio(track):
        async for ev in rtc.AudioStream(track, sample_rate=SR, num_channels=1):
            if arm["on"]:
                pcm = np.frombuffer(ev.frame.data, dtype=np.int16)
                if pcm.size and np.sqrt(np.mean(pcm.astype(np.float32) ** 2)) > 300:
                    lat.append(time.perf_counter() - arm["t"])
                    arm["on"] = False

    room.on("track_subscribed", lambda t, *_: asyncio.create_task(watch_audio(t)) if t.kind == rtc.TrackKind.KIND_AUDIO else None)

    def on_text(reader, identity):
        async def _read():
            txt = await reader.read_all()
            if reader.info.topic == "agent-events":
                ev = json.loads(txt)
                events.append(ev)
                if ev.get("type") == "task" and ev.get("kind") in ("start", "question", "done", "failed"):
                    say_log("[job]", f"{ev['kind']}: {ev.get('text', '')[:110]}")
            elif identity != "sim-caller" and reader.info.attributes.get("lk.transcription_final") == "true":
                say_log("Ava", txt)

        asyncio.create_task(_read())

    room.register_text_stream_handler("lk.transcription", on_text)
    room.register_text_stream_handler("agent-events", on_text)

    async def settle(timeout=45.0):
        """Wait until Ava has spoken and is listening again (stable for 1.5 s)."""
        end, spoke = time.perf_counter() + timeout, False
        while time.perf_counter() < end:
            state["changed"].clear()
            spoke = spoke or state["v"] in ("thinking", "speaking")
            if spoke and state["v"] == "listening":
                try:
                    await asyncio.wait_for(state["changed"].wait(), 1.5)
                    continue
                except asyncio.TimeoutError:
                    return True
            try:
                await asyncio.wait_for(state["changed"].wait(), 1.0)
            except asyncio.TimeoutError:
                pass
        return False

    async def job_finished(n_before, timeout=60.0):
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            done = [e for e in events[n_before:] if e.get("type") == "task" and e.get("kind") in ("done", "failed")]
            q = [e for e in events[n_before:] if e.get("type") == "task" and e.get("kind") == "question"]
            if done or q:
                return (done or q)[-1]
            await asyncio.sleep(0.5)
        return None

    http = httpx.AsyncClient()

    async def speak(line):
        say_log("caller", line)
        await caller.say(line, http)
        arm.update(on=True, t=caller.speech_end_t)

    def last_ava():
        return next((t for _, w, t in reversed(log) if w == "Ava"), "")

    async def confirm_job(answer="Yes, go ahead."):
        """Say yes to a read-back, then wait for the job's outcome; handle a re-ask or a browser question."""
        for _ in range(3):
            n = len(events)
            await speak(answer)
            await settle()
            res = await job_finished(n, 70)
            if res and res.get("kind") == "question":
                await settle()
                await speak("Yes, create a new one." if "exist" in res.get("text", "").lower() else "The one at Lumen Labs.")
                res = await job_finished(len(events) - 1, 70)
            if res:
                await settle(30)
                return res
            if re.search(r"(okay|shall i|correct|right)\?", last_ava(), re.I):
                answer = "Yes, that's correct. Please go ahead."
                continue
            return None
        return None

    await room.connect(os.environ["LIVEKIT_URL"], token)
    await caller.start()
    await settle(30)  # greeting

    await speak("Can you add a lead?")
    await settle()
    await speak(f"First and last name is {first} {last}, and company is {co_said}.")
    await settle()
    if re.search(r"spell|\b[A-Z][ ,-]+[A-Z][ ,-]+[A-Z]\b", last_ava(), re.I if False else 0) or "spell" in last_ava().lower():
        await speak(f"{first}, {' '.join(first.upper())}. {last}, {' '.join(last.upper())}.")
        await settle()
    await speak(f"Email for {'him' if first not in ('Harpreet', 'Lakshmi') else 'her'} is {local_said} at gmail dot com.")
    await settle()
    if re.search(r"spell", last_ava(), re.I):
        await speak(f"{' '.join(local_said.upper())} at gmail dot com.")
        await settle()
    readback = last_ava()
    create = await confirm_job("Yes. Good.")
    await speak("Thanks, bye.")
    await settle(20)
    await room.disconnect()
    await http.aclose()

    async with httpx.AsyncClient(auth=ESPO_AUTH) as c:
        rows = (await c.get(f"{ESPO_API}/Lead", params={"where[0][type]": "equals", "where[0][attribute]": "lastName",
                                                          "where[0][value]": last})).json().get("list", [])
        full = [(await c.get(f"{ESPO_API}/Lead/{r['id']}")).json() for r in rows]
        lead = full[-1] if full else None
        checks = {
            "lead created": bool(lead),
            "name": bool(lead) and (lead.get("firstName"), lead.get("lastName")) == (first, last),
            "email": bool(lead) and (lead.get("emailAddress") or "").lower() == email,
            "first read-back right": first.lower() in readback.lower() and local_said in readback.lower(),
        }
        for r in full:
            await c.delete(f"{ESPO_API}/Lead/{r['id']}")
    asks = sum(1 for _, w, t in log if w == "Ava" and (re.search(r"spell", t, re.I) or re.search(r"\b[A-Z][ ,-]+[A-Z][ ,-]+[A-Z]\b", t)))
    print(f"  {first} {last}: " + " ".join(f"{'PASS' if v else 'FAIL'}:{k}" for k, v in checks.items()) + f" spell-asks={asks}")
    return {"person": f"{first} {last}", "checks": checks, "spell_asks": asks, "log": log,
            "saved": {"first": lead and lead.get("firstName"), "last": lead and lead.get("lastName"),
                      "email": lead and lead.get("emailAddress")}}


async def main() -> None:
    pick = [p for p in PEOPLE if not sys.argv[1:] or p[0] in sys.argv[1:]]
    results = [await one_call(p) for p in pick]
    ok = sum(all(r["checks"].values()) for r in results)
    print(f"\n{ok}/{len(results)} calls fully right")
    out = Path(__file__).parent / "results" / f"names_call_{os.environ.get('RUN_TAG', 'latest')}.json"
    out.write_text(json.dumps({"results": results, "ran_at": time.strftime("%Y-%m-%d %H:%M")}, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
