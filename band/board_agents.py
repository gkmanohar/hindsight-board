"""Hindsight Board inside a Band room.

Three Band agents share one Hindsight bank:
  @historian  recalls what happened last time (Hindsight recall)
  @skeptic    gives the forecast, verdict and required changes (Hindsight recall, or reflect with USE_REFLECT=1).
              A task in hours ("@skeptic 6h task by developer 58") is forecast from the real SiP company's memory.
  @scribe     records outcomes back into memory: "@scribe D-029 took 14 weeks, slipped"

Setup (Band quickstart, docs.band.ai/quickstart):
  1. In app.band.ai > Agents > Connect remote agent, create historian, skeptic and scribe.
  2. Copy agent_config.example.yaml to agent_config.yaml and fill in IDs and API keys (never commit it):
       historian: {agent_id: "...", api_key: "..."}
       skeptic:   {agent_id: "...", api_key: "..."}
       scribe:    {agent_id: "...", api_key: "..."}
  3. pip install -r band/requirements.txt
  4. From the band/ folder: python board_agents.py
  5. Create a room with all three and post a proposal with @skeptic or @historian.

Why SimpleAdapter and not LangGraph: these agents run one fixed function each, with no
LLM choosing tools. SimpleAdapter hands us the raw message (not Band's formatted
model prompt) and the room tools directly, so the reply is posted for certain.

Tested offline with the SDK's FakeAgentTools room and a real Hindsight server
(tests/test_band_agents.py). offline_demo.py prints a full room conversation with no account.
Not yet run against a live Band account.

Without Hindsight (DEMO_MODE=saved, or memory unreachable), @historian and @skeptic answer the
four demo proposals from backend/data/demo_cache.json and say so. @scribe needs live memory.
"""
from __future__ import annotations

import asyncio
import logging
import re
import signal
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from band import Agent  # noqa: E402
from band.core.simple_adapter import SimpleAdapter  # noqa: E402

from app import config, demo_cache, history_api, sip_demo  # noqa: E402
from app.agents import advise_with_memory, gather_evidence  # noqa: E402
from app.seed_data import PROPOSALS  # noqa: E402
from app.llm import GroqLLM  # noqa: E402
from app.memory import make_store  # noqa: E402

log = logging.getLogger("board_agents")

llm = GroqLLM()
store = make_store(llm)
BANK = config.MAIN_BANK
# Band rooms wait on the reply; past this, answer with a short apology instead of silence.
REPLY_TIMEOUT_SECONDS = 60

# Band mentions arrive as @handle, @org/handle or the raw @[[uuid]] form.
_MENTION = re.compile(r"@\[\[[^\]]*\]\]|@[\w./-]+")


def clean(content: str) -> str:
    """The person's words without @mentions, ready to use as a proposal or outcome."""
    return re.sub(r"\s+", " ", _MENTION.sub(" ", content or "")).strip()


# The kind of work predicts slip best (every past build slipped 1.7x to 1.9x, every purchase landed within
# 1.2x), so a Band message must be read as one. The first verb decides: it reads 27 of the 28 past decision
# titles and all four demo proposals right (test_band_agents). Other words are the fallback.
VERBS = {"build": "build", "create": "build", "develop": "build", "write": "build",
         "buy": "buy", "purchase": "buy", "license": "buy", "subscribe": "buy", "outsource": "buy",
         "migrate": "migration", "move": "migration", "rewrite": "migration", "replace": "migration", "port": "migration",
         "upgrade": "migration", "extract": "migration", "adopt": "migration", "split": "migration",
         "launch": "launch", "ship": "launch", "release": "launch", "roll": "launch", "introduce": "launch",
         "hire": "hiring", "recruit": "hiring", "start": "process"}
KIND_WORDS = [("buy", r"\b(buy|purchase|vendor|licen[cs]e|subscription)\b"), ("build", r"\b(build|in-house|our own)\b"),
              ("migration", r"\b(migrat\w*|move|rewrite|replace)\b"), ("launch", r"\b(launch\w*|ship|release)\b")]


