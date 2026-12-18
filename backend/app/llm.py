"""Small LLM client for Groq's OpenAI-compatible API.

We avoid native function calling on purpose: on the small open models we use,
function calls fail too often. Instead we ask for JSON,
parse it defensively, and retry with a repair prompt when parsing fails.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from . import config

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


class LLMError(RuntimeError):
    pass


def extract_json(text: str) -> dict[str, Any]:
    """Pull the first JSON object out of model text. Handles code fences and prose."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    candidate = fenced.group(1) if fenced else None
    if candidate is None:
        start = text.find("{")
        if start == -1:
            raise ValueError("no JSON object found")
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : i + 1]
                    break
        if candidate is None:
            raise ValueError("unbalanced JSON object")
    return json.loads(candidate)


class GroqLLM:
    def __init__(self, api_key: str | None = None, model: str | None = None,
                 fallback: str | None = None, timeout: float = 60.0):
        self.api_key = api_key or config.GROQ_API_KEY
        self.models = [m for m in (model or config.GROQ_MODEL, fallback or config.GROQ_FALLBACK_MODEL) if m]
        self.timeout = timeout

    def _post(self, model: str, messages: list[dict], json_mode: bool, temperature: float) -> str:
        body: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        last: Exception | None = None
        for attempt in range(3):
            try:
                r = httpx.post(GROQ_URL, json=body, headers=headers, timeout=self.timeout)
                if r.status_code == 429:
                    # Each Groq model has its own per-minute token budget. A short wait is
                    # worth it; a long one is not, so move on to the fallback model at once.
                    wait = float(r.headers.get("retry-after") or 30)
                    if wait > 8:
                        raise LLMError(f"{model} rate limited for {wait:.0f}s")
                    time.sleep(wait + 0.5)
                    continue
                if r.status_code == 400 and json_mode:
                    body.pop("response_format", None)  # some models reject JSON mode
                    json_mode = False
                    continue
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"] or ""
            except LLMError:
                raise
            except (httpx.HTTPError, KeyError) as exc:
                last = exc
                time.sleep(0.8 * (attempt + 1))
        raise LLMError(f"{model} failed: {last}")

    def chat(self, system: str, user: str, temperature: float = 0.2) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for model in self.models:
            try:
                out = self._post(model, messages, json_mode=False, temperature=temperature)
            except LLMError:
                continue
            # Reasoning models can spend the whole reply on hidden reasoning and return no text.
            if re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip():
                return out
        raise LLMError("all models failed or returned no text")

    def json(self, system: str, user: str, temperature: float = 0.2) -> dict[str, Any]:
        """Ask for JSON. Retry once with a repair prompt if parsing fails."""
        messages = [
            {"role": "system", "content": system + "\nReturn only one JSON object. No prose."},
            {"role": "user", "content": user},
        ]
        last_err: Exception | None = None
        for model in self.models:
            try:
                raw = self._post(model, messages, json_mode=True, temperature=temperature)
                try:
                    return extract_json(raw)
                except (ValueError, json.JSONDecodeError) as exc:
                    repair = messages + [
                        {"role": "assistant", "content": raw[:2000]},
                        {"role": "user", "content": f"That was not valid JSON ({exc}). Return only the corrected JSON object."},
                    ]
                    return extract_json(self._post(model, repair, json_mode=True, temperature=0))
            except (LLMError, ValueError, json.JSONDecodeError) as exc:
                last_err = exc
        raise LLMError(f"could not get JSON: {last_err}")
