# How I Tested Whether My Agent Learns: Replaying 28 Decisions with Hindsight

"It learns from experience" is the easiest thing to claim about an agent with memory, and the hardest to show. A demo where you teach it one fact and the answer changes proves that retrieval works. It does not prove the agent gets better.

So I built a replay. It starts with an empty memory, walks two years of company decisions in date order, forecasts each one before its outcome is stored, then stores the outcome and moves on. At the end you get a learning curve: how far off the forecasts were early on, when memory was nearly empty, and how far off they were at the end.

This post covers how the replay works, the bugs that nearly made it lie, and what it showed on real infrastructure: [Hindsight for agent memory](https://github.com/vectorize-io/hindsight) and a small open model on Groq's free plan.

![The learning curve: miss in weeks as memory grows](images/replay.png)

## The system under test

The agent is a decision board. You give it an engineering proposal ("migrate billing events to Kafka, 8 weeks, the Platform team will take it on") and it returns expected weeks, an on-time chance, a verdict and the changes it wants. Every past proposal and every outcome lives in a Hindsight bank as separate dated documents, tagged by decision, kind of work and team.

![Architecture: Hindsight memory and code produce the numbers, the model writes the reasons](images/architecture.png)

I tested it against a 28-decision history of a payments company I wrote for the purpose. It spans 2024 to 2026 and hides patterns the agent is never told. Unowned migrations slip about 2x. Custom builds slip about 1.8x. Purchases land on time. Launches near quarter end cause incidents.

## The replay loop

The core is short:

```python
for when, _, kind, d in timeline(decisions):
    if kind == "decide":
        p = _proposal_view(d)
        off = advise_without_memory(llm, p)
        on, evidence = advise_with_memory(store, llm, bank, p)
        pending[d["id"]] = {"on": on, "off": off}
        retain_proposal(store, bank, d)
        ...
    else:
        retain_outcome(store, bank, d)
        f = pending.pop(d["id"])
        actual, pred = d["actual_weeks"], d["predicted_weeks"]
```

Three forecasts compete on every decision:

- **With memory:** the board, recalling from the bank as it stands on that date.
- **Without memory:** the same model, the same prompt style, no recall.
- **The team:** whatever the proposal itself promised.

Each run gets a fresh bank (`replay-<timestamp>`), so nothing from an earlier run leaks in.

## Three ways a replay can lie

**1. Same-day leakage.** Two events on the same date: an outcome landing and a new decision being made. If the decision is processed first, the board is blind to an outcome it should know. If the outcome is processed first, fine. The `timeline()` function sorts outcomes before decisions on the same day, on purpose, and a test pins the order.

**2. Leaking through the model.** The memory bank only holds the past, but the model's prompt could still carry hints. The replay builds the proposal view from the decision as written on its date: no outcome, no actual weeks, no lesson.

**3. A parser that quietly fails.** This one I hit for real. The board reads slip ratios from Hindsight's extracted facts. Hindsight rewrites what you store in its own words, so "estimated 9 weeks, took 22 weeks (slip ratio 2.4x)" can come back as "resulting in a slip ratio of 2.1x" or "was estimated to take 10 weeks but actually took 21 weeks". My first regex only knew the first form. The replay ran, produced numbers and looked fine. It was mostly measuring my parser. I stopped that run, deleted its bank, wrote a test for every wording I had seen, and started again:

```python
cases = {
    "Outcome of D-020: estimated 9 weeks, took 22 weeks (slip ratio 2.4x).": 2.4,
    "The migration was estimated to take 10 weeks but actually took 21 weeks, resulting in a slip ratio of 2.1x": 2.1,
    "Project D-004 was estimated to take 6 weeks but took 11 weeks.": 1.8,
    "D-010 was estimated at 8 weeks and took 15 weeks | When: 2024-12": 1.9,
    "It was a 1.7x slip.": 1.7,
}
```

If your memory layer extracts facts in natural language, test your readers against the language it actually produces, not the language you stored.

## Running it on a free plan

Groq's free plan gives each model 8,000 tokens per minute and 100 requests per day per key. One replay makes about 56 forecast calls on the app's model, plus about 56 retains, each of which runs Hindsight's fact extraction on another model. That is most of a day's allowance for one run.

Hindsight's reflect agent was out entirely. Its requests run to about 23,000 tokens, and the free plan refuses anything over 8,000 with HTTP 413. Hindsight retries for minutes before giving up. So the board uses `retain` and `recall` and does its own reasoning on top. Automatic consolidation is off too: each pass retries requests the free plan refuses, and burns the daily budget doing it.

A full run took 25 minutes.

## The scoring

Two numbers per decision:

- **Miss:** |forecast weeks − actual weeks|. A 3-week over-forecast and a 3-week under-forecast both count as 3.
- **Brier score** for the on-time chance: (p − o)², where p is the forecast chance as a fraction and o is 1 if the work landed within 115% of its estimate, 0 if not. Averaged, lower is better; always saying 50% scores 0.25.

The learning curve plots the running average miss. The summary compares the first 8 decisions with the last 8.

## What it showed

The first real run was humbling. The board at that point let the model forecast and then scaled anchored forecasts by the slip ratios of the precedents it cited. Over the last 8 decisions it missed by 3.05 weeks, against 3.62 without memory. That is a small gain. Its Brier score was 0.317, against 0.245 without memory. Memory made the on-time chance worse.

The replay showed exactly where. The model cited loosely related precedents and over-forecast some decisions (22.8 weeks for one that took 13) while copying the estimate on others. My teammate's write-up covers the fix: a reference class built from memory, where code picks the matching past decisions and the model no longer writes the number.

With that change, two independent runs:

| Average miss in weeks | First 8 | Last 8 | All 28 | Brier |
|---|---|---|---|---|
| With memory, run A | 2.25 | 1.38 | 2.04 | 0.224 |
| With memory, run B | 2.9 | 1.24 | 2.02 | 0.242 |
| Without memory | 2.75 | 3.62 | 3.21 | 0.249 |
| Team's own estimate | 2.25 | 3.88 | 3.21 | — |

The shape matters more than any one number. Early on, with two or three outcomes in memory, the board is no better than the team, and in one run worse. By the end it misses by about a third of what the memoryless model misses. The weeks improved a lot; the on-time chance improved a little.

## Things I did not fix, and why

I tried two common tweaks offline before spending more requests. Shrinking small classes toward the team's estimate made the overall miss worse (2.02 to 2.15 and up). Requiring at least three decisions per class made it much worse (2.66). The early misses come from decisions that had no useful history yet. D-003 slipped 11 weeks when memory held two outcomes, and no method predicts that.

I also want to be plain about one weakness. The reference class was designed after the first replay, on these same 28 decisions. The later runs reproduce the result, but this is not a test on unseen data. The next real test is a company's actual decision log.

## Lessons

1. **Replay beats anecdotes.** One taught fact proves retrieval. A date-ordered replay with a memoryless baseline proves learning, or shows it is not there.
2. **Order events deliberately.** Same-day outcomes before same-day decisions, and a test that pins it.
3. **Test your readers against what memory returns.** A fact-extracting memory rewrites your text. My parser bug produced a plausible, wrong learning curve.
4. **Keep a baseline in every run.** Without the no-memory column, "1.38 weeks" means nothing.
5. **Report the parts that did not improve.** The Brier column is the least impressive line in the table, and the most useful one.

The [Hindsight documentation](https://hindsight.vectorize.io/) covers retain with timestamps and tags, which is everything the replay needs. If you are new to the idea, this page on [what agent memory is](https://vectorize.io/what-is-agent-memory) explains why "remembers" and "learns" are not the same claim.

The code for Hindsight Board is on GitHub: https://github.com/gkmanohar/hindsight-board. The 4-minute demo video is here: https://youtu.be/Fwr81ZF-FGs. Thanks to Code.in ([CODE.IN PAGE URL]) for the push to write this up. (On LinkedIn Articles, type @Code.in and pick their page to tag them.)
