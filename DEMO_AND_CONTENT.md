# Demo script (3 minutes) and content kit

**On stage, use the one-page version: [`content/STAGE_CARD.md`](content/STAGE_CARD.md)** (start steps, clicks with their numbers, backup plan, top judge answers).

**Two kinds of numbers.** Numbers with a *(Data: ...)* note come from the fixed seed data and are always true. Numbers with a *(Run: ...)* note come from the real live rehearsal on Jan 1 and 2 (Hindsight 1.3.2, Groq free plan, gpt-oss-20b), run after past decisions were stored with exact tags; the replay and the risk-rules rewrite are from the Dec 18 rehearsal. They are saved in `backend/data/demo_cache.json`, so the screen shows the same numbers if a live call is slow. If you rehearse again, run `python scripts/demo_numbers.py` and update the *(Run)* numbers.

## The formulas on screen (read this once before you present)
1. **Slip ratio** = actual weeks ÷ estimated weeks, for one past decision.
   - D-020 was estimated at 9 weeks and took 22: 22 ÷ 9 = 2.4. Above 1 means it slipped; 1.0 means exactly on plan.
2. **Reference class**: the past decisions in memory of the same kind of work (build, buy, migration, launch) and the same conditions (one named owner, a spike first, key-person risk). If fewer than 2 match, the board drops conditions one at a time, key-person risk first. The kind of work stays longest, because it predicts slip best.
3. **Expected weeks** = team estimate × median slip ratio of the class.
   - *Median*: sort the ratios and take the middle one. With two values, their average. One wild outlier cannot drag a median the way it drags a mean.
   - P-A: the class is D-003 (2.1) and D-020 (2.4). Median (2.1 + 2.4) ÷ 2 = 2.25. 8 weeks × 2.25 = 18 weeks.
4. **On-time chance** = (k + 1) ÷ (n + 2). Here *n* is the size of the class and *k* is how many landed within 115% of their estimate. This is Laplace's rule of succession: it never says 0% or 100% from a small sample.
   - P-A: 0 of 2 on time → (0 + 1) ÷ (2 + 2) = 25%.
   - P-C: 6 of 6 on time → (6 + 1) ÷ (6 + 2) = 87.5%.
5. **Taught note**: extra weeks = days the absence overlaps the project ÷ 7, then p after = p before × weeks before ÷ weeks after. The model reads only the dates from the note; code computes both. The same plan needs more weeks, so its chance shrinks in proportion.
   - P-A: Dmitri away Jan 5 to Apr 1 inside Dec 15 to Apr 20 = 87 days = 12.4 weeks, so 18 → 30.4 weeks, and 25% × 18 ÷ 30.4 = 14.8%.
6. **Average miss** (learning curve) = the average of |forecast weeks − actual weeks| over a set of decisions. |x| means the size of x without its sign, so a 3-week over-forecast and a 3-week under-forecast both count as 3.
7. **Brier score** (on-time calibration) = the average of (p − o)². Here *p* is the forecast on-time chance as a fraction (0.25), and *o* is 1 if the decision landed on time, 0 if not. Lower is better; always saying 50% scores 0.25.

How they connect: formula 2 picks the decisions. Formulas 1 and 3 give the weeks, and formula 4 the chance, from those same decisions. Formula 5 adjusts both for a new fact. Formulas 6 and 7 then score the weeks and the chance against what really happened.

## Live demo
**0:00 Hook.** "In March 2024 the Platform team at Halcyon Pay said a migration would take 10 weeks, 85% confident. It took 21. A year later the same team said a rewrite would take 9 weeks. It took 17. Six months after that, another migration: 9 weeks, 85% confident. It took 22. Same team, no named owner, all three times. Nobody lost the information. Nobody read it."
*(Data: D-003, D-014, D-020 in `seed_data.py`.)*

