# Stage card (print this page, or keep it on your phone)

Every number below comes from a real run. Full script: `DEMO_AND_CONTENT.md`.

## The day before (Jan 8)
Run `python scripts/start_demo.py` once and wait for **READY**. Memory loads and practice runs use Groq's free daily limit (100 requests per model), so finish them the day before. **On Jan 9, do not load memory or rehearse again.**

## Before you go on (10 minutes before)
1. Open Docker Desktop and wait for "running". Then, in the project folder: `python scripts/start_demo.py`
2. Wait for **READY**. Click **Stage check** in the app: every line passes.
   The starter prints **Groq requests left today**. If it says WARN (low), the demo still works, but some answers may come from the saved rehearsal.
3. Click **Large text** in the top bar if a projector is used.
4. **Network dead?** Press Ctrl+C, then `python scripts/start_demo.py --offline`. Wait for **READY**. Say: "The venue network is down, so these are the answers from our live rehearsal."

## The clicks (about 3 minutes)
| Time | Click | Say (the numbers on screen) |
|---|---|---|
| 0:00 | (nothing) | Same team, no owner, three times: 10 → 21, 9 → 17, 9 → 22 weeks. Nobody read it. |
| 0:20 | *Move billing events…* → **Ask the board** | No memory: 8 weeks, 70%. With memory: **18 weeks, 25%, stop.** D-003 2.1×, D-020 2.4×, median 2.25, so 8 × 2.25 = 18. Both caused incidents. |
| 0:55 | Scroll the list | D-026 had one owner and a spike: 1.2×. That is the way out. |
| 1:05 | **Write the post-mortem now** | Dated April 20, 2027. The project has not started. |
| 1:20 | **Rewrite it the way that works** | One owner, a backup, a 1-week spike: **25% → 62.5%.** |
| 1:35 | Type "Dmitri Volkov is on leave Jan 5 to Apr 1." → **Remember and ask again** | His leave overlaps the project by 12.4 weeks: **18 → 30.4 weeks**, 25% × 18 ÷ 30.4 = **14.8%**. |
| 1:55 | *Ship usage-based pricing on Dec 18* | On time (3 weeks, 87.5%), but 4 of 6 launches caused incidents. Move the date. |
| 2:10 | *Buy a managed secrets vault* | **Go**, 3 weeks. It is not a pessimist. |
| 2:20 | **Show failure patterns** | Nobody told it these. Builds 0 of 5 on time; one owner and a spike: 1.1×. |
| 2:35 | **Play saved run** | Last 8 decisions: memory missed by **1.38** weeks, no memory 3.62, the team 3.88. |
| 2:45 | **Real company** → **T-14247** → **Reveal what happened** | 865 unseen tasks: 7.2 → 6.5 h. T-14247: 14 h estimate, memory **9.2 h**, medium evidence, it took **9.9**. Honest miss: T-14349 said 38.6, took 75.6. |
| 2:55 | (close) | "Every company has this memory. Nobody reads it. Hindsight Board does." |

## If something goes wrong
- An answer shows "Saved answer from the live rehearsal": keep going. It is the real answer from rehearsal.
- A click spins over 40 seconds: the app switches to the saved answer by itself. Wait.
- Do not click **Teach** before the demo, and do not reload memory.

## Top judge questions
- **"Isn't this just RAG?"** Hindsight extracts dated facts and tags. The board builds a reference class from them and computes the forecast in code; the model only writes the words.
- **"Did you tune it on the test data?"** On the fictional company, yes, and we say so. So we froze the method in git and tested it once on 865 real tasks: 7.2 → 6.5 hours.
- **"How do I know when to trust it?"** Each forecast states its evidence. Strong forecasts missed by 6.1 h on unseen tasks; weak ones by about 17.
- **"Why doesn't it learn from its own mistakes?"** We tested that. It made forecasts worse on 2006–2009, so we left it out. Every finished task goes into memory instead.
- **"Would it work for my team?"** Upload your Jira export: it replays your own past tasks and shows whether memory would have been closer. A loss is shown as a loss.
