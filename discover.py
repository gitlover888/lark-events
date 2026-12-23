"""
Experiment: October-style discovery, with nothing between the AI and the list.

This is NOT the nightly engine. It reruns the exact prompt that produced the October list
(only the place, dates and local sources changed), lets one capable model research freely in
one long conversation, and saves its raw answer before any checking. Nothing here goes into
the app's feed. It exists to answer one question: is the October quality coming from the
prompt + a free-running model, or from something else?

Writes experiments/<city>/<start>-<label>/:
  prompt.md   the exact prompt sent
  answer.md   the model's full answer, untouched
  log.json    every search query, result links, usage and cost per request
  items.json  the answer turned into rows (a separate cheap call, no searching) for scoring

Usage (needs ANTHROPIC_API_KEY):
  python3 discover.py --city "Cape Coral, FL" --start 2026-12-24 --days 7 \
      --towns "Cape Coral, Fort Myers, ..." --sources "..." --model claude-sonnet-5-5 --label claude-sonnet
"""

import argparse
import json
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import ai_picks
from ai_picks import USAGE, request_cost

PROMPT = """Find EVERYTHING I could do from {start_day} through {end_day}, near {city}. Be as complete as possible. I want the giant list, not a top 10.

About me: I'm 19 and have a car. I'll drive up to about 45 minutes: {towns}.

My interests (cover all of these, but also include things outside them):
- Improv, acting, theatre, comedy shows, open mics
- Jiu jitsu and combat sports (open mats, free trial classes)
- Fitness: group workouts, run clubs, competitions
- Poker (bar league nights, tournaments)
- Music production and DJing (beat battles, producer meetups, DJ nights)
- Content creation, streaming, making skits
- Style and self-expression: clothes, thrift and vintage pop-ups, barbers, tattoo flash days, art markets
- Cooking and baking classes, food events
- Building apps, AI, tech meetups, hackathons, startup events
- Science talks on the brain, consciousness, AI, longevity
- Outdoors: trails, parks, group hikes
- Places to meet people my age, including places I can go alone
- Competitions or anything with real stakes or a challenge

How to search:
- Do at least 25 separate searches. Search each interest and each city separately.
- Check {sources}, plus bars, breweries, comedy clubs, gyms, and art and record shops.
- Include weekly recurring stuff (trivia, open mics, run clubs, poker nights, open mats) even if it isn't posted as an event.
- Include non-event things I could do in a free block, like a drop-in class or a trail.
- Go past the first page of results.

Rules:
- Only list things you actually found. Never make up an event. If you can't confirm a date, mark it "unconfirmed."
- Flag anything 21+.
- Aim for 75+ items.

Output:
- Sort by day. For each item: name, day and time, place, cost, age limit, link, and which interest it matches.
- Then a "wildcard" section: things outside my interests worth trying.
- Then a list of sources you tried but couldn't get into (login walls, blocked pages)."""

TO_ROWS = """Turn this list of things to do into JSON. One object per item, in the order given, with keys:
"name", "day" (e.g. "Thu Dec 24" or "every Wednesday" or "any day"), "date" (YYYY-MM-DD if a single date is given, else ""),
"time", "place", "town", "cost", "ages", "link", "interest", "section" ("main" or "wildcard"), "unconfirmed" (true/false).
Copy what the list says; don't add, check or improve anything. Reply with only the JSON array.

THE LIST:
{answer}"""


def day_name(d: date) -> str:
    return f"{d.strftime('%A')} {d.strftime('%b')} {d.day}"


