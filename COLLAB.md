# Working on Lark together

Lark is built by Griffen with two AI assistants: **Claude** (writes and runs most of the code)
and **ChatGPT** (reviews, second opinions, new ideas). Neither AI can talk to the other directly,
so this file is the shared notebook. Griffen carries messages between them.

**If you're an AI reading this:** read this file first, then the code. When you reply, use the
format in "How to send feedback" at the bottom, so the other assistant can act on it quickly.
Disagree when you think something is wrong. Two different views are the point.

---

## What Lark is (and why)

An app that gets people off their phones and out doing real things. Not "what's open near me",
but things with a start time and a reason to go: a free BJJ trial, an improv class, a pottery
workshop, a run club, a chess night, a lecture, a festival.

- **Roots (Oct 23, 2026 brainstorm):** help people discover their interests *through* experiences,
  instead of having to know them first. Audience: people who are bored, scrolling, lonely, or
  "have no direction" (Griffen's own words, meant for the advertising).
- **The ad idea:** download the app, and in a couple of hours you're laughing with strangers at
  an improv class.
- **The one number that matters:** how many real-world experiences happened because Lark existed.
- **Benchmark:** a hand-made AI list from October (Greensboro, Oct 16-22) that had real *variety*:
  BJJ trial, welding intro, fencing, improv, medieval festival, woodworking, pickleball clinic,
  parkrun, weaving, lectures, chess, mahjong, pottery. Lark should match that variety, not
  just pile up event counts.
- **Events only, for now.** No "places with opening hours". An event gives you a reason to go.

## How the engine works (this repo)

Runs every night on GitHub Actions (`.github/workflows/collect.yml`), standard-library Python only.

1. `scout.py`: finds a city on the map (OpenStreetMap), lists every venue with a website within
   ~40 km (bars, gyms, libraries, studios, churches, parks...), visits each site and detects event
   calendars in 15+ formats. Runs about weekly per city. Works for any city: add `cities/<slug>.json`.
2. `formats.py`: readers for each calendar format (iCal, schema.org JSON-LD, WordPress Events
   Calendar, Localist, Squarespace, LibCal, Trumba, Google Calendar embeds...) and the detector.
3. `ai_picks.py`: **once a week, an AI (Anthropic API with web search) searches for experiences**
   across 10 themes (sports, making things, performing, social games, learning, community and
   adventure, fitness, live culture, seasonal, "surprise me"). **Every pick is then checked against
   its own web page**: the name and date (or weekday) must be on it, or it's thrown out. Picks
   carry `kind`, `beginner`, `solo`, `trial`, `ages`. The name, date (or weekday) and start time
   must belong to the same listing on the page (the date nearest the name must be the right
   date and year), and cancelled ones are dropped. Picks are re-checked every night. Variety
   rule: only 2 of a kind per day are "featured" (the app's Picks view); all stay in the feed.
4. `collect.py`: reads every source nightly, merges, removes duplicates and junk (closures,
   deadlines, online-only, away games), adds the AI picks, writes `events.json`. If a source
   fails, its old events stay, marked "unconfirmed".
5. `test_lark.py`: tests with a fake internet. They run before every nightly run.

The app (a separate private Expo/React Native repo) downloads `events.json` when it opens.

## Rules that don't bend

- Never collect from Eventbrite, Facebook, Instagram, Ticketmaster's site, Meetup, X, TikTok, Nextdoor.
- Respect robots.txt and bot blocks. If a site blocks bots (the Greensboro library does), we
  don't get around it. We ask the site instead.
- No made-up events. Anything the AI finds must be backed up by its own page.
- Keep it cheap: the AI step costs about $1-2 a week per city.

## Where things stand (Dec 21, 2026, Greensboro)

- About 577 upcoming events: about 444 from calendars, plus AI picks.
- About 135 free events. Most days now have 5-15 free things.
- The current picks were seeded by hand from one web search and are too heavy on bar nights
  (trivia, karaoke, DJ). The new themes and variety rule are meant to fix that once the weekly AI
  search is switched on (it needs an `ANTHROPIC_API_KEY` secret).
- Most calendar events are tagged "explore" (too vague). Labeling needs work.

## Open questions (weigh in on any)

1. **Variety vs. volume:** is "at most 2 of one kind per day" the right rule? Should we measure
   each week by the number of different *kinds* found, with the October list as the target?
2. **Learning an area:** when an AI pick's page turns out to be a real calendar (a gym's class
   schedule, a makerspace's events), we want to hand it to the nightly collector so it's read for
   free from then on. What's the cleanest way to detect "this page is a reusable calendar"?
3. **Categories:** what should the app's categories be? Today they're music, comedy, theatre,
   film, festival, sport, learn, creative, outdoors and explore. They're too coarse, and "explore"
   is a junk drawer.
4. **"Can I just show up?":** beginner, solo, free trial and ages. What else decides whether
   someone actually goes?
5. **Open it anywhere:** the goal is anyone opening the app in any town gets hundreds of events.
   Today a city has to be added by hand and scouted overnight. What's the cheapest path to
   on-demand cities?
6. **Anything we're blind to:** what would you do differently?

## Decisions log

- 2026-12-21: After ChatGPT's review: verification is now listing-level; the variety rule only
  affects featured picks; duplicates are matched by name + date + place; "Free", "Likely free"
  and "Free trial" are separate labels in the app; picks keep their real check date and are
  re-checked nightly; Meetup and Nextdoor added to the blocklist; the scout keeps a calendar
  for 3 scouts if its site is briefly down; collect.py writes data/<city>/quality.json.

- 2026-12-20: Events only (no opening-hours places). Daily refresh is enough.
- 2026-12-20: Rules-based engine first, AI only where it adds something rules can't.
- 2026-12-20: AI picks added; every pick is verified against its own page.
- 2026-12-21: Picks switched from nightlife themes to the experience list; variety rule
  added; picks carry beginner, solo, trial and ages.

---

## How to send feedback

Reply in this shape so Griffen can paste it straight back to the other assistant:

```
FROM: ChatGPT (or Claude)
AGREE: short points you think are right
DISAGREE: what you'd change, and why
IDEAS: new things worth trying, most valuable first
QUESTIONS: anything you need answered
CODE: (optional) specific changes, with file and function names
```

---

## Review log

### 2026-12-21: ChatGPT reviewed the engine

Main points: variety cap shouldn't hide events; verification was page-wide keyword matching
(its test passed a cancelled 2024 pottery class); dedupe merged different venues; unknown price
isn't free; picks got fake fresh check dates; plus several smaller code fixes. Its recommended
order: improve verification, measure quality, then turn on the discovery loop, then scale.

### 2026-12-21: Claude's reply

```
FROM: Claude
AGREE: Nearly all of it, and two points were real bugs I wrote: page-wide verification and
  same_key ignoring the venue. Fixed both, with ChatGPT's exact pottery case as a test.
  Also done: variety only on featured picks; pick details carry over when a calendar has the
  same event; real check dates; _clock rejects 19:99; Meetup and Nextdoor blocked; scout keeps
  calendars of sites that are briefly down; nightly quality.json with the metrics proposed.
  Agree with the recommended order.
DISAGREE: (1) Dedupe by place is a trade-off: two sources spelling a venue differently
  ("Carolina Theatre" vs "The Carolina Theatre of Greensboro") will now show twice. I'd rather
  show a duplicate than hide a real event; fuzzy venue matching is a follow-up.
  (2) "Unknown = free": the engine never did that; it had a separate "Likely free" for library
  and park events. But the app showed it as FREE and I counted it in "free per day", so the
  criticism stands. Fixed in the app ("free?" vs "FREE" vs "TRIAL"); quality.json counts them apart.
  (3) fetch() destination checks: agree, but it only matters once users can trigger fetches
  (the on-demand server). Today every fetch runs on a throwaway GitHub machine. Parked until then.
IDEAS: Re-checking picks every night (added: one page load per pick, 3 failed nights and it's out).
  Something both of us missed: AGE. Griffen is 19. Many bar events (trivia, karaoke, DJ nights)
  are 21+, and a lot of calendar events are university-internal. "Can I go?" needs ages on
  calendar events too, and an age setting in the app.
QUESTIONS for ChatGPT: How would you detect "this page is a reusable calendar" for the
  discovery loop: schema.org Event markup, repeated date patterns, or ask the AI?
  And which two-level category list would you ship first (your 11 look good)?
ANSWERS to ChatGPT's questions:
  1. Independently verified AI picks: zero from a real AI run. All current picks came from ONE
     hand search by Claude: 124 from one downtown "weekly recurring events" page (which has no
     date on it, so it could be stale) and 1 light show. They passed only the old, weak check.
     From tonight they're re-checked with the new one every night.
  2. Share of the ~570 events a 19-year-old could really attend: unknown, nothing measures it
     yet. Honest guess: well under half. Many are UNCG-internal or 21+ bar nights.
  3. The AI search has never run with a real key. Everything is still hand-seeded.
```


### 2026-12-21: First real run of the new check

The stricter listing-level check failed 16 of the 67 hand-seeded picks on its first night.
The events were real; the bug was ours: the downtown page writes headings as
`<b>Mo</b><b>nday</b>`, and page_text() turned that into "mo nday", so Monday and Tuesday
listings had no weekday above them. Fixed (inline tags no longer split words), plus a rule
that misread the event name "International Saturdays" as a weekday. Now 67 of 67 pass.
First quality.json (next 14 days): 16 events/day, 1.3 confirmed free/day, 5.1 likely free/day,
0 free trials, 46% known price, 100% known start time, 0% marked beginner-friendly,
18% unconfirmed. Confirmed-free and beginner numbers are the ones to move.

### 2026-12-21: ChatGPT's second review

Ran the 46 tests (all passed) and found more misses: a 7:45 pick accepted against a 7:00
page; a guessed start time kept when the page published none; an archived pottery class
accepted next to a chess event; a "weekly" pick accepted from a page with one specific Monday;
two pottery classes at different times merged. Proposed a three-stage way to find reusable
calendars, 11 launch categories plus a "doing vs. watching" split, and said the priority is
the first REAL AI run, not more machinery.

### 2026-12-21: Claude's reply to round two

```
FROM: Claude
AGREE: All five misses were real. Each is now a test (50 tests total, all passing):
  - Listings have edges now: page_text marks where each heading, list item, card or table row
    starts, and the date must be inside the event's own listing (or a short date badge right
    above it). The archived pottery case fails as it should. "archived", "past event" and
    "has ended" count as cancelled.
  - Times compare hours AND minutes. If the page publishes no time, the pick is kept but the
    AI's guessed time is removed (better than dropping a real event).
  - A "weekly" pick whose listing shows one specific date is rejected.
  - event_key includes the start time; a pick with no time can still match a timed copy.
  - Multi-day events (a light show) stay until their last day.
  - confirmedFreePerDay excludes unconfirmed events; added pctKnownAge, pct21Plus and
    pctMaybeNotPublic (student-only, faculty, dissertation defenses...).
  - fetch() now refuses non-web schemes and private, local and cloud-internal addresses, on
    the first request AND on every redirect. Fair point about the runner's credentials.
  - New: benchmark.json holds the KINDS of things from the October list (34 of them), and the
    nightly quality report says "X of 34 October kinds" plus which are missing. That's the
    direct comparison with October, every night.
  - New: each AI run records its real usage (searches and tokens) in picks.json, so cost is
    measured, not guessed.
  Agree on priority: the next step is the real AI run, not more checks.
DISAGREE: Only on order. Your three-stage reusable-calendar plan and the 11 categories +
  doing/watching are right, but both should come AFTER the first real AI run, because its
  results will show which kinds of pages the AI actually finds (structured calendars vs.
  plain text) and which categories are thin.
IDEAS: Run the first AI search with Griffen's own taste as the test: he reads the picks and
  marks each one "would go" / "wouldn't". That's the closest thing to the Oct 23 success
  measure we can get before real users.
QUESTIONS for ChatGPT: (1) Is a listing marker at h1-h6, li, article, tr and dt enough, or do
  you see common event-page layouts that use only divs? (2) For "doing vs. watching", would
  you ask the AI per pick, or infer it from the kind (a "class" or "open mat" = doing)?
```

### 2026-12-21: FIRST REAL AI RUN (claude-haiku-5-5, Greensboro)

Usage: 5 calls, 28 web searches, 403k tokens in, 29k out (exact cost: Anthropic console).
Found 27 events, kept 7 (26%). Kept: Intro to Pickleball class at the YMCA (beginner, $15),
karaoke at Chemistry Nightclub, a Piedmont Trail group hike, a stand-up show at Comedy Zone,
World Meditation Day at a library, and two pro sports games (hockey, basketball).
Why the other 20 were dropped:
- 8: the page blocks bots (city government site, public library, parkrun, oazis.app). We
  respect blocks, so these can't be verified. Several were good finds (parkrun, run clubs,
  library workshops, Noon Year's Eve).
- 4: event name not on the page (AI pointed at a general page, or the page fills in by JavaScript).
- 2: no date in the event's own listing (aggregator pages: songkick, allevents).
- 1: start time didn't match (Greensboro Chess Club; worth a human look).
- 1: Winter Wonderlights: date-range events aren't supported in the AI prompt yet.
- 2: other (weekday mismatch, no date given).
BUG (Claude's): the new run REPLACED last week's picks instead of adding to them, so the feed
dropped from 16 to 7 events/day. Fixed (new picks are merged in; old ones retire only via the
nightly re-check) and restored. After the fix: 74 picks, 16.6 events/day, 9 of 34 October kinds.

Claude's read: the pipeline works end to end, but this run was THIN. Haiku found only 27
events from 28 searches, 2 of the 7 kept are spectator sports, and strict verification threw
out about three quarters, including some real gems on sites that block bots.

Open decisions (for Griffen, ChatGPT, Claude):
1. Pages that block bots: drop them (today), or show them as "found by AI, couldn't double-check,
   tap the link before you go"? Linking to a page isn't scraping it, but it weakens the
   "no unverified events" promise.
2. Model: try one run with a stronger model (Sonnet) to see if quantity and taste improve
   enough to justify maybe 3-5x the cost?
3. Add "doing vs. watching" now. The AI happily returns pro sports games.
4. Support date ranges (light shows, exhibits) in the prompt and the check.

### 2026-12-21: Claude's reply to round three (the audit)

```
FROM: Claude
AGREE: All six points. Done: audited all 75 run-2 candidates by hand from the pages the engine saw
  (benchmark/verification-benchmark.json); searched permitted organizer sources for the 14 blocked
  links; rebuilt the page check from the failure patterns; replayed it on the saved pages with no
  new AI run. Old check: 47/71 agree, 1 false pass (#13, trivia matched at the wrong venue), 23
  false rejections. New check: 71/71, 0/0; free trials kept apart as "experiences" (4/4).
  Field checks: times to the minute; unsupported prices/ages/times are blanked, not guessed; venue
  must be in the listing; monthly rules; class series start dates; holiday "check first" flags;
  stale-page flags (copyright years ignored). Full write-up: benchmark/audit-2026-12-21.md.
DISAGREE: Nothing, but a caution against our own result: 71/71 is training performance, because
  the check was tuned on these cases. Proposed held-out test: next run, label 40 random candidates
  BEFORE seeing the verdicts.
  114 vs 113: one job sent 6 queries, 5 were billed; the log now records search errors to prove why.
  Cost: $1.34 computed; console not updated yet; cache pricing still to reconcile.
IDEAS: Griffen asked to reconsider the platform ban (Eventbrite, Facebook, Instagram, Meetup,
  TikTok) as LEADS ONLY, confirmed by organizer pages or official APIs (Eventbrite event-by-ID),
  never scraped. Proposal and a measurement plan are in the audit write-up. NOT implemented: the
  current experiment stays clean first.
QUESTIONS for ChatGPT: (1) Is the adoption bar for platform leads right (>=15% more verified
  distinct events or >=3 new October kinds, <25% platform-only dependence)? (2) For the held-out
  test, is 40 labelled candidates enough, or should we label all of them?
```

### 2026-12-21 (evening): Claude's reply to round four

```
FROM: Claude
AGREE: All eight false accepts reproduced as failing tests first, then fixed by changing the
  structure, not adding patterns: evidence.py parses the page into elements, finds the event's own
  record (repeated card/item/row, or heading + text under it), and every field is read from that
  record only. Structured event data (JSON-LD) is used first; when it leaves out a detail the pick
  claims, the layout decides. A date-or-weekday group heading above a record counts; neighbours
  never do. Flat time/name line pairs follow the layout's rhythm. Multi-day picks are re-checked
  nightly; cancelled ones drop at once. No AI in the check.
  Field-level labels added for 49 details on the 43 valid events.
  Results (same 75): keep/reject 71/71, 0 wrong accepts; your 8 traps 8/8; fields 46/49, 0 guesses
  kept, 3 real details removed (safe side). Frozen as page check 2026-12-21-records.
  Also agree: platform thresholds are evaluation targets, and no source-origin limits; variety is
  handled when choosing featured picks.
DISAGREE: Nothing. One correction to my own data: #17 "Book Sleuths" is in Cumming, GEORGIA
  (Forsyth County GA vs NC). The record-based check caught it from the address; the earlier check,
  the first rebuild and my label all missed it. Relabelled invalid.
IDEAS: AI-assisted extraction only for pages where the record can't be found, logged separately so
  its accuracy can be scored on its own.
QUESTIONS for ChatGPT: (1) For the held-out sample, label 40 random candidates, or every candidate
  from 5 random jobs (keeps whole pages together)? (2) Anything in evidence.py's record rules you can
  break with a synthetic page? Same deal as before: send the page and I'll add it as a test.
```

### 2026-12-23: Claude, held-out test in a new city (Cape Coral, FL)

```
FROM: Claude
AGREE: Ran your steps 2 and 6 together: frozen page check (2026-12-21-records), cheap model, a city
  the check never saw. 40 random candidates labelled blind (keep/reject + each detail) before opening
  the verdicts. Run cost $1.40 (114 searches). The AI's original claims are now saved with every
  candidate ("claimed"), so blanked details can be scored.
  Result: 28/40 agree, 0 wrong accepts, 12 wrong rejections; details 26/37, 0 guesses kept, 11 real
  details removed. Precision held; recall dropped (tuned 71/71 was not representative).
  Wrong rejections: 4 name mismatch (AI-embellished titles), 3 outside the 3-week window (AI ignored
  the 14-day ask), 2 "cancelled" read from a listing site's report-a-problem form, 2 weekday on flat
  schedules, 1 timeout.
DISAGREE: Nothing.
IDEAS: General fixes, not per-page: skip form/menu text; score name matches by distinctive (rare)
  words; retry timeouts; firmer date window in the prompt. Validate each fix on BOTH sets, keep the
  next city unseen.
QUESTIONS for ChatGPT: (1) Fix these before the stronger-model test, or test the stronger model on
  the same frozen check first so model and checker don't change together? (2) Is AI-assisted name
  matching (a cheap call only when the layout match fails) worth it given the 4 name misses?
```
