"""Memory layer. All Hindsight calls live here.

HindsightStore talks to a real Hindsight server (retain / recall / reflect /
mental models). FakeStore is a keyword-matching stand-in used ONLY by offline
tests. The API reports which store is active so the demo never hides it.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from . import config

ID_RE = re.compile(r"\bD-\d{3}\b")

BANK_MISSION = (
    "You are the institutional memory of Halcyon Pay, a B2B payments company. "
    "You remember every engineering and product decision: the proposal, the stated assumptions, "
    "the named owner, the estimate, and what actually happened later. "
    "Your job is to judge new proposals by precedent. Always cite decision IDs such as D-003. "
    "Look for patterns across decisions: who owned them, whether a spike was done, "
    "whether a vendor existed, when they shipped, and whether a key person left."
)

DIRECTIVES = [
    ("cite-ids", "Always cite decision IDs (for example D-003) for every claim about the past."),
    ("no-invention", "Never invent history. If memory has no precedent, say so and give a wide uncertainty range."),
]

# On Groq's free plan one retain can wait a minute or more for token budget.
RETAIN_WAIT_SECONDS = 600
PATTERN_WAIT_SECONDS = 20  # below LIVE_TIMEOUT_SECONDS, so a slow refresh falls back to the saved text

PATTERN_QUESTION = (
    "Across all past decisions, which conditions most reliably predict slips, incidents or failures? "
    "For each pattern give the typical slip multiplier (actual weeks divided by estimated weeks), "
    "the decision IDs that show it, and the conditions that predicted success."
)


@dataclass
class Memory:
    id: str
    text: str
    type: str = "world"
    date: str | None = None
    document_id: str | None = None
    tags: list[str] = field(default_factory=list)
    decision_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def _mem(id_, text, type_="world", date=None, doc=None, tags=None) -> Memory:
    return Memory(id=str(id_), text=text, type=type_, date=date, document_id=doc,
                  tags=list(tags or []), decision_ids=sorted(set(ID_RE.findall(text))))


class MemoryStore(Protocol):
    name: str

    def ensure_bank(self, bank_id: str, name: str = ..., mission: str = ..., directives: bool = True) -> None: ...
    def retain(self, bank_id: str, content: str, *, context: str, timestamp: datetime,
               document_id: str, tags: list[str], wait: bool = True) -> None: ...
    def pending(self, bank_id: str) -> int: ...
    def recall(self, bank_id: str, query: str, limit: int = 8, tags: list[str] | None = None) -> list[Memory]: ...
    def reflect(self, bank_id: str, query: str, context: str, schema: dict) -> dict[str, Any]: ...
    def patterns(self, bank_id: str, refresh: bool = False) -> str: ...
    def delete_bank(self, bank_id: str) -> None: ...
    def forget(self, bank_id: str, document_id: str) -> None: ...
    def documents(self, bank_id: str) -> list[dict]: ...
    def queued_documents(self, bank_id: str) -> set[str]: ...
    def add_tags(self, bank_id: str, document_id: str, tags: list[str]) -> None: ...
    def cancel_queued(self, bank_id: str, prefix: str) -> int: ...


# Consolidated observations can carry a trailing "(mentioned_at=...)" tag. It is noise on screen.
_META_SUFFIX = re.compile(r"\s*\((?:mentioned_at|occurred_start|occurred_end)=[^)]*\)\s*$")


class HindsightStore:
    name = "hindsight"

    def __init__(self, base_url: str | None = None, api_key: str | None = None):
        self._base_url = base_url or config.HINDSIGHT_URL
        self._api_key = api_key or config.HINDSIGHT_API_KEY
        # The sync Hindsight client binds its HTTP session to the event loop of the thread
        # that first used it. The API calls Hindsight from many worker threads, so each
        # thread gets its own client. One shared client fails with
        # "Timeout context manager should be used inside a task".
        self._local = threading.local()
        self._models: dict[str, str] = {}

    @property
    def client(self):
        c = getattr(self._local, "client", None)
        if c is None:
            from hindsight_client import Hindsight

            c = Hindsight(base_url=self._base_url, api_key=self._api_key, timeout=180.0)
            self._local.client = c
        return c

    def ensure_bank(self, bank_id: str, name: str = "Halcyon Pay decision memory", mission: str = BANK_MISSION,
                    directives: bool = True) -> None:
        self.client.create_bank(
            bank_id=bank_id, name=name, mission=mission,
            disposition={"skepticism": 4, "literalism": 3, "empathy": 2},
        )
        if not directives:
            return
        for name, content in DIRECTIVES:
            try:
                self.client.create_directive(bank_id=bank_id, name=name, content=content, priority=1)
            except Exception:  # directive already exists
                pass

    def retain(self, bank_id, content, *, context, timestamp, document_id, tags, wait=True):
        """Queue the retain on Hindsight's worker, which waits out LLM rate limits by itself
        (a direct retain fails with HTTP 500 on a Groq 429). wait=True blocks until it is done."""
        res = self.client.retain(bank_id=bank_id, content=content, context=context, timestamp=timestamp,
                                 document_id=document_id, tags=tags, retain_async=True)
        op = getattr(res, "operation_id", None)
        if not wait or not op:
            return
        deadline = time.time() + RETAIN_WAIT_SECONDS
        while time.time() < deadline:
            st = self._http("GET", f"/v1/default/banks/{bank_id}/operations/{op}").json()
            if st.get("status") == "completed":
                return
            if st.get("status") in ("failed", "cancelled"):
                raise RuntimeError(f"retain {document_id} {st.get('status')}: {st.get('error_message')}")
            time.sleep(2)
        raise TimeoutError(f"retain {document_id} still queued after {RETAIN_WAIT_SECONDS}s")

    def pending(self, bank_id):
        """Retains Hindsight has not finished yet. Consolidation (observations) keeps running
        in the background after every retain, so it is not counted: recall works without it."""
        total = 0
        for status in ("pending", "processing"):
            r = self._http("GET", f"/v1/default/banks/{bank_id}/operations",
                           params={"status": status, "type": "retain", "limit": 1})
            if r.status_code == 200:
                total += int(r.json().get("total") or 0)
        return total

    def add_tags(self, bank_id, document_id, tags):
        """Add tags to a stored document and its memories without reading its text again (no LLM requests)."""
        r = self._http("PATCH", f"/v1/default/banks/{bank_id}/documents/{document_id}", json={"add_tags": tags})
        r.raise_for_status()

    def cancel_queued(self, bank_id, prefix):
        """Cancel retains still waiting whose document id starts with prefix (e.g. a note taught while Groq
        was slow), so they cannot appear in memory after they were forgotten."""
        n = 0
        r = self._http("GET", f"/v1/default/banks/{bank_id}/operations",
                       params={"status": "pending", "type": "retain", "limit": 100, "exclude_parents": "true"})
        if r.status_code != 200:
            return 0
        for o in r.json().get("operations", []):
            if str(o.get("document_id") or "").startswith(prefix) and o.get("id"):
                if self._http("DELETE", f"/v1/default/banks/{bank_id}/operations/{o['id']}").status_code < 300:
                    n += 1
        return n

    def queued_documents(self, bank_id):
        """Document ids of retains still waiting or running, so a second load does not queue them twice."""
        out: set[str] = set()
        for status in ("pending", "processing"):
            offset = 0
            while True:
                r = self._http("GET", f"/v1/default/banks/{bank_id}/operations",
                               params={"status": status, "type": "retain", "limit": 100, "offset": offset, "exclude_parents": "true"})
                if r.status_code != 200:
                    break
                body = r.json()
                out |= {o["document_id"] for o in body.get("operations", []) if o.get("document_id")}
                offset += 100
                if offset >= int(body.get("total") or 0):
                    break
        return out

    def _http(self, method, path, **kw):
        import httpx

        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        return httpx.request(method, f"{self._base_url.rstrip('/')}{path}", headers=headers, timeout=60, **kw)

    def recall(self, bank_id, query, limit=8, tags=None):
        # tags narrows recall to memories carrying one of them, e.g. ["decision:D-011"].
        extra = {"tags": tags, "tags_match": "any_strict"} if tags else {}
        res = self.client.recall(bank_id=bank_id, query=query, types=["world", "experience", "observation"],
                                 budget="mid", max_tokens=3000, **extra)
        out = []
        for r in (res.results or [])[:limit]:
            when = r.occurred_start or r.mentioned_at
            out.append(_mem(r.id, _META_SUFFIX.sub("", r.text or "").strip(), r.type or "world", str(when)[:10] if when else None,
                            r.document_id, r.tags))
        return out

    def reflect(self, bank_id, query, context, schema):
        kwargs = {"response_schema": schema} if schema else {}
        ans = self.client.reflect(bank_id=bank_id, query=query, context=context, budget=config.REFLECT_BUDGET, **kwargs)
        structured = getattr(ans, "structured_output", None)
        return {"structured": structured, "text": ans.text, "error": getattr(ans, "structured_output_error", None)}

    def patterns(self, bank_id, refresh=False):
        model_id = self._models.get(bank_id)
        if model_id is None:
            try:
                created = self.client.create_mental_model(
                    bank_id=bank_id, name="Failure patterns", source_query=PATTERN_QUESTION,
                    id="failure-patterns", trigger={"refresh_after_consolidation": True})
                model_id = getattr(created, "id", None) or "failure-patterns"
            except Exception:  # already exists from an earlier run
                model_id = "failure-patterns"
            self._models[bank_id] = model_id
            refresh = True
        before = None
        if refresh:
            before = self._read_model(bank_id, model_id)
            try:
                self.client.refresh_mental_model(bank_id=bank_id, mental_model_id=model_id)
            except Exception:
                pass
        # Hindsight rebuilds a mental model in the background, so content can be empty or
        # stale right after create/refresh. Wait until the refresh lands, up to a limit.
        deadline = time.time() + PATTERN_WAIT_SECONDS
        mm = self._read_model(bank_id, model_id)
        while time.time() < deadline:
            done = mm is not None and (mm.content or "").strip()
            if refresh and before is not None:
                done = done and mm.last_refreshed_at != before.last_refreshed_at
            if done:
                break
            time.sleep(1.0)
            mm = self._read_model(bank_id, model_id)
        content = (getattr(mm, "content", None) or "").strip()
        return content or "Hindsight is still building the failure patterns. Try again in a few seconds."

    def _read_model(self, bank_id, model_id):
        # Errors propagate: if Hindsight is unreachable, fail at once instead of polling
        # until the time limit, so the stage fallback answers fast.
        return self.client.get_mental_model(bank_id=bank_id, mental_model_id=model_id, detail="content")

    def documents(self, bank_id):
        """Every document in the bank, as {"id", "tags"}. The reference class is built from this list."""
        out, cursor = [], None
        for _ in range(50):  # paging guard
            params = {"limit": 200, **({"cursor": cursor} if cursor else {})}
            r = self._http("GET", f"/v1/default/banks/{bank_id}/documents", params=params)
            r.raise_for_status()
            body = r.json()
            out += [{"id": d["id"], "tags": d.get("tags") or []} for d in body.get("items", [])]
            cursor = body.get("next_cursor")
            if not cursor:
                break
        return out

    def forget(self, bank_id, document_id):
        """Delete one document (and the memories made from it), e.g. a note taught in rehearsal."""
        r = self._http("DELETE", f"/v1/default/banks/{bank_id}/documents/{document_id}")
        if r.status_code not in (200, 202, 204, 404):
            r.raise_for_status()

    def delete_bank(self, bank_id):
        try:
            self.client.delete_bank(bank_id)
        except Exception:
            pass


class FakeStore:
    """Offline stand-in for tests. Keyword overlap ranking, no learning."""
    name = "fake-offline"

    def __init__(self, llm=None):
        self.banks: dict[str, list[Memory]] = {}
        self.llm = llm

    def ensure_bank(self, bank_id, name=None, mission=None, directives=True):
        self.banks.setdefault(bank_id, [])

    def pending(self, bank_id):
        return 0

    def queued_documents(self, bank_id):
        return set()

    def cancel_queued(self, bank_id, prefix):
        return 0

    def add_tags(self, bank_id, document_id, tags):
        for m in self.banks.get(bank_id, []):
            if m.document_id == document_id:
                m.tags = [*m.tags, *(t for t in tags if t not in m.tags)]

    def retain(self, bank_id, content, *, context, timestamp, document_id, tags, wait=True):
        self.banks.setdefault(bank_id, []).append(
            _mem(f"{document_id}", content, "world", timestamp.date().isoformat(), document_id, tags))

    @staticmethod
    def _tokens(s: str) -> set[str]:
        return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if len(w) > 3}

    def recall(self, bank_id, query, limit=8, tags=None):
        q = self._tokens(query)
        pool = [m for m in self.banks.get(bank_id, []) if not tags or set(tags) & set(m.tags)]
        scored = sorted(pool, key=lambda m: -len(q & self._tokens(m.text)))
        hits = [m for m in scored if q & self._tokens(m.text)][: max(1, limit // 2)]
        by_id = {m.id: m for m in self.banks.get(bank_id, [])}
        out: list[Memory] = []
        for m in hits:  # pair each proposal with its outcome, like a real linked memory
            for mid in (m.id, m.id.replace("-proposal", "-outcome")):
                if mid in by_id and by_id[mid] not in out:
                    out.append(by_id[mid])
        return out[:limit]

    def reflect(self, bank_id, query, context, schema):
        mems = self.recall(bank_id, query + " " + context, 8)
        if schema is None:  # free-text reflect: let the caller's LLM fallback write it
            return {"structured": None, "text": "", "error": None}
        if self.llm is None:
            return {"structured": None, "text": "\n".join(m.text for m in mems), "error": "no llm"}
        prompt = (f"{query}\nContext: {context}\n\nMEMORIES:\n" +
                  "\n".join(f"- {m.text}" for m in mems) + f"\nAnswer as JSON matching: {schema}")
        return {"structured": self.llm.json("You are a decision-memory analyst.", prompt), "text": "", "error": None}

    def patterns(self, bank_id, refresh=False):
        return "(offline fake store: no mental model)"

    def documents(self, bank_id):
        seen = {}
        for m in self.banks.get(bank_id, []):
            if m.document_id:
                seen.setdefault(m.document_id, {"id": m.document_id, "tags": list(m.tags)})
        return list(seen.values())

    def forget(self, bank_id, document_id):
        self.banks[bank_id] = [m for m in self.banks.get(bank_id, []) if m.id != document_id]

    def delete_bank(self, bank_id):
        self.banks.pop(bank_id, None)


def make_store(llm=None) -> MemoryStore:
    return FakeStore(llm) if config.USE_FAKE_MEMORY else HindsightStore()


# ---- Rendering decisions into memory text -------------------------------------------------

def proposal_text(d: dict) -> str:
    slack = " ".join(f'[Slack] {s}' for s in d["slack"])
    owner = d["owner"]
    return (
        f"Decision {d['id']}: {d['title']}. Team: {d['team']}. Type: {d['kind']}. "
        f"Decided on {d['decided_at']}. Named owner: {owner}. "
        f"Spike or trial before committing: {'yes' if d['spike'] else 'no'}. "
        f"Key-person risk noted: {'yes' if d['key_person_risk'] else 'no'}. "
        f"Proposal: {d['proposal']} Stated assumptions: {'; '.join(d['assumptions'])}. "
        f"Estimate: {d['predicted_weeks']} weeks, {d['confidence']}% confident. {slack}"
    )


def outcome_text(d: dict) -> str:
    ratio = d["actual_weeks"] / d["predicted_weeks"]
    failed = "; ".join(d["failed_assumptions"]) or "none"
    return (
        f"Outcome of {d['id']} ({d['title']}), recorded {d['outcome_at']}: result {d['result']}. "
        f"Estimated {d['predicted_weeks']} weeks, took {d['actual_weeks']} weeks (slip ratio {ratio:.1f}x). "
        f"{d['outcome']} Assumptions that failed: {failed}. Lesson: {d['lesson']}"
    )


def tags_for(d: dict) -> list[str]:
    return [f"team:{d['team'].lower()}", f"kind:{d['kind']}", f"decision:{d['id']}"]


def _yes(v: bool) -> str:
    return "yes" if v else "no"


def proposal_tags(d: dict) -> list[str]:
    """The plan's conditions as exact tags, known on the day of the decision. Hindsight rephrases the text it
    extracts differently on each load; these tags come back exactly as stored."""
    return tags_for(d) + [f"named_owner:{_yes(not d['owner'].startswith('none'))}", f"spike:{_yes(d['spike'])}",
                          f"key_person_risk:{_yes(d['key_person_risk'])}"]


def outcome_tags(d: dict) -> list[str]:
    """The slip, as the outcome text states it (one decimal). Only on the outcome, so a replay cannot see it early."""
    return tags_for(d) + [f"slip:{d['actual_weeks'] / d['predicted_weeks']:.1f}"]


def retain_proposal(store: MemoryStore, bank: str, d: dict, wait: bool = True) -> None:
    store.retain(bank, proposal_text(d), context="decision proposal",
                 timestamp=datetime.fromisoformat(d["decided_at"]), document_id=f"{d['id']}-proposal",
                 tags=proposal_tags(d), wait=wait)


def retain_outcome(store: MemoryStore, bank: str, d: dict, wait: bool = True) -> None:
    store.retain(bank, outcome_text(d), context="decision outcome",
                 timestamp=datetime.fromisoformat(d["outcome_at"]), document_id=f"{d['id']}-outcome",
                 tags=outcome_tags(d), wait=wait)


def ensure_bank_safe(store: MemoryStore, bank: str) -> None:
    """Create the bank; ignore the error if it already exists."""
    try:
        store.ensure_bank(bank)
    except Exception as exc:
        if "exist" not in str(exc).lower() and "409" not in str(exc):
            raise