**0:20 Split screen.** Pick *Move billing events to a new event-driven architecture*. The team says 8 weeks. Click **Ask the board**.
- Left, no memory: "8 weeks, 70% on time. It cites nothing. It repeats the team's number."
- Right, with memory: "18 weeks, 25% on time. Stop." Point at the red bar past the plan line.
- Read the reference-class line: "Past migrations with no single named owner, no spike and key-person risk: D-003 slipped 2.1x, D-020 2.4x. Median 2.25, so 8 × 2.25 = 18 weeks. On time 0 of 2, so (0 + 1) ÷ (2 + 2) = 25%."
- Read the red line: "2 of 2 of these caused incidents." D-020 dropped messages for 6 days (INC-2544), and D-003 corrupted 3% of documents (INC-2217).
- "Same team, same plan, same missing owner. It has seen this before."
*(Run: with memory 18.0 weeks, 25%, stop. Without memory 8.0 weeks, 70%, go with changes.)*

**0:55 What happened last time.** Scroll the list under the card. Each line is written from memory, not by the model: "D-020: Migration with no single named owner, no spike, key-person risk. Took 2.4x its estimate (slipped). Caused an incident. In the reference class." Point at D-026: "Same kind of work, but it had one named owner, a spike first. Took 1.2x." "That is the way out, and it is the rewrite's next step."

**1:05 Pre-mortem.** Click **Write the post-mortem now**. "This post-mortem is dated April 20, 2027. The project has not started." Read one root cause: "The team skipped a spike, assuming the design doc was sufficient, which contradicts the lesson that spikes prevent major slips [D-026]."
*(Run: dated 2027-04-20; the timeline places D-003's corruption and D-020's dropped messages in the project, and it ends "18 weeks, a 2.25x slip".)*

**1:20 Rewrite.** Click **Rewrite it the way that works**. "Dmitri Volkov owns it now, with Ana Souza as backup. It starts with a 1-week spike and ships March 20, after the holiday freeze. The board checks the rewrite the same way: it now matches six past migrations with a spike and one owner, which took 1.1x to 1.2x. On-time chance goes from 25% to 62.5%. Same goal."
*(Run: 25% → 62.5%, 9 weeks promised, 9.9 expected. Class D-001, D-006, D-012, D-019, D-023, D-026. Data: those six took 1.1x to 1.2x.)*

**1:35 Teach it.** Type: "Dmitri Volkov is on leave Jan 5 to Apr 1." Click **Remember and ask again**. "The forecast on screen stays; only the note is applied. Dmitri is the one engineer who knows the event bus, and no backup is named, so the work only he can do stops. His leave overlaps the project for 87 days, 12.4 weeks, computed from the dates, not guessed: 18 becomes 30.4. The chance shrinks in proportion: 25% × 18 ÷ 30.4 = 14.8%."
*(Run: 18.0 → 30.4 weeks, 25% → 14.8%, +12.4 weeks (Jan 5 to Apr 1, last day included, inside Dec 15 + 18 weeks). The model reads only the dates; code computes the overlap. The teach call takes a few seconds when Groq is not busy, at most 40; the reconsider call about 25.)*

**1:55 On time is not safe.** Pick *Ship usage-based pricing on Dec 18*. "It will land on time: 3 weeks, 87.5%. Every past launch did. But 4 of those 6 launches caused incidents: D-011 double-applied a fee waiver to 412 merchants, D-022 broke CSV export for 1,900 merchants. So the board adds a required change: move the date out of the holiday freeze and the last weeks of a quarter. Dec 18 is both."
*(Run: 3.0 weeks, 87.5%, go with changes, 4 of 6 incidents: D-007, D-011, D-022, D-027. Without memory: 3.0 weeks, 70%, no incident warning.)*

**2:10 It is not a pessimist.** Pick *Buy a managed secrets vault*. "Go: 3 weeks. It compared this with five past purchases with a named owner: D-002, D-009, D-021 and D-025 took exactly their estimate, D-013 took 1.2x."
*(Run: 3.0 weeks, 71.4% (4 of 5 within 115%, so 5 ÷ 7), go.)*

