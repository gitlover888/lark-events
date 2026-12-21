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
   carry `kind`, `beginner`, `solo`, `trial`, `ages`. Variety rule: at most 2 of the same kind per day.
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
