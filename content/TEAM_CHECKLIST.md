# Who posts what

| | Member 1 | Member 2 | Member 3 |
|---|---|---|---|
| Article | `article_1_forecasting.md` | `article_2_replay.md` | `article_3_trust.md` |
| Main image | `images/split_screen_P-A.png` | `images/replay.png` | `images/patterns.png` |
| Where to publish | Medium | Dev.to | Hashnode |
| LinkedIn post | Post 1 in `linkedin_posts.md` | Post 2 | Post 3 |
| Reddit | r/llmdevs | r/aiagents | r/aimemory |
| Video | One team video on one YouTube channel. The other two share it. |||

Any platform from the guide works (Medium, Dev.to, Hashnode, Substack, LinkedIn Articles). Three different platforms reach more readers.

## Each member, in order

1. Read your article. Rewrite any sentence that does not sound like you. Keep every number.
2. Add the architecture diagram `images/architecture.png` near the top and your main image where the article marks it. Upload the images to the platform: a link to a local file does not work.
3. Check the three required links are in the article:
   - https://github.com/vectorize-io/hindsight
   - https://hindsight.vectorize.io/
   - https://vectorize.io/what-is-agent-memory
4. Replace `[CODE.IN PAGE URL]` in the last paragraph (the repo and video links are already there). On LinkedIn Articles, tag @Code.in instead of the link.
5. Search the article for the word "hackathon". It must not appear anywhere, tags included.
6. Publish publicly. Open the link in a private browser window to confirm it is public.
7. Post on LinkedIn: the main post from `linkedin_posts.md`, with the image, and `@Code.in` picked from the list. Then the first comment (your article URL) and the second comment (the Hindsight link).
8. Post the article link on your subreddit.
9. Put your three links (article, LinkedIn post, Reddit post) in the team sheet for the submission form.

## Before publishing: checklist from the guide

- [ ] A specific hook in the first lines (each article opens with a real number or a real wrong answer)
- [ ] At least one code snippet (each article has three or more)
- [ ] A before/after example
- [ ] An honest lesson (what failed)
- [ ] Images: architecture diagram plus one screenshot
- [ ] 800–1,500 words by Prompt 1, 1,200–2,000 by Prompt 2 (articles are 1,480–1,580 words with code, inside both if you count prose only)
- [ ] First person

## Video (the team)

1. Film the intro and wrap-up from `video_script.md`.
2. Record the voiceover over `demo_with_hindsight_1080p.mp4`.
3. Export at 1080p, 2–5 minutes.
4. Make the thumbnail with the Nano Banana prompt in `video_script.md`.
5. Upload publicly to YouTube with a title from `video_script.md` and the description template.
6. Add the video link to the team sheet.

## Keep out of every screenshot, post and video

- Groq API keys and any `.env` file
- `band/agent_config.yaml`
- Email addresses
