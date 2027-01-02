"""Band agents, driven through band-sdk's own FakeAgentTools room (which enforces Band's
rule that every message mentions someone). Skipped when band-sdk is not installed."""
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

os.environ["USE_FAKE_MEMORY"] = "1"
os.environ["DEV_STUB"] = "1"

import pytest

pytest.importorskip("band")
from band.runtime.messages import PlatformMessage  # noqa: E402
from band.testing import FakeAgentTools  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "band"))
import board_agents as ba  # noqa: E402
from app.memory import FakeStore, retain_outcome, retain_proposal  # noqa: E402
from app.seed_data import DECISIONS  # noqa: E402
from app.stub_llm import StubLLM  # noqa: E402

USER = {"id": "user-1", "name": "Priya", "handle": "priya", "type": "User", "role": "owner", "status": "active"}


@pytest.fixture(autouse=True)
def memory(monkeypatch):
    llm = StubLLM()
    store = FakeStore(llm)
    for d in DECISIONS:
        retain_proposal(store, ba.BANK, d)
        retain_outcome(store, ba.BANK, d)
    monkeypatch.setattr(ba, "llm", llm)
    monkeypatch.setattr(ba, "store", store)
    return store


def say(name, content, sender_type="User", sender_id="user-1"):
    tools = FakeAgentTools(participants=[USER], room_id="room-1", agent_id=f"agent-{name}")
    msg = PlatformMessage(id="m1", room_id="room-1", content=content, sender_id=sender_id, sender_type=sender_type,
                          sender_name="Priya", message_type="text", metadata={}, created_at=datetime.now(timezone.utc))
    adapter = ba.BoardAgent(name, *ba.AGENTS[name])
    asyncio.run(adapter.on_message(msg, tools, [], None, None, is_session_bootstrap=True, room_id="room-1"))
    return tools


def test_clean_removes_every_mention_form():
    assert ba.clean("@[[3f2a-uuid]] Move billing @skeptic to Kafka, @org/historian 8 weeks") == "Move billing to Kafka, 8 weeks"


def test_skeptic_replies_to_the_sender_with_a_forecast():
    tools = say("skeptic", "@skeptic Migrate search to OpenSearch. Platform team owns it. 6 weeks, no spike.")
    (m,) = tools.messages_sent
    assert m["mentions"] == ["user-1"] and "weeks" in m["content"] and "Verdict" in m["content"]


def test_historian_cites_past_decisions():
    tools = say("historian", "@[[agent-historian]] Migrate the search pipeline with no owner and no spike")
    (m,) = tools.messages_sent
    assert m["content"].startswith("Closest precedents") and "D-0" in m["content"]


def test_scribe_retains_the_clean_text(memory):
    say("scribe", "@scribe D-029 took 14 weeks, slipped. Nobody owned the cutover.")
    saved = [m.text for m in memory.banks[ba.BANK] if "Band" in m.text]
    assert saved == ["Outcome reported in Band: D-029 took 14 weeks, slipped. Nobody owned the cutover."]


def test_agents_ignore_other_agents_so_they_cannot_loop():
    tools = say("skeptic", "@skeptic what do you think?", sender_type="Agent", sender_id="agent-historian")
    assert tools.messages_sent == []


def test_empty_mention_gets_usage_help():
    (m,) = say("scribe", "@scribe").messages_sent
    assert "@scribe D-029" in m["content"]


def test_memory_failure_still_replies(monkeypatch):
    def broken(text):
        raise ConnectionError("down")
    monkeypatch.setitem(ba.AGENTS, "historian", (broken, ba.historian_saved))
    (m,) = say("historian", "@historian Rewrite payouts in Rust, 7 weeks").messages_sent
    assert "memory (Hindsight) is not reachable" in m["content"] and m["mentions"] == ["user-1"]
    assert "Error" not in m["content"]


