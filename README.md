# Hindsight Board

[![CI](https://github.com/gkmanohar/hindsight-board/actions/workflows/ci.yml/badge.svg)](https://github.com/gkmanohar/hindsight-board/actions/workflows/ci.yml)

An agent that remembers every decision a company made and how each one turned out. Before a team starts something new, the board recalls similar past decisions, names the assumptions that failed last time, and forecasts the real duration.

Built for Hack with Hyderabad 4.0 on [Hindsight](https://github.com/vectorize-io/hindsight).

[![Demo video](https://img.youtube.com/vi/Fwr81ZF-FGs/hqdefault.jpg)](https://youtu.be/Fwr81ZF-FGs)

*3:50 demo. Click to watch.*

![Same proposal, without memory and with Hindsight memory](content/images/split_screen_P-A.png)

**Tested on a real company.** 3,867 real software tasks from Software in Partnership (2004 to 2014) are Hindsight memories.
On 865 tasks the method never saw, memory cut the average miss from 7.2 to 6.5 hours, and the method was frozen in git
before that one run. See [Real history](#real-history-a-real-company-and-your-own-team).

![Real history: tested on 865 tasks the method never saw](content/images/real_history.png)

![One real task, T-14247: the estimate said 14h, Hindsight memory said 9.2h, it took 9.9h. The card shows the formula and the 27 past tasks it used](content/images/real_card.png)

## Try it in 2 minutes (no keys)
Saved mode answers from the rehearsal run, with no Groq key and no Hindsight. After the install, it makes no network calls.
Needs Python 3.11+ and Node.js 20+. Works the same on Windows, macOS and Linux.
```bash
pip install -r backend/requirements.txt
python scripts/start_demo.py --offline
```
It installs the page's packages on the first run, starts everything, prints `READY` and opens http://localhost:3000. Ctrl+C stops it. Full live setup: [Run it](#run-it).

## Published content

| What | Link |
|---|---|
| Demo video (3:50) | https://youtu.be/Fwr81ZF-FGs |
| Code | https://github.com/gkmanohar/hindsight-board |
| **Member 1:** article, "I Stopped Letting the LLM Forecast. Hindsight Memory Does It Now." | https://www.linkedin.com/pulse/i-stopped-letting-llm-forecast-hindsight-memory-does-now-manohar-ggubf/ |
| Member 1: LinkedIn post | https://lnkd.in/p/dFqUS4P7 |
| Member 1: Reddit post (r/LLMDevs) | https://www.reddit.com/r/LLMDevs/comments/1ynwg8h/i_stopped_letting_the_llm_forecast_memory_of_past/ |
| **Member 2:** article, "How I Tested Whether My Agent Learns: Replaying 28 Decisions with Hindsight" | https://www.linkedin.com/pulse/how-i-tested-whether-my-agent-learns-replaying-28-donthula-gczsf |
| Member 2: LinkedIn post | https://lnkd.in/p/dUD8S2HS |
| Member 2: Reddit post (r/LLMDevs) | https://www.reddit.com/r/LLMDevs/comments/1ynwt7i/how_i_tested_whether_my_agent_learns_replaying_28/ |

Links still to come are tracked in [`content/SUBMISSION_LINKS.md`](content/SUBMISSION_LINKS.md) as they go live. Article drafts are in [`content/`](content/).

## The problem
Every engineering and product team writes ADRs and post-mortems. Nobody reads them before the next decision. The same failure repeats: no named owner, no spike, a vendor ignored, a launch in freeze week.

## How Hindsight memory is used
![How a forecast is made: Hindsight memory and code produce every number; the model writes the reasons](content/images/architecture.png)

| Hindsight feature | Where | Why |
|---|---|---|
| `create_bank` with mission and disposition | `memory.py: ensure_bank` | The bank acts as a skeptical institutional memory that cites decision IDs |
| `create_directive` | `memory.py: DIRECTIVES` | Forces citations and forbids invented history |
| `retain` with `timestamp`, `document_id`, `tags` | `retain_proposal`, `retain_outcome` | Each decision and its later outcome are separate dated memories linked by ID. The plan carries its conditions as exact tags (`named_owner:`, `spike:`, `key_person_risk:`); only the outcome carries `slip:`, so the replay cannot see a result early |
| `recall` (4 angles, merged; one filtered by `tags`) | `agents.py: gather_evidence` | Shows judges exactly which memories shaped the answer |
| `list documents` (exact tags) | `agents.py: all_profiles, profile_from_tags, reference_class` | Reads each past decision's owner, spike, key-person risk and slip from the tags stored with it, then forecasts from the matching ones. Hindsight rewords the facts it extracts on each load (a fresh load read 9 of 28 decisions wrong from text); tags come back exactly, 28 of 28, in 0.6 s instead of 14 s. Memory loaded before the tags falls back to tag-filtered `recall` of the text |
| tag-filtered `recall` for incidents | `agents.py: incident_history` | On time is not safe: finds the incidents of cited and matching decisions |
| the same profiles, grouped and counted | `agents.py: patterns_from_recall` | Failure patterns across 28 decisions, every number traceable to decision IDs, no LLM call |
| `delete_document` | `memory.py: forget` | Removes every taught note after a rehearsal, including one that finished loading late |
| document `PATCH` with `add_tags` | `memory.py: add_tags`, `main.py: seed` | Adds the exact tags to memory loaded before they existed, without reading the text again (no LLM requests): 56 documents in 12 s |
| operation cancel | `memory.py: cancel_queued` | A note still queued when it is forgotten is cancelled, so it cannot change later forecasts |
| `retain_async` with exact numbers in `tags` (`person:`, `size:`, `est:`, `act:`, `done:`) | `history.py: task_tags`, `Loader` | Every real SiP task, or every row of an uploaded CSV, is one dated memory. The numbers live in tags, so they come back exact |
| `list documents` (tags only), filtered by date | `history.py: memory_tasks, forecast` | The real-company forecast reads its reference class from memory, using only tasks finished before the estimate date. A test shows it equals the frozen, tested method |
| tag-filtered `recall` on the class's `task:` tags | `history.py: recall_evidence` | Shows what Hindsight recalls about the exact past tasks behind each forecast |
| plain `recall`, optionally filtered by `person:` | `history_api.py: recall` | "Ask the memory directly": any question over the real company's tasks, no LLM in the loop |
| `retain` of a finished task's real hours | `history_api.py: record_outcome` | "Record what happened": the next forecast learns from it |
| operations list (pending, processing) | `memory.py: pending, queued_documents` | Load progress, and no task is ever queued twice |
| `reflect` with `response_schema` (paid plan) | `agents.py: advise_with_memory` | Structured forecast with precedents. Turns on with `USE_REFLECT=1` |
| Mental model (paid plan) | `memory.py: patterns` | A failure-pattern model Hindsight keeps current. Turns on with `USE_REFLECT=1` |

**What runs on the free Groq plan.** The demo and the saved answers use `USE_REFLECT=0`: Hindsight's reflect and mental models send about 23,000 tokens per request, and the free plan caps a request at 8,000. On the free plan the board uses Hindsight `retain` and `recall`, and the model reasons over the recalled memories. With a paid Groq plan, set `USE_REFLECT=1` and the same code uses `reflect` and the mental model.

## What it does
1. **Split screen.** Same proposal, one agent without memory, one with Hindsight.
2. **Spell-check for decisions.** Words in the proposal that repeat a past failure get a wavy underline. Hover to see which decision they repeat.
3. **Pre-mortem.** The board writes the post-mortem of the project before it starts, dated to the week it will really finish, with cited causes.
4. **Rewrite it the way that works.** The board rewrites the plan with the conditions that landed on time before, then judges the new plan.
5. **Learning curve.** The replay starts from an empty bank and walks history in date order. It forecasts each outcome before retaining it. A leakage-free backtest. The saved run in `backend/data/replay_cache.json` is real: Hindsight 1.3.2 and Groq gpt-oss-20b, 28 decisions, 25 minutes, about 56 model requests and 56 retains.

   | Average miss in weeks | First 8 decisions | Last 8 decisions | All 28 |
   |---|---|---|---|
   | With memory (saved run) | 2.25 | 1.38 | 2.04 |
   | With memory (second run, same code) | 2.9 | 1.24 | 2.02 |
   | Without memory | 2.75 | 3.62 | 3.21 |
   | Team's own estimate | 2.25 | 3.88 | 3.21 |

   Two independent runs give the same picture: no better than the team at the start, when memory holds 2 or 3 outcomes, and about a third of the no-memory miss by the end. On-time calibration (Brier score, lower is better): 0.224 and 0.242 with memory, 0.249 without.
   *Fairness note:* the reference class was designed after a first replay on these same 28 decisions, so these runs show the method works on this history; they are not a test on unseen data.
6. **Teach it live.** Add one fact ("Dmitri is on leave in January") and ask again. The note joins the evidence the board reads.
7. **Band room.** `@historian`, `@skeptic` and `@scribe` answer in a Band room from the same Hindsight bank. See [Band agents](#band-agents).
8. **Bring your own.** Paste any proposal and judge it.
9. **A real company, with its evidence.** Forecast a real SiP task from the past tasks in memory, then reveal what happened. Each forecast says how far to trust it: strong, medium or weak evidence, with levels checked on tasks the method never saw.
10. **Test it on your own team.** Upload a Jira or CSV export. The page replays your own past tasks in date order and shows how far your estimates missed against how far memory would have. A loss is shown as a loss.

## Run it
**One command** (Windows, macOS or Linux). You need Docker Desktop running, Node.js 20+, the backend's Python packages (`pip install -r backend/requirements.txt`) and your Groq key in `backend/.env` (copy `.env.example`):
```bash
python scripts/start_demo.py
```
It starts Hindsight in Docker (passing the key through the environment, never on the command line), then the backend and a production build of the page (rebuilt only when the code changed; development mode if the build fails). It queues any memory that is missing and prints a Ready or Not ready checklist. `--offline` runs the saved answers with no Docker, key or internet. `--check` prints the checklist of an app that is already running.

**Or step by step:**
```bash
# 1. Hindsight (Docker). Or use Hindsight Cloud with promo code MEMHACK1218.
export GROQ_API_KEY=...
# Settings tested with a free-plan Groq key (see "Groq free plan" below for why each is needed).
docker run --rm -p 8888:8888 -p 9999:9999 \
  -e HINDSIGHT_API_LLM_PROVIDER=groq -e HINDSIGHT_API_LLM_API_KEY=$GROQ_API_KEY \
  -e HINDSIGHT_API_LLM_MODEL=openai/gpt-oss-120b \
  -e HINDSIGHT_API_LLM_GROQ_SERVICE_TIER=on_demand \
  -e HINDSIGHT_API_RETAIN_LLM_PROVIDER=groq -e HINDSIGHT_API_RETAIN_LLM_API_KEY=$GROQ_API_KEY \
  -e HINDSIGHT_API_RETAIN_LLM_MODEL=openai/gpt-oss-120b -e HINDSIGHT_API_RETAIN_LLM_MAX_CONCURRENT=1 \
  -e HINDSIGHT_API_RETAIN_LLM_1_PROVIDER=groq -e HINDSIGHT_API_RETAIN_LLM_1_API_KEY=$GROQ_API_KEY \
  -e HINDSIGHT_API_RETAIN_LLM_1_MODEL=openai/gpt-oss-20b \
  -e HINDSIGHT_API_RETAIN_LLM_2_PROVIDER=groq -e HINDSIGHT_API_RETAIN_LLM_2_API_KEY=$GROQ_API_KEY \
  -e HINDSIGHT_API_RETAIN_LLM_2_MODEL=qwen/qwen3.8-27b \
  -e HINDSIGHT_API_RETAIN_LLM_STRATEGY='{"mode": "round-robin", "cooldown_seconds": 120}' \
  -e HINDSIGHT_API_RETAIN_MAX_COMPLETION_TOKENS=6000 \
  -e HINDSIGHT_API_CONSOLIDATION_LLM_PROVIDER=groq -e HINDSIGHT_API_CONSOLIDATION_LLM_API_KEY=$GROQ_API_KEY \
  -e HINDSIGHT_API_CONSOLIDATION_LLM_MODEL=qwen/qwen3.8-27b -e HINDSIGHT_API_CONSOLIDATION_LLM_MAX_CONCURRENT=1 \
  -e HINDSIGHT_API_LLM_MAX_BACKOFF=86400 -e HINDSIGHT_API_RETAIN_LLM_MAX_BACKOFF=86400 \
  -e HINDSIGHT_API_CONSOLIDATION_LLM_MAX_BACKOFF=86400 -e HINDSIGHT_API_REFLECT_LLM_MAX_BACKOFF=86400 \
  -e HINDSIGHT_API_LLM_INITIAL_BACKOFF=15 -e HINDSIGHT_API_RETAIN_LLM_INITIAL_BACKOFF=15 \
  -e HINDSIGHT_API_LLM_MAX_RETRIES=8 -e HINDSIGHT_API_RETAIN_LLM_MAX_RETRIES=8 \
  -e HINDSIGHT_API_WORKER_MAX_SLOTS=3 -e HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION=false \
  -v $HOME/.hindsight-docker:/home/hindsight/.pg0 ghcr.io/vectorize-io/hindsight:1.4.1

# 2. Backend
cd backend && python -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cp ../.env.example .env   # add your keys
uvicorn app.main:app --port 8000

# 3. Frontend
cd frontend && npm install && npm run dev   # http://localhost:3000
```
Check Hindsight first: `python scripts/verify_hindsight.py` prints PASS or FAIL for every call the app makes. The image is pinned to Hindsight 1.4.1, not `latest`, so no new release arrives the day before a demo. On Jan 1 every call the app makes passed on 1.4.1, and 1.4.1 opened memory written by 1.3.2 and gave the same forecasts for every stage click.

Then click **Load company history**. On a free Groq plan, Hindsight needs about 45 minutes to read all 56 documents. Do it the day before; the Docker volume keeps the memory. `GET /api/preflight` shows how many are still pending. Then run `python scripts/rehearse.py --replay` to save the answers and the learning curve. For the real-history section, also run `python scripts/load_sip_memory.py` (125 tasks, about 30 minutes), then `python scripts/rehearse.py --history` to save its forecasts.

### Groq free plan
Tested with a free-plan key on 2026-12-17. What we found, and the setting that handles each:
- Each Groq model allows **8,000 tokens per minute** on the free plan, counted per model. One Hindsight fact extraction uses 3,400 to 5,600 tokens. So the work is spread over three models: Hindsight's fact extraction and reflect on `gpt-oss-120b`, observations on `qwen3.8-27b`. The app's own calls use `gpt-oss-20b`, falling back to `qwen3.8-27b`. Each model also allows **100 requests per day** per key, so the app and Hindsight never share a daily budget.
- Fact extraction rotates across all three models (`RETAIN_LLM_1_*`, `RETAIN_LLM_2_*`, `RETAIN_LLM_STRATEGY` round-robin), so loading the 125 real SiP demo tasks takes about 30 minutes instead of stalling on one model's limit. A model that hits its limit waits 2 minutes before its next turn. `qwen3.8-27b` refuses Hindsight's default output size of 64,000 tokens, so `RETAIN_MAX_COMPLETION_TOKENS=6000`. Each fact extraction is one request, and each model allows about 100 requests a day (`gpt-oss-20b` also stops at 200,000 tokens a day). The 56 Halcyon documents plus the 125 SiP tasks need about 180 requests, within the roughly 300 a day that three models allow, with room for retries and the app's own live calls. Load them at least a day before a demo, since the app's live calls use the same daily budget. The Docker volume keeps the memory between days.
- Automatic consolidation is off (`HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION=false`). Each consolidation pass retries large requests that the free plan refuses, and burns the daily budget.
- Hindsight asks Groq for `service_tier: auto` by default, which the free plan refuses, so startup fails. Fix: `HINDSIGHT_API_LLM_GROQ_SERVICE_TIER=on_demand`.
- On a rate limit, Groq says "try again in 5 seconds", but its headers also give the reset time of the daily request allowance, which is an hour or more away. Hindsight waits for the longest, so the whole queue stops for an hour. Fix: a `MAX_BACKOFF` of 86400, which makes Hindsight retry every 15 to 60 seconds instead.
- Several retains at once all hit the same per-minute limit, and their retry waits keep doubling. Fix: `HINDSIGHT_API_WORKER_MAX_SLOTS=3` (2 are reserved for consolidation, so 1 retain runs at a time).
- `qwen/qwen3-32b`, the old fallback model, no longer exists on Groq. The default is now `qwen/qwen3.8-27b`.
- Retains go through Hindsight's background queue (`retain_async`), which waits out rate limits. A direct retain returns HTTP 500 on a Groq 429.
- Hindsight's reflect agent sends about 23,000 tokens in one request, and the free plan refuses any request over 8,000 (HTTP 413). Hindsight retries it for minutes before it gives up, and mental-model refreshes hit the same cap. Fix: `USE_REFLECT=0` in `backend/.env`. The board then recalls the memories from Hindsight and asks the LLM itself, and the failure patterns are counted from recalled memories. With a paid plan, leave `USE_REFLECT=1` to use reflect and mental models.

A paid Groq plan (Dev tier) removes most of this.

## How the board checks the model against memory
The model writes the forecast. Checks then hold it to what Hindsight remembers. Each one reads only recalled memories, so the replay cannot see the future, and each one shows its working on the card.

0. **Reference class (first).** The board reads three conditions from the proposal: one named owner, a spike first, key-person risk. It finds the past decisions in memory of the same kind of work (build, buy, migration, launch...) with the same conditions. It reads each one's conditions and slip ratio from the exact tags stored with it in Hindsight (`named_owner:no`, `spike:no`, `key_person_risk:yes`, `slip:2.4` for D-020); memory loaded before the tags existed is read with one tag-filtered recall (`decision:D-0xx`).
   - Narrowest class first: the same kind with every known condition. Then the same kind with fewer conditions (key-person risk is dropped first, then spike). Then the kind alone. Only then other kinds with the same conditions. A class needs at least 2 decisions. The kind stays longest because it predicts slip best: in the history every build slipped 1.7x to 1.9x, and every purchase landed within 1.2x.
   - *Slip ratio* = actual weeks ÷ estimated weeks. D-020: 22 ÷ 9 = 2.4.
   - *Expected weeks* = team estimate × median slip ratio of the class. The median is the middle value, so one wild outlier cannot drag it; a mean would.
   - *On-time chance* = (k + 1) ÷ (n + 2), with k of the n decisions within 115% of their estimate. This is Laplace's rule of succession: it keeps a small sample away from 0% and 100%.
   - Example, P-A (a migration with no named owner, no spike, key-person risk; estimate 8 weeks): the class is D-003 (2.1x) and D-020 (2.4x). Median (2.1 + 2.4) ÷ 2 = 2.25, so 8 × 2.25 = 18 weeks. On time 0 of 2, so (0 + 1) ÷ (2 + 2) = 25%.
   - Example, P-B (a build with a named owner; estimate 6): the class is the four past builds D-004, D-010, D-018, D-024 (1.7x to 1.9x). Median 1.85, so 6 × 1.85 = 11.1 weeks. On time 0 of 4, so 1 ÷ 6 = 16.7%.
   - The rewrite goes through the same checks. P-A's rewrite adds a spike and one owner, so it moves into the class of migrations with both (D-001, D-006, D-012, D-019, D-023, D-026, all 1.1x to 1.2x).
   - Why: in the first real replay the model chose which precedents to cite, and its grounding over-forecast some decisions and copied the estimate on others. The reference class ignores the model's choice and uses only what memory says about matching decisions. If no class of 2 exists, check 1 runs instead.
1. **Slip ratios (fallback).** Models tend to repeat the team's own estimate. The board reads each *similar* precedent's slip ratio from memory.
   - *Slip ratio* = actual weeks ÷ estimated weeks. D-020: 22 ÷ 9 = 2.4.
   - If the model's number is within 5% of the estimate and the median ratio is 1.3 or more: expected weeks = estimate × median slip ratio.
   - *Similar* and *contrast* precedents are kept apart. A vendor purchase that landed on time is a contrast case for a build: it shows what to do instead, and does not predict the build.
   - Hindsight words each outcome its own way ("slip ratio 2.4x", "slip ratio of 2.1x", "estimated 10 weeks but took 21"). The parser reads all of them (`_ratio_of`).
2. **On-time chance.** If k of n similar precedents landed within 115% of their estimate, the chance is capped at (k + 1) ÷ (n + 2). This is Laplace's rule of succession: it keeps a small sample away from 0% and 100%. Example: 0 of 3 → 1 ÷ 5 = 20%.
3. **Incidents.** On time is not the same as safe. D-011 shipped on time and double-applied a fee waiver to 412 merchants (INC-2388). Before the model decides, the board recalls each precedent's incident history by its tag (`decision:D-011`) and puts it in the prompt. Afterwards it checks the similar precedents the model cited and every decision in the reference class. A precedent with an incident blocks a plain "go". If half the class or more caused incidents, the plan must answer that, whatever the verdict. P-C's class is six past launches; four of them (D-007, D-011, D-022, D-027) landed on time and still caused incidents. The check ignores negations such as "no customer-facing incidents".
4. **Taught notes.** A fact taught live is stored as a note in Hindsight. "Remember and ask again" keeps the forecast on screen and asks the model only how many weeks the note adds, given the project's real dates. Re-running the whole forecast would mix the note's effect with run-to-run noise. The model works out how many weeks the absence overlaps the project (all of the overlap with no backup, a quarter of it with a named backup). The on-time chance then shrinks at least in proportion: p after = p before × weeks before ÷ weeks after. Example: 25% × 18 ÷ 30.4 = 14.8%.

5. **Precedent lines from memory.** The model's summary of a past decision can be wrong. In one run it said three decisions "landed on time" when they had slipped about 2x. Each cited decision is therefore described again from Hindsight: its kind, conditions, slip ratio and incidents. Its label also comes from memory: *In the reference class*, *Same kind of work, but it had ...*, or *Different kind of work*. The model's own words stay in the answer as `model_said`.
6. **Pre-mortem facts.** The pre-mortem gets the reference class, its slip ratios and the incidents as fixed facts, with durations in weeks.

The rewrite step gets the calendar too: every date must come after the proposal date, and it retries once if it writes a past date.

## Stage safety net
Live demos fail on venue Wi-Fi. Hindsight Board saves every good live answer and serves it if a live call fails.

- **Live first.** Ask, pre-mortem, rewrite and patterns run live with a 40 second limit (`LIVE_TIMEOUT_SECONDS`; real free-plan calls took 15 to 53 seconds). A good answer is saved to `backend/data/demo_cache.json`, keyed by the proposal text and how many notes were taught.
- **Saved if live fails.** If Hindsight or Groq fails or is slow, the same question gets its saved answer. The screen shows a small line: "Saved answer from rehearsal". The reason is in its tooltip.
- **Replay.** If the live replay errors or sends nothing for 45 seconds, the saved run plays instead.
- **Offline mode.** `python scripts/start_demo.py --offline` (or `DEMO_MODE=saved uvicorn app.main:app --port 8000`) never touches the network. Every click answers from saved answers, and an uploaded team file is still tested, though not stored.
- **One command, one verdict.** `python scripts/start_demo.py` starts everything and ends with `READY` or the list of what is missing. The **Stage check** button in the app shows the same report.
- **Failure test.** `python scripts/failure_test.py http://localhost:8000` clicks the whole stage flow (four proposals, their rewrites and post-mortems, failure patterns, teach and ask again) and checks every answer against the saved stage numbers, within 45 s. Measured on Jan 2, every click PASS in all three cases:

  | Case | Slowest click | Where the answers came from |
  |---|---|---|
  | Everything working | 35.7 s (ask again after teaching) | live |
  | Hindsight stopped | 8.4 s | saved answers, same numbers |
  | Groq unavailable (no key) | 0.0 s for every forecast click | saved answers, same numbers |
- **Odd input.** Empty text, emoji only, a 100,000-character paste, or an estimate of 0, -3 or 1,000 weeks gets one plain sentence at once, with no memory or model call. Text that is not a plan at all (random letters, "hello world test", a lunch plan) still gets numbers, under a warning that they come only from the type and estimate chosen. A separate question decides this; in a test it judged 11 of 11 texts right, including "Shard Postgres", "Outsource QA" and a plan in Telugu. Failures read as plain words ("The memory (Hindsight) is not reachable: check that Docker is running ..."), not exception names.
- **Rehearse.** With the backend running on real Hindsight and Groq:
  ```bash
  python scripts/rehearse.py --reset --replay
  ```
  It clicks through every proposal, the pre-mortem, the rewrite, patterns, and the teach step, and then removes the taught note again. It ends with `READY` or a list of what is missing. `GET /api/preflight` gives the same report.

Answers from the stub LLM or fake store are never saved.

## Band agents
The board also works where the team already talks. Three Band agents share the web app's Hindsight bank (`band/board_agents.py`):

| Agent | What it does | Hindsight call |
|---|---|---|
| `@historian` | Lists the closest past decisions, with dates | `recall` |
| `@skeptic` | Forecast, on-time chance, verdict and changes, citing decision IDs. A task in hours ("@skeptic 6h task by developer 58") is forecast from the real SiP company's memory, with its likely range | `recall` plus the reference class (`reflect` on a paid plan); tagged documents for SiP |
| `@scribe` | Stores an outcome you report ("@scribe D-029 took 14 weeks, slipped"), so the next forecast uses it | `retain` |

Rules the agents follow: they answer people only, never other agents, so two agents cannot reply to each other forever. Every reply mentions the sender, because Band rejects a message with no mention. If memory is slow or down, they still reply, from the saved rehearsal answers or with a clear message.

![Band agents answering P-A in the Band SDK test room](content/images/band_room_offline.png)

**Run it offline, no Band account needed.** This uses the real agent classes inside band-sdk's own test room (`FakeAgentTools`), which enforces Band's message rules:
```bash
pip install -r band/requirements.txt
python band/offline_demo.py
```
**Connect to a real Band room.**
1. In app.band.ai, under Agents, choose Connect remote agent and create `historian`, `skeptic` and `scribe`.
2. Copy `band/agent_config.example.yaml` to `band/agent_config.yaml` and fill in each agent's ID and API key. Git ignores this file; never commit it.
3. From the `band/` folder: `python board_agents.py` (add `DEMO_MODE=saved` to run without Hindsight or Groq). It prints `OK ... online`, or `FAIL` with the reason for each agent.
4. Create a room with you and the three agents, and post a proposal with `@skeptic`.

Tests: `tests/test_band_agents.py` (12 tests) covers mention cleaning, replies to the sender, the no-loop rule, usage help, memory failure, the offline answers, and task forecasts from the real company.

## Real history: a real company, and your own team
The 28 Halcyon decisions are synthetic. To check the idea on data the board never saw, it also reads a real company:
**Software in Partnership (SiP)**, 3,867 finished software tasks from 2004 to 2014, each with the developer's estimate
and the hours it really took. Every past task is one Hindsight memory, with its exact numbers in tags
(`person:`, `size:`, `est:`, `act:`, `done:`). A forecast recalls the tasks finished before the new estimate's date.

**The method** (`backend/app/sip.py`): take the 30 most recent past tasks by the same person in the same size band
(at least 3), or else by anyone in that size band.

- expected hours = estimate × median(actual ÷ estimate). Example: 10 h × median 1.3 = 13 h.
- on-time chance = (k + 1) ÷ (n + 2), where k of n past tasks took at most 1.15 × their estimate. Example: (14 + 1) ÷ (23 + 2) = 60%.
- likely range = estimate × (10th to 90th percentile of the same ratios). Example: ratios 0.5, 1, 1, 1.5, 2, 3 and a 4 h estimate give 3 h to 10 h. It contained the real hours for 74.9% of the 865 test tasks (74.2% of design tasks); it was added after the frozen test, so both periods are reported.
- evidence strength: **strong** = 20 or more of the same person's tasks of that size; **medium** = 20 or more from everyone; **weak** = fewer than 20. (With equal weights, the effective number of matches (Σw)² ÷ Σw² is simply n.) The levels were set on 2006 to 2009, then checked once on 2010 to 2014: strong forecasts missed by 6.1 h on average (833 tasks), medium by 16.5 h (22 tasks), weak by 16.9 h (10 tasks). Every forecast, in the app and from `@skeptic`, states its level.
- **Tested and rejected: self-correction.** The agent could correct each forecast by median(actual ÷ forecast) over its own last 10 finished forecasts. On 2006 to 2009 this made the average miss worse in every variant tried (5.43 h without it, 5.44 to 6.25 h with it), because the median already leaves no steady lean to correct. It was not run on the test years, and it is not in the app. `scripts/diary_backtest.py` reproduces both results.

**The test.** The method was chosen on 2004 to 2009 only, then frozen in git
([commit 887e0f5](https://github.com/gkmanohar/hindsight-board/commit/887e0f5)) before its one run on 2010 to 2014:

| 865 tasks it never saw | Developer's estimate | Hindsight memory |
|---|---|---|
| Average miss in hours (the measure fixed in advance) | 7.20 | **6.50** (10% lower) |
| On-time calibration, Brier (lower is better; baseline is the company's recent on-time rate) | 0.219 | **0.212** |
| Tasks within 25% of the real hours | **311** | 301 |

A real but modest win. Memory helps most on the big misses; these developers estimated small tasks well.
`python scripts/sip_backtest.py` reproduces it. A test checks that the forecast read back from Hindsight memory
gives the same numbers as the frozen method.

**In the app:** pick a real 2014 task, see the forecast from memory, then reveal what really happened. Or type a new task.
`python scripts/load_sip_memory.py` puts the demo tasks (125, chosen by fixed rules in `backend/app/sip_demo.py`) into Hindsight.

**Your own team:** upload a CSV. A Jira export (Original Estimate, Time Spent, Assignee, Created, Resolved) works as it is,
and so does any CSV with `estimate` and `actual` columns in hours. Each row becomes a Hindsight memory on your machine;
uploads stay out of git. The page then shows at once **how much closer memory would have been on your own past tasks**: the same method replayed over your file in date order, each task forecast only from tasks finished before it was estimated (`history.py: own_backtest`). It reports an honest loss too. On SiP's own file it gives the same memory miss as the frozen backtest, and a test checks that.

Data: SiP Task Effort Estimation, 2019, Dr Stephen Cullum / Software in Partnership Limited, CC BY-NC-ND 4.0,
[github.com/Derek-Jones/SiP_dataset](https://github.com/Derek-Jones/SiP_dataset). The original files are in
`backend/data/sip/` unchanged (see its LICENSE.md and README.md).

## Tests
`cd backend && USE_FAKE_MEMORY=1 DEV_STUB=1 pytest` (134 tests, 16 of them for the Band agents, which run when `band-sdk` is installed) runs offline with a keyword-matching fake store and a stub LLM. These exist only for CI. The demo runs on real Hindsight.

`node scripts/stage_test.mjs` clicks through the whole demo in a real browser with the backend in offline mode (`DEMO_MODE=saved`): every proposal, the post-mortem, the rewrite, the saved replay, failure patterns, the real-company result, a real task with its evidence strength and reveal, a question to the memory, a team file tested offline, the stage check and large text (20 steps). CI starts the app for it with `start_demo.py --offline`, exactly as a presenter would, on every push. The page also passes an axe-core check (WCAG 2 A and AA) with no violations.

## The dataset
Halcyon Pay is fictional. `seed_data.py` holds 28 decisions across 2024 to 2026 with hidden patterns the agent is never told: unowned migrations slip about 2x, custom builds of commodity tools slip about 1.8x, buying lands on time, launches in the last three weeks of a quarter cause incidents, and a spike plus one owner keeps slip near 15%.

## Edge cases handled
- Models that fail JSON or function calling: JSON mode, tolerant parser, repair retry, fallback model.
- `reflect` off (`USE_REFLECT=0`) or its structured output missing: the board uses `recall` plus a direct LLM call.
- Out-of-range forecasts are clamped. Missing fields get defaults.
- Same-day events order outcomes before decisions in the replay, so there is no leakage.
- Hindsight rewords extracted facts on every load: the reference class reads exact tags, not text, so the stage forecasts are the same on every load (live on Jan 1 and 2: 18.0 weeks, 25%; 11.1, 16.7%; 3.0, 87.5%; 3.0, 71.4%).
- A taught absence: the model reads only the dates; code computes the overlap with the project (87 days ÷ 7 = 12.4 weeks), so the same note always adds the same weeks.
- Memory slow to read a taught note (Groq rate-limited): Teach waits at most 40 s, and Ask again serves the saved answer until the note can be recalled, instead of a live answer that ignores it.
- A note that finished loading after it was forgotten, or one left by an earlier run: Forget removes every note, the stage check flags any left, and `start_demo.py` clears them on start.
- Teach clicked twice offline: the saved one-note answer is shown, not an error.
- Groq's free plan allows 100 requests a day per model: `start_demo.py` prints what is left today and warns below 25.
- A backend from an earlier run still open in the other mode, or a port held by another program: `start_demo.py` stops with the fix instead of silently reusing it.
- A proposal typed by a judge has no saved answer, so it must answer live within 40 s. Hindsight answers recalls about one at a time (4 together: 21 s), so three of the four evidence recalls, which do not depend on the proposal's words, are kept until memory changes and are run ahead when the backend starts. The notes recall is skipped when memory holds no note. Measured live on Jan 2: a new purchase proposal 35.7 s to 21.5 s; billing 29 s to 10.7 s, same 18 weeks and 25%.
- Groq models pause on their own per-minute and per-day limits: a third model (gpt-oss-120b) is in the chain, and a paused model is skipped until its pause ends instead of being asked again. If Groq cannot answer at all (no key, key rejected, no network), every call fails at once for 30 s, so the stage shows the saved answer in a second.
- Ask again after Teach never shows the numbers from before the note as if it had been read: if the note cannot be read, the saved answer is shown. The saved answer belongs to the rehearsed note (Dmitri Volkov on leave Jan 5 to Apr 1) and is never shown for another note.
- Odd team files get one plain sentence: an empty file, an Excel file (it says how to save it as CSV), fewer than 10 finished tasks, or a row over 5,000 hours (skipped as a typo, so one bad row cannot ruin the averages). A Teach note must be one sentence of at most 1,000 characters. Every refused value names its field ("The estimate must be greater than 0.").
