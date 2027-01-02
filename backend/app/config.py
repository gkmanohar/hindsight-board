"""Runtime settings, read from environment variables (or a .env file)."""
import os

from dotenv import load_dotenv

load_dotenv()

HINDSIGHT_URL = os.getenv("HINDSIGHT_URL", "http://localhost:8888")
HINDSIGHT_API_KEY = os.getenv("HINDSIGHT_API_KEY") or None
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
# Each Groq model has its own tokens-per-minute budget (8,000 on the free plan). Hindsight
# reflects on gpt-oss-120b, so the app's own calls use the other two models by default.
# (qwen/qwen3-32b was retired by Groq; qwen/qwen3.8-27b replaces it.)
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
GROQ_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "qwen/qwen3.8-27b")
GROQ_EXTRA_MODELS = [m for m in os.getenv("GROQ_EXTRA_MODELS", "openai/gpt-oss-120b").split(",") if m.strip()]
PLAN_CHECK_MODEL = os.getenv("PLAN_CHECK_MODEL", "openai/gpt-oss-120b")  # "is this a plan?" (see agents.is_a_plan)
MAIN_BANK = os.getenv("MAIN_BANK", "halcyon-board")
# Set USE_FAKE_MEMORY=1 only for offline tests. The demo must run on real Hindsight.
USE_FAKE_MEMORY = os.getenv("USE_FAKE_MEMORY", "0") == "1"

# How much memory Hindsight's reflect step reads. "mid" builds prompts over the Groq free plan's
# 8,000 tokens per request (HTTP 413), so the free plan needs "low". Paid plans can use "mid".
REFLECT_BUDGET = os.getenv("REFLECT_BUDGET", "low")
# Hindsight's reflect agent sends about 23,000 tokens in one request. The Groq free plan refuses any
# request over 8,000 (HTTP 413), and Hindsight retries for minutes first. USE_REFLECT=0 skips it:
# the board then recalls memories from Hindsight and asks the LLM directly. Paid plans: leave it on.
USE_REFLECT = os.getenv("USE_REFLECT", "1") != "0"