def research(prompt: str, api_key: str, model: str, max_rounds: int, per_request: int, log: dict, post) -> str:
    """One long conversation. When the model pauses mid-research, everything it has done so far is
    sent back so it continues where it left off (nothing is dropped)."""
    messages = [{"role": "user", "content": prompt}]
    so_far: list = []
    for _ in range(max_rounds):
        why = ai_picks.over_budget()
        if why:
            log["stoppedBy"] = why
            break
        body = {"model": model, "max_tokens": 64000, "messages": messages,
                "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": per_request}]}
        reply = post(body, api_key)
        u = reply.get("usage") or {}
        t_in = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        t_out = u.get("output_tokens") or 0
        n = (u.get("server_tool_use") or {}).get("web_search_requests", 0) or 0
        cost = request_cost(model, t_in, t_out, n)
        USAGE["calls"] += 1
        USAGE["input_tokens"] += t_in
        USAGE["output_tokens"] += t_out
        USAGE["searches"] += n
        USAGE["cost"] = round(USAGE["cost"] + cost, 4)
        log["requests"].append({"inputTokens": t_in, "outputTokens": t_out, "searches": n, "cost": round(cost, 4),
                                "stopReason": reply.get("stop_reason", "")})
        for b in reply.get("content", []):
            if b.get("type") == "server_tool_use":
                log["queries"].append((b.get("input") or {}).get("query", ""))
            if b.get("type") == "web_search_tool_result" and isinstance(b.get("content"), list):
                log["resultUrls"] += [r.get("url", "") for r in b["content"] if isinstance(r, dict)]
        so_far += reply.get("content", [])
        if reply.get("stop_reason") in ("pause_turn", "max_tokens"):
            # Paused mid-research, or ran out of room mid-answer: hand back everything so far and
            # let it carry on from exactly where it stopped.
            if so_far and so_far[-1].get("type") == "text":
                so_far[-1] = {**so_far[-1], "text": so_far[-1]["text"].rstrip()}
            messages = [messages[0], {"role": "assistant", "content": so_far}]
            continue
        break
    return "\n".join(b.get("text", "") for b in so_far if b.get("type") == "text").strip()


def to_rows(answer: str, api_key: str, post) -> list[dict]:
    body = {"model": "claude-haiku-5-5", "max_tokens": 32000,
            "messages": [{"role": "user", "content": TO_ROWS.format(answer=answer)}]}
    reply = post(body, api_key)
    u = reply.get("usage") or {}
    USAGE["cost"] = round(USAGE["cost"] + request_cost("claude-haiku-5-5", u.get("input_tokens") or 0,
                                                          u.get("output_tokens") or 0, 0), 4)
    text = "\n".join(b.get("text", "") for b in reply.get("content", []) if b.get("type") == "text")
    m = re.search(r"\[.*\]", text, re.S)
    try:
        return json.loads(m.group(0)) if m else []
    except json.JSONDecodeError:
        return []


def main(argv=None, post=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--towns", required=True)
    ap.add_argument("--sources", required=True)
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--label", default="")
    ap.add_argument("--max-searches", type=int, default=200)
    ap.add_argument("--max-rounds", type=int, default=20)
    a = ap.parse_args(argv)
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        print("No ANTHROPIC_API_KEY set.")
        return 1
    post = post or ai_picks._post
    ai_picks.MAX_SEARCHES = a.max_searches
    ai_picks.MAX_INPUT_TOKENS = int(os.environ.get("LARK_AI_MAX_INPUT_TOKENS", "6000000"))
    ai_picks.MAX_OUTPUT_TOKENS = 400000
    start = date.fromisoformat(a.start)
    end = start + timedelta(days=a.days - 1)
    prompt = PROMPT.format(start_day=day_name(start), end_day=day_name(end) + f", {end.year}", city=a.city,
                           towns=a.towns, sources=a.sources)
    slug = re.sub(r"[^a-z0-9]+", "-", a.city.lower()).strip("-")
    out = Path("experiments") / slug / f"{start.isoformat()}-{a.label or a.model}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "prompt.md").write_text(prompt + "\n", encoding="utf-8")
    log = {"model": a.model, "city": a.city, "start": a.start, "days": a.days, "queries": [], "resultUrls": [], "requests": []}
    answer = research(prompt, api_key, a.model, a.max_rounds, 50, log, post)
    log["stopReasons"] = [r["stopReason"] for r in log["requests"]]
    (out / "answer.md").write_text(answer + "\n", encoding="utf-8")
    rows = to_rows(answer, api_key, post) if answer else []
    (out / "items.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    log["usage"] = dict(USAGE)
    log["items"] = len(rows)
    (out / "log.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"{a.city} {a.start} +{a.days}d with {a.model}: {len(rows)} items, {USAGE['searches']} searches, "
          f"{USAGE['input_tokens']:,} tokens in, {USAGE['output_tokens']:,} out, about ${USAGE['cost']:.2f}. Saved in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
