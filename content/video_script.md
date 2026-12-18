# Team video script

**Speakers:** M1 = Member 1 (forecasting), M2 = Member 2 (replay test), M3 = Member 3 (trust). Put your names in.

**How to read it:**
- Talk the way you would explain it to a friend at a desk. Don't read like a news anchor.
- Short pauses are fine. If you trip on a word, stop, wait two seconds, and say the sentence again. Cut the bad take later.
- Times in brackets match `demo_with_hindsight_1080p.mp4`. The captions on screen carry the exact numbers, so you don't need to say every one.
- Each line fits its scene at a relaxed pace. If you finish early, let the screen breathe. Silence is fine.

**Total:** intro 0:30 + screen recording 2:54 + wrap-up 0:25 = about 3:50.

---

## Part 1: Intro (talking head, 0:30)

*All three in frame, or each person filmed separately and joined.*

**M1:** Hi, I'm [NAME].
**M2:** I'm [NAME].
**M3:** And I'm [NAME].

**M1:** Every company makes the same mistakes twice. A migration slips, someone writes a post-mortem, and a year later a new team plans the same migration with the same estimate.

**M2:** The history is all there. Nobody reads it before the next decision.

**M3:** So we built Hindsight Board. It remembers every past decision and how it ended, and it uses that memory to judge the next one. Let us show you.

---

## Part 2: Voiceover over the screen recording (2:54)

**[0:00–0:09] Opening caption**
**M1:** This is Hindsight Board. We gave it the history of a payments company: 28 decisions, and what happened after each one.

**[0:09–0:20] Hindsight memory bank (dark screen)**
**M1:** And this is that history inside Hindsight. Each dot is a memory. This one is D-008, a plan to hire six contractors, with its date, its owner and its tags. The board reads from here.

**[0:20–0:32] Split screen appears**
**M1:** Here's a real proposal: move billing to a new architecture in eight weeks. Same model on both sides. Without memory: eight weeks, seventy percent. With memory: eighteen weeks, twenty-five percent.

**[0:32–0:38] Reference class caption**
**M1:** Where does eighteen come from? Two past migrations just like this one. They took about twice their estimate.

**[0:38–0:47] On time and incidents**
**M1:** Neither of them landed on time, and both caused incidents. The model didn't guess these numbers. Memory gave them, and plain arithmetic did the rest.

**[0:47–0:59] Memories it recalled**
**M1:** These are the memories Hindsight returned for this question. Every one has a date and a decision ID, so you can check any claim the board makes.

**[0:59–1:12] Post-mortem**
**M3:** Next, the post-mortem. Written before the project even starts. It's dated April 2027 and explains why this plan failed, and every cause points to a past decision.

**[1:12–1:24] Rewrite**
**M3:** Then we asked it to fix the plan: a named owner, a backup engineer, a one-week spike. The rewrite goes through the same memory check. Twenty-five percent becomes sixty-two.

**[1:24–1:32] Typing the note**
**M3:** Now we teach it something new. The owner is on leave until April.

**[1:32–1:41] Note applied**
**M3:** That note goes into Hindsight. The next answer recalls it, and the forecast moves from eighteen weeks to about thirty.

**[1:41–1:46] Switching proposals**
*(no line, let it play)*

**[1:46–1:56] Pricing launch**
**M3:** It isn't a pessimist. This pricing launch will probably ship on time. Past launches did. But four of six caused incidents, so it still asks for changes.

**[1:56–2:01] Switching proposals**
*(no line)*

**[2:01–2:08] Secrets vault**
**M3:** Buying a secrets vault instead? It says yes, go ahead. Four of the five tools this company bought before arrived on time.

**[2:08–2:20] Patterns**
**M2:** Nobody told it any of these patterns. It counts them from memory. Builds: none of five on time. Purchases: four of five.

**[2:20–2:34] Replay chart**
**M2:** But does it actually learn? To test that, we replayed all 28 decisions in date order. It had to forecast each one before the real outcome went into memory.

**[2:34–2:43] Average miss**
**M2:** Over the last eight decisions, memory missed by one point four weeks on average. Without memory, three point six. The team's own estimates, almost four.

**[2:43–2:54] Closing caption**
**M2:** Every company has this memory. It just sits there.

---

## Part 3: Wrap-up (talking head, 0:25)

**M1:** The biggest lesson for us: don't let the model pick the numbers. When we did, it agreed with whatever the team said.

**M3:** Let memory hold the facts. Let the model explain them.

**M2:** The code is on GitHub, and Hindsight is open source. Links are in the description. Thanks for watching.

---

## Recording tips

- **Mic:** a phone voice memo, held about a hand's width from your mouth, in a room with curtains or a bed. Not a bathroom or an empty room.
- **One person per take.** Record each speaker's lines as separate files, then place them on the timeline in CapCut.
- **Talking head:** a phone on a stand at eye level, a window in front of you, landscape mode, 1080p.
- **Pronunciation:** "D-008" is "D zero zero eight". "Hindsight" is one word.

## YouTube description (paste and fill in)

```text
Hindsight Board remembers every past company decision and how it turned out, using Hindsight agent memory, and forecasts new proposals against that history.

Code: https://github.com/gkmanohar/hindsight-board
Hindsight: https://github.com/vectorize-io/hindsight
Hindsight docs: https://hindsight.vectorize.io/
What is agent memory: https://vectorize.io/what-is-agent-memory

Articles:
https://www.linkedin.com/pulse/i-stopped-letting-llm-forecast-hindsight-memory-does-now-manohar-ggubf/
https://www.linkedin.com/pulse/how-i-tested-whether-my-agent-learns-replaying-28-donthula-gczsf
[ARTICLE 3 URL]

Built by [NAME 1], [NAME 2], [NAME 3].
```

## 5 YouTube titles

1. This AI Remembers Every Decision Your Company Made
2. My Agent Said 8 Weeks. Its Memory Said 18.
3. Forecasting Projects with Agent Memory: A Live Demo
4. An AI Board That Learns from Your Past Mistakes
5. Hindsight Memory vs No Memory: Same Model, Same Proposal

## Thumbnail prompt (Nano Banana)

```text
YouTube thumbnail, 16:9, 1280×720. Left half: a laptop screen showing a project card that reads "8 weeks" in large gray text with a small "no memory" label. Right half: the same card reading "18 weeks" in large bold red text with a small "with memory" label. Between them, a glowing vertical line. Top text in bold white sans-serif with a dark outline: "IT REMEMBERED". Dark navy background, soft teal glow behind the right card. Clean, flat style, high contrast, readable at small size. No logos, no faces, no extra text.
```

If you want a face on the thumbnail (it often gets more clicks), add your own photo in the editor, cut out, on the left edge.
