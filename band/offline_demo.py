"""Run the three Band agents offline, in the Band SDK's own test room, and print the conversation.

No Band account, Groq key or Hindsight server is needed. The agents are the real classes from
board_agents.py. The room is band-sdk's FakeAgentTools, which checks Band's rules (for example,
every message must mention someone). DEMO_MODE=saved makes @skeptic and @historian answer from
the saved rehearsal answers in backend/data/demo_cache.json.

    pip install -r band/requirements.txt
    python band/offline_demo.py

With a Band account, board_agents.py connects the same agents to a real room.
"""
from __future__ import annotations

import asyncio
import os
import sys
import textwrap
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("DEMO_MODE", "saved")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.chdir(HERE.parent / "backend")  # the backend reads backend/.env and backend/data from here

import board_agents as ba  # noqa: E402
from band.runtime.messages import PlatformMessage  # noqa: E402
from band.testing import FakeAgentTools  # noqa: E402

YOU = {"id": "user-1", "name": "You", "handle": "you", "type": "User", "role": "owner", "status": "active"}
PROPOSAL = ("Move billing events off the nightly batch jobs onto an event-driven architecture with a new "
            "schema registry. The Platform team will take it on. Estimate is 8 weeks. We are skipping a spike.")


def ask(agent: str, content: str, sender_type: str = "User") -> list[dict]:
    """Post one message to one agent in a fresh test room and return what the agent sent."""
    room = FakeAgentTools(participants=[YOU], room_id="room-1", agent_id=f"agent-{agent}")
    msg = PlatformMessage(id="m1", room_id="room-1", content=content, sender_id="user-1", sender_type=sender_type,
                          sender_name="You", message_type="text", metadata={},
                          created_at=datetime.now(timezone.utc))
    adapter = ba.BoardAgent(agent, *ba.AGENTS[agent])
    asyncio.run(adapter.on_message(msg, room, [], None, None, is_session_bootstrap=True, room_id="room-1"))
    return room.messages_sent


def show(who: str, text: str) -> None:
    print(f"\n{who}:")
    for line in text.splitlines():
        print(textwrap.fill(line, 100, initial_indent="  ", subsequent_indent="    "))


def main() -> None:
    print(f"Band SDK test room, DEMO_MODE={os.environ['DEMO_MODE']}")
    for agent in ("skeptic", "historian"):
        content = f"@{agent} {PROPOSAL}"
        show("You", content)
        for reply in ask(agent, content):
            assert reply["mentions"] == ["user-1"], "Band requires every reply to mention the sender"
            show(f"@{agent} (mentions You)", reply["content"])
    # A task in hours goes to the real company's (SiP) memory, the same code as the app's Real company section.
    content = "@skeptic 6h task by developer 58"
    show("You", content)
    for reply in ask("skeptic", content):
        assert reply["mentions"] == ["user-1"], "Band requires every reply to mention the sender"
        show("@skeptic (mentions You)", reply["content"])
    # Agents answer people only, so two agents can never reply to each other forever.
    print("\nA message from another agent gets no reply:", ask("skeptic", f"@skeptic {PROPOSAL}", "Agent") == [])


if __name__ == "__main__":
    main()
