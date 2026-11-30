"""Text-level eval of the agent's brain: does the LLM call the right tool, with
the right fields, at the right moment? Runs the exact production prompt and
tool schemas (via the same LiveKit LLM plugin) on ASR-style transcripts.

Also records time-to-first-token per model, which is the LLM's share of the
voice response latency.

Usage:
  uv run python evals/llm_eval.py --models openai/gpt-6-luna anthropic/claude-haiku-5.5 --repeats 2
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from livekit.agents import llm as lkllm  # noqa: E402
from livekit.plugins import openai as lkopenai  # noqa: E402

from espo_voice_agent import config  # noqa: E402
from espo_voice_agent.agent import NO_JOB_YET, IntakeAgent, today_line  # noqa: E402
from espo_voice_agent.prompt import GREETING, INSTRUCTIONS  # noqa: E402

CASES = json.loads((Path(__file__).parent / "llm_cases.json").read_text())

# Upstream pinning per model family (production pins OpenAI for gpt-6-luna).
PROVIDERS = {"openai/": "openai", "anthropic/": "anthropic", "google/": "google-ai-studio", "mistralai/": "mistral"}


def make_llm(model: str):
    if model.startswith("gemini/"):  # Gemini API (AI Studio) directly, billed to the GCP project
        from livekit.plugins import google as lkgoogle

        return lkgoogle.LLM(
            model=model.removeprefix("gemini/"),
            vertexai=False,
            api_key=os.environ["GOOGLE_API_KEY"],
            temperature=0.2,
            thinking_config={"thinking_level": os.environ.get("GEMINI_THINKING", "minimal")},
        )
    if model.startswith("vertex/"):  # Gemini directly on Vertex AI (no OpenRouter hop)
        from livekit.plugins import google as lkgoogle

        return lkgoogle.LLM(
            model=model.removeprefix("vertex/"),
            vertexai=True,
            project=config.GCP_PROJECT,
            location=config.GCP_LOCATION,
            temperature=0.2,
            # Gemini 3.x on Vertex takes a thinking *level*; "low" is the least that 3.8 Flash accepts.
            thinking_config={"thinking_level": os.environ.get("VERTEX_THINKING", config.LLM_REASONING)},  # = production
        )
    prov = next((p for k, p in PROVIDERS.items() if model.startswith(k)), None)
    # Lowest-latency reasoning setting per family (as in Pipecat's voice-readiness runs).
    kwargs = {}
    if model.startswith("openai/gpt-6"):
        kwargs["reasoning_effort"] = "none"
    elif model.startswith("google/"):
        kwargs["reasoning_effort"] = "minimal"
    return lkopenai.LLM.with_openrouter(
        model=model,
        provider={"order": [prov], "allow_fallbacks": True} if prov else None,
        temperature=0.2,
        **kwargs,
    )


def build_ctx(case: dict) -> lkllm.ChatContext:
    ctx = lkllm.ChatContext()
    ctx.add_message(role="system", content=INSTRUCTIONS + "\n" + today_line())  # exactly as IntakeAgent builds it
    ctx.add_message(role="assistant", content=GREETING)
    for i, (role, body) in enumerate(case["turns"]):
        if role == "tool":  # a previous tool call + its result
            cid = f"call_{i}"
            ctx.items.append(lkllm.FunctionCall(call_id=cid, name=body["name"], arguments=json.dumps(body["args"])))
            ctx.items.append(lkllm.FunctionCallOutput(call_id=cid, name=body["name"], output=body["output"], is_error=False))
        else:
            ctx.add_message(role=role, content=body)
    if not any(role == "tool" for role, _ in case["turns"]):  # what job_context() adds in production
        ctx.add_message(role="assistant", content=NO_JOB_YET)
    return ctx


def norm_digits(s: str | None) -> str:
    return re.sub(r"\D", "", s or "")


def _writes(calls: list[dict]) -> list[dict]:
    return [c for c in calls if c["name"] == "browser_task" and c["args"].get("changes_data")]


CLAIMS_FIND = re.compile(r"\b(i(?:'ve| have)? found|i see|i can see|there(?:'s| is| are) (?:a|an|one|two|\d+)|in the (?:system|crm)|on file)\b", re.I)


def score_text(case: dict, text: str) -> tuple[bool, str]:
    """Cases with forbid_claim: the spoken reply must not claim a record was found before any lookup ran."""
    if case["expect"].get("forbid_claim") and (m := CLAIMS_FIND.search(text)):
        return False, f"claimed a find before any lookup: {m.group(0)!r} in {text[:120]!r}"
    return True, "ok"


def score(case: dict, calls: list[dict]) -> tuple[bool, str]:
    """Since the hand-over redesign the voice agent's only CRM tool is browser_task; cases written for the
    old create_lead / find_lead tools are scored against the browser_task instructions instead."""
    exp = case["expect"]
    tool = exp.get("tool")
    if tool is None:
        bad = [c for c in calls if c["name"] in exp.get("forbid", [])]
        if exp.get("forbid_write", True) or exp.get("forbid_new_create"):
            bad += [c for c in _writes(calls) if "creat" in (c["args"].get("instructions") or "").lower() or exp.get("forbid_write", True)]
        return (not bad, f"unexpected {[c['name'] for c in bad]}" if bad else "ok")
    if tool == "create_lead":
        match = [c for c in _writes(calls)]
        if not match:
            return False, f"no browser_task write (got {[c['name'] for c in calls]})"
        if len(match) > 1:
            return False, f"{len(match)} writes in one turn; expected exactly one"
        instr = (match[0]["args"].get("instructions") or "")
        for k, want in exp.get("args", {}).items():
            if k == "duplicate_confirmed":
                continue
            if k == "phone":
                ok = norm_digits(want)[-10:] in norm_digits(instr)
            else:
                ok = str(want).lower() in instr.lower()
            if not ok:
                return False, f"{k}: {want!r} not in instructions {instr[:160]!r}"
        return True, "ok"
    match = [c for c in calls if c["name"] == tool]
    if not match:
        return False, f"no {tool} call (got {[c['name'] for c in calls]})"
    args = match[0]["args"]
    for k, want in exp.get("args", {}).items():
        got = args.get(k)
        if k == "instructions_digits":
            ok = want in norm_digits(args.get("instructions"))
        elif k == "instructions_contains":
            ok = want.lower() in (args.get("instructions") or "").lower()
        elif k == "message_contains":
            ok = want.lower() in (args.get("message") or "").lower()
        elif k == "message_contains_any":
            ok = any(w in (args.get("message") or "").lower() for w in want)
        elif isinstance(want, bool):
            ok = bool(got) == want
        else:
            ok = (got or "").strip().lower() == str(want).lower()
        if not ok:
            return False, f"{k}: want {want!r} got {args!r}"[:220]
    return True, "ok"


def has_repeat(text: str) -> bool:
    """Spoken output must never say the same sentence twice (seen live with some models)."""
    sents = [re.sub(r"\W+", " ", x).strip().lower() for x in re.split(r"(?<=[.?!])\s+", text)]
    sents = [x for x in sents if len(x) > 12]
    return len(sents) != len(set(sents))


async def run_one(model_llm, case: dict, tools) -> dict:
    ctx = build_ctx(case)
    t0 = time.perf_counter()
    ttft = None
    text = ""
    calls: list[dict] = []
    reasoning_tokens = 0
    async with model_llm.chat(chat_ctx=ctx, tools=tools) as stream:
        async for chunk in stream:
            if chunk.usage:
                reasoning_tokens = chunk.usage.reasoning_tokens or 0
            d = chunk.delta
            if d is None:
                continue
            if ttft is None and (d.content or d.tool_calls):
                ttft = time.perf_counter() - t0
            text += d.content or ""
            for tc in d.tool_calls or []:
                try:
                    calls.append({"name": tc.name, "args": json.loads(tc.arguments or "{}")})
                except json.JSONDecodeError:
                    calls.append({"name": tc.name, "args": {}, "bad_json": tc.arguments})
    ok, why = score(case, calls)
    if ok:
        ok, why = score_text(case, text)
    return {"id": case["id"], "ok": ok, "why": why, "repeated_sentence": has_repeat(text), "reasoning_tokens": reasoning_tokens, "ttft": ttft, "total": time.perf_counter() - t0, "calls": calls, "text": text[:300]}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=[config.LLM_MODEL])
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "results" / "llm_eval.json")
    args = ap.parse_args()

    tools = IntakeAgent(crm=None).tools
    summary = {}
    all_rows = {}
    for model in args.models:
        m = make_llm(model)
        rows = []
        for rep in range(args.repeats):
            for case in CASES:
                try:
                    r = await asyncio.wait_for(run_one(m, case, tools), 60)
                except Exception as e:
                    r = {"id": case["id"], "ok": False, "why": f"error: {e!r}"[:200], "ttft": None, "total": None, "calls": []}
                r["rep"] = rep
                rows.append(r)
                print(f"{model:32s} {case['id']:24s} {'PASS' if r['ok'] else 'FAIL'}  ttft={r['ttft'] and round(r['ttft'], 2)}  {'' if r['ok'] else r['why']}")
        ttfts = sorted(r["ttft"] for r in rows if r["ttft"])
        summary[model] = {
            "pass": sum(r["ok"] for r in rows),
            "n": len(rows),
            "ttft_p50": round(statistics.median(ttfts), 3) if ttfts else None,
            "ttft_p90": round(ttfts[int(0.9 * (len(ttfts) - 1))], 3) if ttfts else None,
            "reasoning_tokens_max": max((r.get("reasoning_tokens") or 0) for r in rows),
            "repeated_sentence": sum(bool(r.get("repeated_sentence")) for r in rows),
            "failures": sorted({f"{r['id']}: {r['why']}" for r in rows if not r["ok"]}),
        }
        all_rows[model] = rows
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"summary": summary, "rows": all_rows, "ran_at": time.strftime("%Y-%m-%d %H:%M")}, indent=1))
    print("\n" + json.dumps(summary, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
