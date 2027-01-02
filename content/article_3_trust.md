# My Agent Misread Its Own Memory, So I Made Memory Write the Facts

The model said D-014 "landed on time with no incident". Hindsight said D-014 was estimated at 9 weeks and took 17. Both were on the same screen, a few lines apart.

That was the moment I stopped trusting the model to *report* what memory says. It reads memories well. It summarizes them confidently. It is wrong just often enough to matter, and a decision tool that misquotes its own evidence is worse than no tool.

This post covers the decision board my team built on [Hindsight, the open-source agent memory engine](https://github.com/vectorize-io/hindsight), and the five places where I moved a fact from "the model says" to "memory says".

![Precedent lines written from memory](images/split_screen_P-A.png)

## The setup

The board remembers every engineering decision a company made and how each one turned out. A new proposal comes in. The board recalls related memories, a small open model on Groq writes a verdict with precedents, and the board checks the answer against memory before showing it.

![Architecture: Hindsight memory and code produce the numbers, the model writes the reasons](images/architecture.png)

We tested it against a 28-decision history of a payments company we wrote for the purpose. Every decision and every outcome is a separate dated document in a Hindsight bank, tagged `decision:D-0xx`, `kind:<build|buy|migration|launch>` and `team:<name>`. Those tags turned out to matter more than anything else in the system.

## 1. Precedent lines: written from memory, not by the model

The model returns precedents like this: `D-014: Rewrote notification service, no spike, key-person risk noted, landed on time with no incident`. The first half was right. The second half was invented.

The fix: every cited decision is described again from its memory profile. That profile is built from one tag-filtered recall per decision, which returns only that decision's facts:

```python
result = "on time" if x["ratio"] <= 1.15 else "slipped"
conds = ", ".join(q for q in parts if q)
text = f"{_kind_word(x.get('kind'))}{' with ' + conds if conds else ''}. Took {x['ratio']}x its estimate ({result})."
if row["decision_id"] in hurt:
    text += " Caused an incident."
row.setdefault("model_said", row.get("what_happened", ""))
row["what_happened"] = text
```

The model's original words stay in the answer as `model_said`, so nothing is hidden. The label next to each line also comes from memory: *In the reference class*, *Same kind of work, but it had one named owner, a spike first*, or *Different kind of work (build), shown to compare*. The model used to label a near-identical migration "contrast case". Memory does not make that mistake, because it compares conditions instead of reading prose.

## 2. "On time" is not "safe"

One proposal: ship usage-based pricing on December 18, three weeks, billing config only. The model cited one past decision, a vendor purchase that landed on time, and said "proceed with caution".

Memory knew more. Six past launches matched this one. All six landed on time. Four of them caused incidents: a fee waiver double-applied to 412 merchants, CSV export broken for 1,900 merchants, two Sev-1s and a rollback, and a partner batch job hitting a rate limit.

The model missed it because it chose its evidence. So the incident check no longer looks only at what the model cited. It also checks every decision in the reference class:

```python
# Most of the class caused incidents: a warning the plan has to answer, whatever the verdict.
class_risk = bool(in_class) and 2 * len(rc["incidents"]) >= len(in_class)
if forecast["verdict"] == "go":
    forecast["verdict"] = "go_with_changes"
    forecast["verdict_from_history"] = True
    ...
elif class_risk and forecast["verdict"] == "go_with_changes":
    forecast["required_changes"] = [change] + forecast["required_changes"]
```

The card now says "4 of 6 of these caused incidents (D-007, D-011, D-022, D-027)", lists each one, and requires a ship date outside the holiday freeze and the last weeks of a quarter. December 18 is both.

A smaller lesson from the same check: Hindsight's extracted facts include negations such as "Zero SSO incidents" and "no customer-facing incidents". A plain keyword match counts those as incidents. The ranking strips negated phrases before it matches.

## 3. Failure patterns: counted, not narrated

The board has a "show failure patterns" button. The first version recalled outcomes and asked the model to summarize them. One run produced: "No named owner: the worst slip, 1.9x [D-024]." D-024 had a named owner.

Now the patterns are counted from the same per-decision profiles the forecast uses. Group by kind of work and by conditions, then take the median slip, the on-time count and the incident count. No model call:

- No single named owner, no spike (4 decisions): median slip 2.05x, 0 of 4 on time.
- Builds (5 decisions): median slip 1.90x, 0 of 5 on time.
- One named owner and a spike first (6 decisions): median slip 1.10x.
- Launches (6 decisions): 6 of 6 on time, but 4 of 6 caused incidents.

Every line lists its decision IDs. A judge or a skeptical VP can check any of them against the memory panel.

![Failure patterns counted from memory](images/patterns.png)

## 4. Teaching a fact: the model estimates the gap, a formula applies it

You can teach the board something new: "Dmitri Volkov is on leave Jan 5 to Apr 1." It goes into Hindsight with `retain`, tagged as a note. The board recalls it and asks the model one narrow question: how many weeks does this absence overlap the project? All of the overlap counts if no backup is named; a quarter of it if one is.

In one run the model answered "+13 weeks" and then set the on-time chance to 0%. A 0% contradicts the rule of succession the board uses everywhere else. That rule exists precisely to avoid 0% from a small sample. So the chance comes from a formula now:

```python
# p after = p before × weeks before ÷ weeks after. A formula, not the model's guess,
# so the change on screen is exactly what the note caused.
forecast["p_on_time"] = round(forecast["p_on_time"] * before / forecast["expected_weeks"], 1)
```

His leave overlaps the project for 87 days, 12.4 weeks, computed from the dates in code, so 18 weeks becomes 30.4, and 25% becomes 25 × 18 ÷ 30.4 = 14.8%. The forecast on screen stays as it was, and only the note is applied. Re-running the whole forecast would mix the note's effect with the model's run-to-run noise.

## 5. Reading conditions: explicit beats implied

The board reads three conditions from every proposal: a named owner, a spike, key-person risk. A rewritten proposal said both "The Platform team will take it on" and "Owner: Dmitri Volkov". The team phrase won, the board read "no owner", and a rewrite that fixed the problem was scored as if it had not.

The fix is one rule, "an explicit `Owner: Name` outranks a team-level phrase". I checked it against all 28 past decisions in memory before shipping it. The first version of that rule matched "owner and one" in a lesson sentence, and it broke D-003. Requiring the colon fixed it.

A day later a live rewrite wrote "Dmitri Volkov is the named owner" with no colon, and the score did not move. I added that phrasing too, and the same 28-decision check failed again: D-003's memory has the question "who is the single owner of the migration?". The final rule skips questions. Every parser change gets that check, because the parser decides which past decisions a proposal is compared with.

## What the model still does

Plenty. It writes the headline, the required changes, the rewrite and a pre-mortem dated after the project would end. I gave the pre-mortem the reference class, its ratios and the incidents as fixed facts. It went from "a 2.25-month delay" to "18 weeks, a 2.25x slip", and it placed both past incidents in the timeline.

The split I landed on: **the model writes language; memory supplies facts and numbers.** Every fact a reader might act on has a decision ID next to it.

## Lessons

1. **Assume the model will misquote memory, and check it.** Not often, but on a screen meant for decisions, once is enough.
2. **Tag at retain time so you can filter at recall time.** Every fix above relies on `tags=[f"decision:{did}"]` to fetch one decision's facts cleanly.
3. **Keep the model's words, but label them.** Storing `model_said` beside the memory-written line made debugging easy and kept the system honest.
4. **Count with code, write with the model.** Patterns, ratios and on-time chances are arithmetic over recalled facts. Let the model do the part it is good at.
5. **Test parser changes against all of memory, not one example.** A rule that fixes the case in front of you can quietly break a decision you are not looking at.

If you are building something similar, the [Hindsight documentation](https://hindsight.vectorize.io/) covers tags and tag-filtered recall. The piece on [what agent memory is](https://vectorize.io/what-is-agent-memory) is a good primer on why memory should hold outcomes, not just conversations.

The code for Hindsight Board is on GitHub: https://github.com/gkmanohar/hindsight-board. The 4-minute demo video is here: https://youtu.be/Fwr81ZF-FGs. Thanks to Code.in ([CODE.IN PAGE URL]) for the push to write this up. (On LinkedIn Articles, type @Code.in and pick their page to tag them.)
