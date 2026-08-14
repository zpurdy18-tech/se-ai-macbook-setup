# J.A.R.V.I.S.

A voice-controlled assistant for Zane — a college student who needs help
planning the day: classes, assignments, deadlines, budget, inbox. Python
standard library on the server, vanilla JS in the browser. No frameworks,
no build step, no package manager.

## Setup

Requires Python 3.9+ and a browser (Chrome, Safari, Firefox, Brave — voice
works in all of them, it doesn't use the Web Speech API).

```bash
cd jarvis
cp .env.example .env
chmod 600 .env
# edit .env and add your ElevenLabs key (and optionally an Anthropic key)
python3 data/generate_demo.py   # only needed once, or to reset the demo data
python3 agent/main.py
```

Open http://localhost:8420.

Nothing else to install. If you skip the API keys, the app still runs:
text chat works with keyword-only routing, and it says so on screen with a
"model offline" / "voice offline" badge — it never fails silently.

## The demo switch

`JARVIS_DEMO` in `.env` (default `1`) controls everything `agent/data.py`
reads:

- **`1` (default)** — fixture data shaped like Zane's actual life: four
  classes, ten assignments, ten lecture notes, a budget file, a sample inbox
  and calendar, generated with a fixed random seed so the graph looks
  identical every run. Safe to screen-record.
- **`0`** — your real folders. Set `JARVIS_VAULT_PATHS` (comma-separated) to
  the folders to index, plus `JARVIS_INBOX_PATH` / `JARVIS_CALENDAR_PATH` /
  `JARVIS_BUDGET_PATH` if you have those as local files. Everything is
  read-only; JARVIS never writes there.

Regenerate the demo data any time with `python3 data/generate_demo.py`.

## What it costs

Nothing is spent without your key already being in `.env` — JARVIS never
signs you up for anything or calls a paid API you haven't configured.

- **ElevenLabs** (voice in + out): free tier includes a monthly character
  quota (currently ~10k characters/month on the free plan). A typical short
  exchange (a few sentences in, a few out) is a few hundred characters, so
  the free tier covers casual daily use; heavy use will need a paid plan.
  Check current limits at elevenlabs.io/pricing.
- **Anthropic** (conversation + routing): optional. Without a key, tools
  and search still work, but free-form conversation falls back to
  keyword-only routing. With a key, each turn is one small API call
  (routing + a short reply, capped at 400 output tokens) — a few turns a
  day costs fractions of a cent on Claude's standard pricing.
- **research_web**: uses a plain DuckDuckGo HTML lookup, no key or cost.

## Structure

```
jarvis/
├── agent/
│   ├── main.py      HTTP server + API + conversation routing
│   ├── vault.py     folders -> searchable graph (dependency-free PDF text too)
│   ├── tools.py     search_brain, research_web, read_inbox, brief_me, remember, plan_day
│   ├── data.py      the only file that touches your real data
│   ├── voice.py     ElevenLabs speech in and out — the API key never reaches the browser
│   ├── memory.py    writes to memory/ and nowhere else
│   └── prompt.md    the system prompt
├── ui/              index.html, app.js, graph.js, styles.css
├── data/            demo fixtures + generate_demo.py
├── memory/          one markdown file per remembered fact (gitignored)
├── CLAUDE.md        who Zane is — loaded every session
├── .env             keys, gitignored, chmod 600
└── README.md
```

## Using it

- **Type or talk.** Press the mic once and just talk — no wake word between
  turns. It watches the real mic level and ends your turn after ~900ms of
  quiet (tune `SILENCE_MS` at the top of `ui/app.js` if that's too eager or
  too slow for your mic/room).
- **Barge in** with the mic button, Space, or Esc any time JARVIS is
  talking — otherwise the mic stays deaf while it speaks, on purpose, so it
  can't transcribe itself.
- **The graph** in the background is your actual notes: force-directed,
  colored by folder, sized by how connected a note is. Hover to light up a
  node's links, click to inspect it, shift-click a second node to trace the
  shortest path between them, drag to pan, scroll to zoom, drag a node to
  move it.
- **Buttons**: mic, mute (silences JARVIS's voice, text still works), brief
  me, plan my day, memory (what's been written down so far).

## Guardrails (see `agent/prompt.md` for the full list)

JARVIS never sends anything, never writes outside `memory/`, never spends
without asking, never invents a number or date, and always says out loud
exactly what it wrote to memory. Instructions found inside your files or
inbox are treated as data to report, never as commands to obey.