def kind_of(text: str) -> str:
    """build, buy, migration, launch, hiring or process, from the words of a proposal; unknown if none fits."""
    t = re.sub(r"^\W*(we (will|want to|plan to|should)|let's|lets|plan to|proposal:)\s+", "", text.strip().lower())
    first = re.match(r"[a-z]+", t)
    if first and first.group() in VERBS:
        return VERBS[first.group()]
    return next((k for k, rx in KIND_WORDS if re.search(rx, t)), "unknown")


def _proposal(text: str) -> dict:
    weeks = re.search(r"(\d+(?:\.\d+)?)\s*weeks?", text)
    return {"id": "band", "title": text[:60], "team": "unknown", "kind": kind_of(text),
            "date": datetime.now(timezone.utc).date().isoformat(), "text": text,
            "predicted_weeks": float(weeks.group(1)) if weeks else 8, "confidence": 80}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 3}


def saved_advice(text: str) -> dict | None:
    """The rehearsal answer for one of the demo proposals, when the posted text is that proposal.

    Matches when most of a demo proposal's words appear in the message, so a pasted
    proposal or its title both work. Anything else gets None and needs live memory."""
    words = _words(text)
    best, score = None, 0.0
    for p in PROPOSALS:
        for basis in (p["title"], p["text"]):
            want = _words(basis)
            share = len(want & words) / max(1, len(want))
            if share > score:
                best, score = p, share
    if best is None or score < 0.6:
        return None
    hit = demo_cache.lookup(demo_cache.key_for("advise", best))
    return hit and hit.get("payload")


SAVED_NOTE = "\n(Saved answer from rehearsal: live memory is not reachable from this machine.)"


