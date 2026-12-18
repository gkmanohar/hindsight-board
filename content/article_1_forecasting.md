# I Stopped Letting the LLM Forecast. Hindsight Memory Does It Now.

The model said 8 weeks. The team said 8 weeks. Memory said 18, and memory had the receipts: the last two times this team ran a migration with no named owner and no spike, it took 2.1x and 2.4x its estimate.

That gap is the whole project. I built a decision board that remembers every engineering decision a company made, and how each one turned out. You paste in a new proposal, and it tells you how long the work will really take, how likely it is to land on time, and what to change before you start. The memory layer is [Hindsight, an open-source agent memory engine](https://github.com/vectorize-io/hindsight). The model is a small open model on Groq.

The interesting part is not that memory helps. It is *how* it helps. My first version let the model read the memories and produce the forecast. It was worse than I expected. The version that works treats the model as a reader and lets memory produce the number.

![Split screen: no memory says 8 weeks, with memory says 18](images/split_screen_P-A.png)

## What the system does

Every past decision goes into a Hindsight bank as two dated documents: the proposal as written at the time, and the outcome when it landed. Both carry tags such as `decision:D-020`, `kind:migration` and `team:platform`.

![Architecture: Hindsight memory and code produce the numbers, the model writes the reasons](images/architecture.png)

```python
def retain_outcome(store: MemoryStore, bank: str, d: dict, wait: bool = True) -> None:
    store.retain(bank, outcome_text(d), context="decision outcome",
                 timestamp=datetime.fromisoformat(d["outcome_at"]), document_id=f"{d['id']}-outcome",
                 tags=tags_for(d), wait=wait)
```

The timestamp matters. Hindsight stores *when* something happened, not just what. The tags matter more: they let me ask for one decision's facts and nothing else.

I built and tested it against a 28-decision history of a payments company I wrote for the purpose, Halcyon Pay, spread over two years. The history hides patterns the agent is never told: unowned migrations slip about 2x, custom builds of commodity tools slip about 1.8x, purchases land on time, and launches in the last weeks of a quarter cause incidents.

A proposal comes in. The board recalls from four angles and shows the model those memories. The model writes a verdict, a headline, precedents and required changes. Then the board checks the model against memory before anything reaches the screen.

## Version one: the model forecasts, memory advises

My first design was the obvious one. Recall the 16 most relevant memories, put them in the prompt and ask for expected weeks and an on-time chance. When the model just copied the team's estimate, I scaled it by the median slip ratio of the precedents it cited.

I tested that version properly, with a replay that walks the history in date order and forecasts each decision before its outcome is stored. (The replay is its own story; one of my teammates wrote it up.) The weeks improved a little. The on-time chance got *worse*: its Brier score was 0.317 with memory against 0.245 without. Memory made the model more confident and more wrong.

Two failure modes showed up again and again:

- **The model picked its own evidence.** It cited whichever precedents read closest to the proposal, including a vendor purchase as a precedent for an in-house build. Scaling by those ratios mixed decisions that had nothing in common.
- **It anchored.** On some decisions it repeated the team's estimate with a confident headline about risk. On others it over-corrected and forecast 22.8 weeks for something that took 13.

The model was reading memory well. It was choosing from memory badly.

## Version two: memory picks the class, arithmetic does the rest

Forecasters have a name for the fix: reference-class forecasting. Instead of reasoning about this one project, you find the class of past projects it belongs to and use their outcomes.

The board now reads three conditions from the proposal: one named owner, a spike first, key-person risk. Then it reads the same conditions for every past decision, from Hindsight, with one tag-filtered recall per decision:

```python
mems = store.recall(bank, f"Decision {did}: named owner, spike or trial before committing, key-person risk, "
                          f"estimated weeks, took weeks, slip ratio", limit=15, tags=[f"decision:{did}"])
```

With a profile for each decision, choosing the class is plain code. The narrowest class comes first: same kind of work, every known condition. If fewer than two decisions match, it drops conditions one at a time, key-person risk first. The kind of work stays the longest, because in this history it predicts slip best: every build slipped 1.7x to 1.9x, and every purchase landed within 1.2x.

```python
tiers = [(list(sub), True) for r in range(len(known), -1, -1) for sub in combinations(known, r)]
tiers += [(known, False), ([c for c in known if c != "key_person_risk"], False)]
for used, same_kind in tiers:
    ...
    match = [x for x in profiles
             if all(x.get(c) == cond[c] for c in used) and (not same_kind or x["kind"] == p.get("kind"))]
    if len(match) >= 2:
        return sorted(match, key=lambda x: x["id"]), used + (["kind"] if same_kind else [])
```

Then two formulas:

```python
vals = sorted(x["ratio"] for x in match)
mid = len(vals) // 2
median = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
k, n = sum(1 for r in vals if r <= 1.15), len(vals)
forecast["expected_weeks"] = round(p["predicted_weeks"] * median, 1)
forecast["p_on_time"] = round(100 * (k + 1) / (n + 2), 1)
```

- **Expected weeks = team estimate × median slip ratio of the class.** The slip ratio is actual weeks ÷ estimated weeks. I use the median because one wild outlier cannot drag it.
- **On-time chance = (k + 1) ÷ (n + 2)**, where k of the n decisions in the class landed within 115% of their estimate. This is Laplace's rule of succession. With two decisions in the class, it refuses to say 0% or 100%.

The model still writes the headline, the required changes and the pre-mortem. It does that well. It no longer writes the number.

## What it looks like

The billing-event migration that opened this post: the Platform team will "take it on", no spike, one engineer who knows the event bus, 8 weeks.

- **No memory:** 8 weeks, 70% on time, "proceed with caution".
- **With memory:** the class is past migrations with no named owner, no spike and key-person risk. That is D-003 (2.1x) and D-020 (2.4x). The median is 2.25, so 8 × 2.25 = 18 weeks. Neither landed on time, so (0 + 1) ÷ (2 + 2) = 25%. Verdict: stop.

Every number on the card shows its working, and the card also says what the model alone would have said.

A purchase gets the opposite answer. *Buy a managed secrets vault, Tom Becker owns the rollout, 3 weeks* lands in the class of four past purchases. Three took exactly their estimate and one took 1.2x, so the board says go. I care about this case as much as the migration. A memory system that only ever predicts slips is a pessimist, not a forecaster.

The rewrite button tests the method from the other side. It asks the model to rewrite the migration the way past projects landed on time: Dmitri Volkov owns it, a backup is named, a one-week spike comes first. The rewrite then goes through the same checks. It now matches six past migrations with a spike and one owner, which took 1.1x to 1.2x. The on-time chance goes from 25% to 62.5%. Same goal, different conditions, and memory says those conditions work.

![Reference class and incidents on the card](images/card_pc.png)

## Did it help?

Over the last 8 decisions of a full replay on real Groq and Hindsight, the board missed by 1.38 weeks on average. The same model without memory missed by 3.62 weeks, and the team's own estimates by 3.88. A second run gave 1.24. The on-time chance improved less: a Brier score of 0.224, against 0.249 without memory.

I designed the reference class after the first replay, on the same 28 decisions. So this shows the method works on this history. It is not a test on unseen data, and I would want a real company's decision log before claiming more.

## Lessons

1. **Let the model read memory. Do not let it pick the evidence for a number.** Recall is a retrieval problem; choosing a reference class is a counting problem. Code is better at counting.
2. **Tag everything at retain time.** `tags=[f"decision:{did}"]` turned "find this decision's facts" from a ranking problem into a filter. Every check I added later depended on it.
3. **Store time, not just text.** Outcomes retained with their real dates made it possible to replay history without leaking the future.
4. **Show the working.** "18 weeks" gets an argument. "D-003 took 2.1x, D-020 took 2.4x, median 2.25, 8 × 2.25 = 18" ends the argument.
5. **Keep the model's own number on screen.** Showing "the model alone said 8 weeks" next to the memory-based answer is the most persuasive part of the demo.

If you are building agents that make the same mistakes twice, start with [what agent memory is](https://vectorize.io/what-is-agent-memory) and the [Hindsight documentation](https://hindsight.vectorize.io/). Then decide early which parts of the answer the model should write and which parts memory should.

The code for Hindsight Board is on GitHub: https://github.com/gkmanohar/hindsight-board. The 4-minute demo video is here: https://youtu.be/Fwr81ZF-FGs. Thanks to Code.in ([CODE.IN PAGE URL]) for the push to write this up. (On LinkedIn Articles, type @Code.in and pick their page to tag them.)
