# LinkedIn posts: one for each member

Rules from the content guide, already applied below:
- Under 800 characters for the main post (each count is listed).
- No link and no hashtag in the first 2 lines.
- The project repo link is already in each main post.
- 3 to 5 hashtags, on the last line only. No #Hackathon, and no use of that word anywhere.
- Tag Code.in: type `@Code.in` and pick the company page from the list LinkedIn shows. A plain-text "@Code.in" is not a tag.
- First comment: your article URL. Second comment: the Hindsight GitHub link.
- Post a screenshot with each post (the file is named under each one).

Before posting, rewrite any sentence that does not sound like you. Keep the numbers as they are: they come from the saved replay run and the demo.

---

## Member 1 (article 1: forecasting)

Image: `content/images/split_screen_P-A.png`

```text
Our AI agent said a billing migration would take 8 weeks.
Its own memory said 18.

With my team I built Hindsight Board. It stores every past company decision and its outcome in Hindsight memory, then judges new proposals against them.

The change that mattered: the model no longer picks the number. Memory finds past decisions like this one, and the forecast is the estimate × their median slip.

Replay over 28 decisions, last 8:
With memory: 1.38 weeks average miss
Without memory: 3.62
Team's own estimates: 3.88

Code: https://github.com/gkmanohar/hindsight-board
Write-up in the first comment. Thanks @Code.in.

#AIAgents #Hindsight #AgentMemory #LLM
```

First comment:
```text
Full write-up: https://www.linkedin.com/pulse/i-stopped-letting-llm-forecast-hindsight-memory-does-now-manohar-ggubf/
```

Second comment:
```text
Memory layer we used: https://github.com/vectorize-io/hindsight
```

---

## Member 2 (article 2: the replay test)

Image: `content/images/replay.png`

```text
How do you prove an AI agent learns?
We replayed 28 past decisions in date order and scored every forecast before its outcome went into memory.

No peeking: a fresh Hindsight memory bank each run, and each outcome stored only after its forecast was scored.

First 8 decisions: 2.25 weeks average miss.
Last 8: 1.38.
The model without memory got worse over the same stretch, 2.75 to 3.62.

Two changes I tried made it worse, so I dropped them. The write-up shows both.

Code: https://github.com/gkmanohar/hindsight-board
Write-up in the first comment. Thanks @Code.in.

#AIAgents #AgentMemory #Hindsight #LLM
```

First comment:
```text
How the replay works, with the numbers: https://www.linkedin.com/pulse/how-i-tested-whether-my-agent-learns-replaying-28-donthula-gczsf
```

Second comment:
```text
Hindsight, the memory layer: https://github.com/vectorize-io/hindsight
```

---

## Member 3 (article 3: trust)

Image: `content/images/patterns.png`

```text
Our agent quoted its own memory wrong.
A project went from 9 weeks to 17, and the model called it "landed on time".

So we stopped letting the model write facts. In Hindsight Board, every number on the screen comes from memory with code: slip ratios, on-time counts, incidents. The model writes the reasons.

Five fixes, each from a real wrong answer:
precedent lines, incident checks, counted patterns, the note formula, the owner parser.

Code: https://github.com/gkmanohar/hindsight-board
Write-up in the first comment. Thanks @Code.in.

#AIAgents #AIMemory #Hindsight #LLM
```

First comment:
```text
The five fixes, with before and after: [YOUR ARTICLE URL]
```

Second comment:
```text
Hindsight, the memory layer: https://github.com/vectorize-io/hindsight
```

---

## Reddit (each member posts their own article once)

The guide asks for a link post in one of: r/llmdevs, r/sideproject, r/aiagents, r/aimemory. Use different subreddits so the three posts do not compete:

| Member | Subreddit | Title |
|---|---|---|
| 1 | r/llmdevs | I stopped letting the LLM forecast. Memory of past outcomes does it now |
| 2 | r/aiagents | How I tested whether my agent learns: replaying 28 decisions in date order |
| 3 | r/aimemory | My agent misread its own memory, so I made memory write the facts |

Post type: Link. Paste the article URL. Read each subreddit's rules first: some ask for a flair or a comment that says what you built. Answer comments in the first hour.