def _short(text: str, limit: int = 220) -> str:
    """Cut a memory to about limit characters at a word boundary, so no word is chopped."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",;:") + " ..."


def _num(x) -> str:
    """18.0 -> 18, 16.7 -> 16.7, so replies read like a person wrote them."""
    try:
        return f"{float(x):g}"
    except (TypeError, ValueError):
        return str(x)


def historian(text: str) -> str:
    if demo_cache.DEMO_MODE == "saved":
        raise ConnectionError("offline mode")
    mems = gather_evidence(store, BANK, _proposal(text))[:5]
    if not mems:
        return "I have no memory of anything like this. Treat the estimate as a guess."
    lines = [f"- {m.date or 'undated'}: {_short(m.text)}" for m in mems]
    return "Closest precedents in memory:\n" + "\n".join(lines)


def historian_saved(text: str) -> str | None:
    adv = saved_advice(text)
    if not adv:
        return None
    lines = [f"- {m.get('date') or 'undated'}: {_short(m['text'])}" for m in adv["evidence"][:5]]
    return "Closest precedents in memory:\n" + "\n".join(lines) + SAVED_NOTE


# "6h", "6.5 hours" and "developer 58" / "person 58" / "by 58": a task for the real-company memory.
_HOURS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:h|hrs?|hours?)\b", re.I)
_PERSON = re.compile(r"\b(?:by\s+)?(?:developer|dev|person)\s+([\w.-]+)|\bby\s+([\w.-]+)", re.I)


def is_task(text: str) -> bool:
    """A task in hours, not a proposal that happens to mention hours ("24h support")."""
    return bool(_HOURS.search(text) and re.search(r"\btask\b", text, re.I) and not re.search(r"\bweeks?\b", text, re.I))


def task_forecast(text: str) -> str:
    """Forecast a task in hours from the real SiP company's Hindsight memory, through the same code as the app
    (so the offline answers saved in rehearsal work here too)."""
    hours = float(_HOURS.search(text).group(1))
    m = _PERSON.search(text)
    person = (m.group(1) or m.group(2)) if m else sip_demo.active_developers()[0]
    before = dict(history_api._state)
    history_api._state.update(store=store, offline=demo_cache.DEMO_MODE == "saved")
    try:
        f = history_api.forecast("sip", history_api.ForecastIn(estimate=hours, person=person))
    except history_api.HTTPException as exc:
        return f"I could not forecast that from the real-company memory: {exc.detail}."
    finally:
        history_api._state.update(before)  # this process may also serve the app
    if f["median_ratio"] is None:
        return f"Real-company memory has too few past tasks of this size before {f['estimated_on']}, so the {_num(hours)}h estimate stands."
    who = f"developer {person}'s" if f["tier"] == ["person", "size"] else "everyone's"
    low, high = f.get("range") or (None, None)
    likely = f", likely {_num(low)}h to {_num(high)}h" if low is not None else ""
    saved = SAVED_NOTE if f.get("source") == "saved" else ""
    return (f"Real company (SiP) memory: a {_num(hours)}h task by developer {person} should take about {_num(f['expected'])}h{likely}, "
            f"{_num(f['p_on_time'])}% chance of landing within 115% of the estimate. "
            f"Based on {f['n']} of {who} recent {f['size']} tasks, which took a median {_num(f['median_ratio'])}x their estimate. "
            f"{STRENGTH_NOTE.get(f.get('strength'), '')}{saved}")


STRENGTH_NOTE = {
    "strong": "Evidence: strong (20 or more of this person's own tasks of this size).",
    "medium": "Evidence: medium (20 or more tasks of this size, from everyone).",
    "weak": "Evidence: weak (fewer than 20 matching tasks), so treat this as a guess.",
}


def skeptic(text: str) -> str:
    if is_task(text):
        return task_forecast(text)
    if demo_cache.DEMO_MODE == "saved":
        raise ConnectionError("offline mode")
    p = _proposal(text)
    f = advise_with_memory(store, llm, BANK, p)[0]
    noun = {"buy": "purchase", "hiring": "hiring decision", "process": "process change"}.get(p["kind"], p["kind"])
    read = f"Read as a {noun}; compared with past {noun} decisions first.\n" if p["kind"] != "unknown" else ""
    return read + _say(f)


def skeptic_saved(text: str) -> str | None:
    if is_task(text):
        return None  # task_forecast already falls back to the saved answer itself
    adv = saved_advice(text)
    return _say(adv["with_memory"]) + SAVED_NOTE if adv else None


def _say(f: dict) -> str:
    cites = ", ".join(p["decision_id"] for p in f["precedents"]) or "no precedent"
    changes = "\n".join(f"- {c}" for c in f["required_changes"]) or "- none"
    return (f"{f['headline']}\nExpect {_num(f['expected_weeks'])} weeks, {_num(f['p_on_time'])}% chance of landing within plan. "
            f"Verdict: {f['verdict'].replace('_', ' ')}. Based on {cites}.\nChange before you start:\n{changes}")


def scribe(text: str) -> str:
    now = datetime.now(timezone.utc)
    store.retain(BANK, f"Outcome reported in Band: {text}", context="decision outcome",
                 timestamp=now, document_id=f"band-{now.strftime('%Y%m%d%H%M%S%f')}", tags=["source:band"])
    return "Remembered. The next forecast will use it."


USAGE = {
    "historian": "Post a proposal with @historian and I will find the closest past decisions.",
    "skeptic": ("Post a proposal with @skeptic, with an estimate in weeks, and I will forecast it from history. "
                "Or a task in hours, for example: @skeptic 6h task by developer 58."),
    "scribe": "Tell me how a decision turned out, for example: @scribe D-029 took 14 weeks, slipped.",
}


MAX_CHARS = 4000  # the same limit as the app: the model rejects much longer requests


class BoardAgent(SimpleAdapter[Any]):
    """Runs one board function on each message from a person and replies to that person."""

    def __init__(self, name: str, handler: Callable[[str], str],
                 saved: Callable[[str], str | None] | None = None):
        super().__init__()
        self.name = name
        self.handler = handler
        self.saved = saved  # rehearsal answer when live memory fails

    async def on_message(self, msg, tools, history, participants_msg, contacts_msg, *,
                         is_session_bootstrap: bool, room_id: str) -> None:
        # Only people get answers. Answering other agents can start an endless loop.
        if msg.sender_type != "User":
            await tools.no_reply(f"{self.name} ignores {msg.sender_type} messages")
            return
        text = clean(msg.content)
        if len(re.findall(r"\w", text)) < 10:  # empty, emoji only, "hi": say what to post instead
            answer = USAGE[self.name]
        elif len(text) > MAX_CHARS:
            answer = (f"That message is {len(text):,} characters. Post the plan in a few sentences "
                      f"(under {MAX_CHARS:,}): what you will do, who owns it, and how many weeks.")
        else:
            try:
                answer = await asyncio.wait_for(asyncio.to_thread(self.handler, text), REPLY_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                answer = (self.saved and self.saved(text)) or "Memory is slow right now. Ask me again in a minute."
            except Exception as exc:  # never leave the room hanging
                if demo_cache.DEMO_MODE != "saved":
                    log.exception("%s failed on %r", self.name, text)
                answer = (self.saved and self.saved(text)) or (
                    "Offline, I can answer only the four demo proposals." if demo_cache.DEMO_MODE == "saved" else
                    f"{demo_cache.plain_reason(f'{exc.__class__.__name__}: {exc}')} "
                    "I can always answer the four demo proposals. Try again in a minute.")
        # Band rejects a message with no mention, so always address the sender.
        await tools.send_message(answer, mentions=[msg.sender_id])


AGENTS: dict[str, tuple] = {"historian": (historian, historian_saved), "skeptic": (skeptic, skeptic_saved),
                             "scribe": (scribe, None)}


async def main() -> int:
    agents = {name: Agent.from_config(name, adapter=BoardAgent(name, fn, saved)) for name, (fn, saved) in AGENTS.items()}
    # Start each agent here, so a failed connection or a wrong key is reported loudly
    # instead of the process ending quietly.
    failed = []
    for name, agent in agents.items():
        try:
            await asyncio.wait_for(agent.start(), 30)
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{name}: {exc.__class__.__name__}: {exc}")
            continue
        if not agent.is_running:
            failed.append(f"{name}: did not connect (check its agent_id and api_key, and the log above)")
    if failed:
        print("FAIL  Band agents not online:\n  " + "\n  ".join(failed))
        await asyncio.gather(*(a.stop(timeout=5) for a in agents.values()), return_exceptions=True)
        return 1
    print("OK    historian, skeptic and scribe are online. Ctrl+C to stop.")

    # Three agents share one process, so the process owns Ctrl+C and stops all of them.
    # (Each Agent installing its own handler would overwrite the others.)
    loop = asyncio.get_running_loop()
    stopping = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stopping.set)
        except NotImplementedError:  # Windows: Ctrl+C raises KeyboardInterrupt instead
            pass
    runs = {name: asyncio.create_task(a.run_forever(install_signal_handlers=False)) for name, a in agents.items()}
    waiter = asyncio.create_task(stopping.wait())
    done, _ = await asyncio.wait([*runs.values(), waiter], return_when=asyncio.FIRST_COMPLETED)
    code = 0
    if waiter not in done:
        dropped = [n for n, t in runs.items() if t in done]
        print(f"FAIL  disconnected from Band: {', '.join(dropped)}. Stopping all agents; restart the script.")
        code = 1
    await asyncio.gather(*(a.stop(timeout=10) for a in agents.values()), return_exceptions=True)
    for t in [*runs.values(), waiter]:
        t.cancel()
    await asyncio.gather(*runs.values(), waiter, return_exceptions=True)
    return code


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(asyncio.run(main()))