def test_offline_skeptic_answers_a_demo_proposal_from_the_saved_run(monkeypatch):
    from app import demo_cache
    from app.seed_data import PROPOSALS
    monkeypatch.setattr(demo_cache, "DEMO_MODE", "saved")
    p = next(x for x in PROPOSALS if x["id"] == "P-A")
    saved = demo_cache.lookup(demo_cache.key_for("advise", p))
    if not saved:
        pytest.skip("no saved P-A answer in demo_cache.json")
    (m,) = say("skeptic", "@skeptic " + p["text"]).messages_sent
    weeks = saved["payload"]["with_memory"]["expected_weeks"]
    assert f"Expect {ba._num(weeks)} weeks" in m["content"] and "Saved answer from rehearsal" in m["content"]
    (h,) = say("historian", "@historian " + p["title"]).messages_sent
    assert "Closest precedents" in h["content"] and m["mentions"] == ["user-1"]


def test_offline_skeptic_is_honest_about_other_proposals(monkeypatch):
    from app import demo_cache
    monkeypatch.setattr(demo_cache, "DEMO_MODE", "saved")
    (m,) = say("skeptic", "@skeptic Rebuild the mobile app in Flutter. 10 weeks.").messages_sent
    assert "only the four demo proposals" in m["content"]


def _load_sip(store):
    from app import history, sip_demo
    for t in sip_demo.selection():
        store.retain(sip_demo.BANK, history.task_text(t), context="completed task",
                     timestamp=datetime.combine(t.completed_on, datetime.min.time()), document_id=t.id, tags=history.task_tags(t))
    history.forget_cache(sip_demo.BANK)


def test_skeptic_forecasts_a_task_in_hours_from_the_real_company(memory):
    _load_sip(memory)
    reply = say("skeptic", "@skeptic 6h task by developer 58").messages_sent[0]
    assert reply["mentions"] == ["user-1"]
    assert "Real company (SiP) memory: a 6h task by developer 58" in reply["content"] and "likely" in reply["content"]
    assert "Evidence: strong" in reply["content"]


def test_proposals_that_mention_hours_still_get_the_board():
    assert not ba.is_task("Run 24h support for the launch, estimate 6 weeks")
    assert ba.is_task("6.5 hours task for person 58") and ba.is_task("task: 4h by dev 58")


def test_person_is_read_from_common_phrasings():
    for text in ("6h task by developer 58", "task 6h developer 58", "6h task by 58", "6 hours task for person 58"):
        m = ba._PERSON.search(text)
        assert (m.group(1) or m.group(2)) == "58", text


def test_kind_of_work_is_read_from_the_message():
    """The kind decides the reference class, so a Band message gets the same forecast as the app."""
    from app.seed_data import PROPOSALS
    right = sum(ba.kind_of(d["title"]) == d["kind"] for d in DECISIONS)
    assert right >= 27  # D-014 "Rewrite ... in Go" is filed as a build
    assert [ba.kind_of(p["text"]) for p in PROPOSALS] == [p["kind"] for p in PROPOSALS]
    assert ba.kind_of("We want to buy a managed vault") == "buy" and ba.kind_of("Something vague") == "unknown"


def test_skeptic_in_band_gives_the_same_billing_forecast_as_the_app(memory):
    from app.agents import advise_with_memory
    from app.seed_data import PROPOSALS
    p = PROPOSALS[0]
    app_answer = advise_with_memory(memory, ba.llm, ba.BANK, p)[0]
    reply = ba.skeptic(p["text"])
    assert reply.startswith("Read as a migration")
    assert f"Expect {ba._num(app_answer['expected_weeks'])} weeks, {ba._num(app_answer['p_on_time'])}%" in reply


def test_the_app_form_reads_the_kind_with_the_same_verbs_as_band():
    """frontend/app/page.tsx kindOf mirrors kind_of; a verb added to one must be added to the other."""
    import re
    src = (Path(__file__).resolve().parents[2] / "frontend" / "app" / "page.tsx").read_text()
    block = src[src.index("const VERBS"):src.index("};", src.index("const VERBS"))]
    assert dict(re.findall(r"(\w+): \"(\w+)\"", block)) == ba.VERBS


def test_odd_band_messages_get_a_plain_reply_not_a_crash():
    for odd in ("@skeptic 🚀🔥💯🤖", "@skeptic hi there"):
        (m,) = say("skeptic", odd).messages_sent
        assert m["content"] == ba.USAGE["skeptic"]
    (m,) = say("skeptic", "@skeptic " + "Move search to OpenSearch. " * 400).messages_sent
    assert "characters" in m["content"] and "under 4,000" in m["content"]
