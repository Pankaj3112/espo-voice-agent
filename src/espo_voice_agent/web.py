"""Tiny web server: serves the demo page and mints LiveKit tokens.

Each "Start call" creates a fresh room and dispatches the agent into it. Basic
guards keep a public link from burning through free-tier credits.

Run: uv run uvicorn espo_voice_agent.web:app --port 8790
"""

from __future__ import annotations

import asyncio

import os
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from livekit import api

from . import config
from .product import PRODUCT

STATIC = Path(__file__).parent / "static"
ROOM_PREFIX = os.environ.get("ROOM_PREFIX", "intake-")
PER_IP_LIMIT = int(os.environ.get("PER_IP_LIMIT", "30"))  # calls per IP per hour
_ip_hits: dict[str, deque[float]] = defaultdict(deque)

app = FastAPI(title="espo-voice-agent", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/notes.pdf")
async def notes() -> FileResponse:
    return FileResponse(STATIC / "notes.pdf", media_type="application/pdf", filename="ava-technical-notes.pdf",
                        content_disposition_type="inline")


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


def _client_ip(req: Request) -> str:
    # Behind Tailscale Funnel / a reverse proxy the original client is in X-Forwarded-For.
    fwd = req.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (req.client.host if req.client else "unknown")


async def _active_calls(lk: api.LiveKitAPI) -> tuple[int, set[str]]:
    """Rooms with a real caller in them, plus the names of all our rooms that exist. The agent can linger
    in a room for a few seconds after the caller hangs up, so rooms are counted by their non-agent
    participants, not by size."""
    rooms = await lk.room.list_rooms(api.ListRoomsRequest())
    n, names = 0, set()
    for r in rooms.rooms:
        if not r.name.startswith(ROOM_PREFIX):
            continue
        names.add(r.name)
        if r.num_participants == 0:
            continue
        parts = await lk.room.list_participants(api.ListParticipantsRequest(room=r.name))
        if any(pp.kind != api.ParticipantInfo.Kind.AGENT for pp in parts.participants):
            n += 1
    return n, names


_admit_lock = asyncio.Lock()
_pending: dict[str, float] = {}  # room -> when its token was issued, until the caller joins or hangs up
_RESERVE_S = 45


@app.post("/api/session")
async def create_session(req: Request) -> dict:
    ip = _client_ip(req)
    # One admission at a time: both quotas are checked and reserved atomically, so concurrent or rapid
    # requests can't all see the same free slot.
    async with _admit_lock:
        hits = _ip_hits[ip]
        now = time.time()
        while hits and now - hits[0] > 3600:
            hits.popleft()
        if len(hits) >= PER_IP_LIMIT:
            raise HTTPException(429, "You've hit the demo's hourly call limit. Please try again a bit later.")
        async with api.LiveKitAPI() as lk:  # reads LIVEKIT_URL / _API_KEY / _API_SECRET
            in_rooms, existing = await _active_calls(lk)
        # Rooms only show a caller once they join; tokens issued in the last ~45 s hold a slot meanwhile.
        # A room that exists has been joined (and is counted above while the caller is still in it).
        for name, t in list(_pending.items()):
            if now - t > _RESERVE_S or name in existing:
                del _pending[name]
        if in_rooms + len(_pending) >= config.MAX_CONCURRENT_CALLS:
            raise HTTPException(503, "The demo is busy with other calls right now. Please try again in a few minutes.")
        hits.append(now)
        room = ROOM_PREFIX + secrets.token_hex(4)
        _pending[room] = now
    identity = "caller-" + secrets.token_hex(3)
    token = (
        api.AccessToken()
        .with_identity(identity)
        .with_name("Caller")
        .with_ttl(timedelta(seconds=60))  # join right away; an old token can't start another call
        .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True, can_publish_data=True))
        .with_room_config(
            api.RoomConfiguration(
                agents=[api.RoomAgentDispatch(agent_name=config.AGENT_NAME)],
                empty_timeout=30,
                departure_timeout=5,
            )
        )
        .to_jwt()
    )
    return {
        "url": os.environ["LIVEKIT_URL"],
        "token": token,
        "room": room,
        "max_call_seconds": config.MAX_CALL_SECONDS,
        "espo_url": config.ESPO_BASE_URL,
        "product": PRODUCT.name,
        "greeting": PRODUCT.greeting,
        "starters": PRODUCT.starters,
    }


@app.post("/api/session/end")
async def end_session(req: Request) -> dict:
    """The page says its call is over, so a slot held for a caller who never joined is freed at once
    (otherwise "Start again" right after hanging up could be told the demo is busy)."""
    try:
        room = str((await req.json()).get("room", ""))
    except Exception:
        room = ""
    _pending.pop(room, None)
    return {"ok": True}