**2:20 Patterns.** Click **Show failure patterns**. "Nobody told it these. It recalled every past decision from Hindsight, read its owner, spike, key-person risk, slip and incidents, then counted. Builds: median 1.9x, 0 of 5 on time. Purchases: 4 of 5 on time. One named owner and a spike first: median 1.1x."
*(Run: 7 groups, computed from memory in about 20 seconds; no model writes these numbers.)*

**2:35 Learning curve.** Click **Play saved run**. "This replay started with an empty memory and walked 28 decisions in date order, forecasting each before its outcome was stored. It ran on real Groq and Hindsight. Over the first 8 decisions it is no better than the team: 2.25 weeks average miss, because memory holds only 2 or 3 outcomes. Over the last 8 it misses by 1.38 weeks. Without memory: 3.62. The team's own estimates: 3.88. A second run gave 1.24."
*(Run, saved: first 8 → last 8 average miss: with memory 2.25 → 1.38, no memory 2.75 → 3.62, team 2.25 → 3.88. All 28: 2.04 vs 3.21. Brier 0.224 with memory vs 0.249 without. Second run, same code: 2.9 → 1.24, all 28 2.02, Brier 0.242.)*

**2:45 Real company (swap in for the vault at 2:10 if time is short).** Click **Real company** in the top bar. "Everything so far was a fictional company. This is a real one: SiP, a UK software firm that published its task estimates and real hours from 2004 to 2014. We froze the method in git, then tested it once on 865 tasks it had never seen. Average miss: 7.2 hours for the estimates, 6.5 from memory." Click **T-14247**. "A 14-hour support task. Memory reads 27 past tasks of that size, finished before this estimate was made: they took a median 0.657x their estimate. Forecast 9.2 hours, likely 1.8 to 20.6. And it says how far to trust that: medium evidence, because this person had few tasks this size." Click **Reveal what happened**: "It took 9.9 hours. The estimate was off by 4.1, memory by 0.7." Then, honestly: "It is not magic. T-14349, a 50-hour task, took 75.6. Memory said 38.6, and the real time fell outside its range. The range holds the real time about 3 times in 4: 74.9% on the test years."
*(Data: SiP dataset, CC BY-NC-ND 4.0, frozen method in commit 887e0f5. T-14247: class 27 (size band), median 0.657, expected 9.2, range 1.8 to 20.6, 75.9% on time, actual 9.88. T-14349: class 29 of developer 58's tasks, median 0.772, expected 38.6, range 3.9 to 68.1, actual 75.63. Range coverage 74.9% test, 74.2% design.)*
If a judge asks, type their own task in the box under the targets, or click **Record what happened** to store a finished task's real hours and watch the next forecast use it.

**2:50 Band (if time).** Show the Band room: paste a proposal with @skeptic. "Same memory, where the team already talks." Or type "@skeptic 6h task by developer 58" for a forecast from the real company's memory.

**2:55 Close.** "Every company has this memory. Nobody reads it. Hindsight Board does."

**Also true from this run.** *Build our own payments risk-rules engine* (6 weeks planned): with memory 11.1 weeks, 16.7% on time. Its class is the four past builds D-004, D-010, D-018, D-024 (1.7x to 1.9x, median 1.85; 6 × 1.85 = 11.1). The rewrite now sees how each kind of work went, counted from memory (builds: 5, none on time; purchases: 5, four on time). It switches to buying a vendor with a 2-week spike, 10 weeks, and moves into the class of the five purchases D-002, D-009, D-013, D-021, D-025: 16.7% → 71.4% on time, (4 + 1) ÷ (5 + 2). *(Run: Jan 2, live, 26.6 s.)*

## Rubric checklist
- Innovation (30%): decision calibration and leakage-free backtest, not a chatbot.
- Memory (25%): split screen; reference class, incidents and precedent lines all read from Hindsight; live teaching changes the forecast by a stated formula; patterns counted from memory; real replay learning curve.
- Technical (20%): tests, defensive LLM client, fallback path, no data leakage in the replay.
- UX (15%): one page, one story.
- Impact (10%): any team with ADRs and post-mortems, or a Jira export: the CSV upload builds a team's own memory in minutes. Tested on a real company's 10 years of tasks.

## Before you present
1. Run `python scripts/verify_hindsight.py`. Every line must say PASS.
2. Run `python scripts/rehearse.py` with real Hindsight and Groq, then `python scripts/demo_numbers.py`. Add `--replay` only with a fresh Groq key and about 30 minutes to spare: the replay uses about 56 requests on gpt-oss-20b and 56 retains on gpt-oss-120b (see "Groq free plan" in the README).
3. Check that the four proposals give sensible answers.
4. **Real company: start loading by Jan 7.** Easiest: run `python scripts/start_demo.py` on the demo laptop and leave the window open. It starts everything, loads what is missing and prints progress every minute. Or run `python scripts/load_sip_memory.py` on the demo laptop. It puts the 125 demo tasks into Hindsight: about 180 Groq requests, which fit one free-plan day, and Hindsight reads only while the laptop is awake. `python scripts/load_sip_memory.py --status` shows progress. The saved answers for the demo clicks are already in the repo (from the Jan 1 run on real Hindsight). Until the load finishes, the app shows those saved answers for the demo tasks and says "Hindsight has read N of 125 tasks so far", so the numbers on screen always match this script.
5. When `--status` says 125 of 125, run `python scripts/rehearse.py --history`: it checks the real-company forecasts and the "Ask the memory" examples against live memory and saves them again.
6. Copy `backend/data/demo_cache.json` somewhere safe. It is your backup demo.

**The saved replay is real.** `backend/data/replay_cache.json` is the Dec 18 run on real Groq and Hindsight (bank `replay-1797578011`, 25 minutes). A second run (bank `replay-1797571757`) gave the same picture: last 8 average miss 1.24..

## At the venue
1. On the venue network, run `python scripts/start_demo.py` and leave its window open. It must end with `READY`. Then click **Stage check** in the app header: every line must pass.
2. On a projector, click **Large text** in the top bar. The choice is remembered.
3. If Hindsight or Groq fails during the demo, keep going. The app shows the saved answer with a small "Saved answer from rehearsal" line. Say it plainly if a judge asks: "the venue network dropped, so this is the answer it gave in rehearsal."
4. If the network is dead before you start, press Ctrl+C in the starter's window, then run `python scripts/start_demo.py --offline`. It needs no Docker, key or internet, and it must also end with `READY`. The header shows **Offline mode**. Tell the judges you are showing rehearsal answers, then use the remaining time on the pre-mortem, the patterns and the learning curve.
5. Do not click **Teach** before the demo. `rehearse.py` removes its own note, but a note you add by hand stays in memory.

## Content deliverables
Everything for the three members is in `content/`. Start with `content/TEAM_CHECKLIST.md`.

- Three articles, one per member: `article_1_forecasting.md`, `article_2_replay.md`, `article_3_trust.md`.
- Three LinkedIn posts with first and second comments, plus the Reddit plan: `linkedin_posts.md`.
- Title options: `titles.md`.
- Team video script, YouTube description, 5 titles and the thumbnail prompt: `video_script.md`.
- Images: `content/images/` (architecture diagram and four screenshots).

**Video.** 2 to 5 minutes, 1080p, voiceover, a talking head if you can. The screen recording `demo_with_hindsight_1080p.mp4` covers the demo part. Never say or write the word "hackathon" in any article, post or video: the content guide disqualifies it.

## Band
Band Desktop is required by the brief. The product goes further: three Band agents answer in a room from the same Hindsight bank as the web app (`band/board_agents.py`).

- `@historian` lists the closest past decisions (Hindsight recall).
- `@skeptic` gives the forecast, verdict and changes, citing decision IDs (Hindsight recall plus the model; reflect with a paid plan).
- `@scribe` stores an outcome you report, so the next forecast uses it (Hindsight retain).

**Without Hindsight on your computer (offline).** Start the agents with `DEMO_MODE=saved python board_agents.py` (Windows PowerShell: `$env:DEMO_MODE="saved"; python board_agents.py`). `@skeptic` and `@historian` then answer the four demo proposals from the saved rehearsal answers, and each reply ends with "(Saved answer from rehearsal…)". Paste the proposal text or its title. Any other proposal gets "Offline, I can answer only the four demo proposals." `@scribe` needs live memory. No Groq key is needed in this mode.

Set up once:
1. In app.band.ai, under Agents, choose Connect remote agent and create `historian`, `skeptic` and `scribe`.
2. Copy `band/agent_config.example.yaml` to `band/agent_config.yaml` and put each agent's ID and API key in it. Never commit this file. (No account yet? `python band/offline_demo.py` runs the agents in the Band SDK test room.)
3. Install the dependencies:
   ```bash
   pip install -r band/requirements.txt
   ```
4. From the `band/` folder, with the same `.env` as the backend, run:
   ```bash
   python board_agents.py
   ```
   It prints `OK ... online`, or `FAIL` with the reason for each agent.
5. Create a room with you and the three agents. Test all three:
   - `@historian Move billing events to Kafka, Platform team, 8 weeks, no spike`
   - `@skeptic` with the same text
   - `@scribe D-029 took 14 weeks, slipped`

Each agent answers people only, never other agents, so two agents can't reply to each other forever. Each reply mentions the sender, because Band rejects a message with no mention.

Stage line (2:50, if time): "Same memory, where the team already talks." Post one proposal with `@skeptic`.

## Judge Q&A answers
- *"Isn't this just RAG?"* RAG returns documents. Hindsight extracts dated facts from each document and tags them by decision. The board reads each past decision's conditions, slip ratio and incidents from those facts, builds a reference class and computes the forecast from it. On a paid Groq plan the same code can also use reflect and a mental model.
- *"Why not let the model forecast?"* It did, and the card shows its number. In the first real replay the model copied the team's estimate on some decisions and over-shot on others. The reference class replaced its guess with what memory says about matching decisions.
- *"How good is the on-time chance?"* Better, but less so than the weeks. Brier 0.224 and 0.242 in two runs, against 0.249 without memory. With 2 to 6 decisions per class, the chance moves in coarse steps.
- *"Did you tune it on the test data?"* Yes, and we say so. The reference class was designed after a first replay on these 28 decisions. Two later runs reproduce the result. That is why we added a fair test: a real company's task history (SiP). We froze the method in git first, then ran it once on 865 tasks from 2010 to 2014 that we had not used. Average miss fell from 7.2 to 6.5 hours, Brier from 0.219 to 0.212. The estimates landed within 25% slightly more often (311 vs 301 tasks), and we show that too.
- *"Is the data real?"* The Halcyon decisions are synthetic, built with hidden patterns the agent is never told; the patterns panel shows it found them. The Real company section is real: SiP's published tasks with estimates and real hours. Your own team's Jira or CSV export works the same way.
- *"Does it just predict slips for everything?"* No. Ask about the vault purchase: it says go.
- *"How do I know when to trust a forecast?"* Each one states its evidence. Strong means 20 or more of that person's own tasks of that size. We set the levels on 2006 to 2009, then checked them on the 2010 to 2014 tasks: strong forecasts missed by 6.1 hours on average, medium and weak ones by 16 to 17. T-14247 says medium: person 53 had too few tasks of that size, so it used everyone's.
- *"Why doesn't it learn from its own mistakes?"* We tested that. Correcting each forecast by its own recent errors made forecasts worse on 2006 to 2009, in every variant we tried, so we left it out. It learns the way the data supports: every finished task goes into memory, and the next forecast uses it.
- *"Did you try machine learning, like gradient boosting?"* Yes. It gave no consistent gain, so we kept the method we can explain.
- *"Would it work for my team?"* Upload your Jira export and it tells you in seconds: it replays your own past tasks in date order and shows how far your estimates missed against how far memory would have. If your estimates were better, it says so.
- *"What stops it inventing history?"* A bank directive forbids it, and every cited ID is visible next to the memory it came from.
