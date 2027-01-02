"""Start the whole demo with one command, load any memory that is missing, and say whether it is ready.

    python scripts/start_demo.py              # live: Hindsight (Docker) + backend + frontend
    python scripts/start_demo.py --offline    # saved answers only: no Docker, no key, no internet
    python scripts/start_demo.py --no-load    # live, but do not queue missing memory (saves Groq's daily budget)
    python scripts/start_demo.py --check      # only print the stage check of an app that is already running

Works on Windows, macOS and Linux. Run it from the project folder, with the Python environment that has
backend/requirements.txt installed. It reads the Groq key from backend/.env and hands it to Docker through
the environment, so the key never appears on a command line or on screen.

Leave this window open during the demo. Ctrl+C stops the backend and the frontend. The Hindsight container
keeps running, and its memory stays on disk in ~/.hindsight-docker, so the next start is quick.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND, FRONTEND, LOGS = ROOT / "backend", ROOT / "frontend", ROOT / "logs"
HINDSIGHT, API, WEB = "http://localhost:8888", "http://localhost:8000", "http://localhost:3000"
CONTAINER = "hindsight-board-memory"
# Pinned, not "latest": a new Hindsight release cannot arrive on the laptop the day before the demo.
# 1.4.1 runs every call the app makes, and it opens memory written by 1.3.2 with the same forecasts (Jan 1 check).
IMAGE = os.environ.get("HINDSIGHT_IMAGE", "ghcr.io/vectorize-io/hindsight:1.4.1")
TESTED_VERSIONS = ("1.3.2", "1.4.1")
PLACEHOLDER = "your-groq-key"

# The same settings as the README's docker command (tested on a free Groq plan). Names in KEY_VARS get the
# Groq key from this process's environment: Docker's "-e NAME" with no value copies it without showing it.
KEY_VARS = ("HINDSIGHT_API_LLM_API_KEY", "HINDSIGHT_API_RETAIN_LLM_API_KEY", "HINDSIGHT_API_RETAIN_LLM_1_API_KEY",
            "HINDSIGHT_API_RETAIN_LLM_2_API_KEY", "HINDSIGHT_API_CONSOLIDATION_LLM_API_KEY")
SETTINGS = {
    "HINDSIGHT_API_LLM_PROVIDER": "groq", "HINDSIGHT_API_LLM_MODEL": "openai/gpt-oss-120b",
    "HINDSIGHT_API_LLM_GROQ_SERVICE_TIER": "on_demand",
    "HINDSIGHT_API_RETAIN_LLM_PROVIDER": "groq", "HINDSIGHT_API_RETAIN_LLM_MODEL": "openai/gpt-oss-120b",
    "HINDSIGHT_API_RETAIN_LLM_MAX_CONCURRENT": "1",
    "HINDSIGHT_API_RETAIN_LLM_1_PROVIDER": "groq", "HINDSIGHT_API_RETAIN_LLM_1_MODEL": "openai/gpt-oss-20b",
    "HINDSIGHT_API_RETAIN_LLM_2_PROVIDER": "groq", "HINDSIGHT_API_RETAIN_LLM_2_MODEL": "qwen/qwen3.8-27b",
    "HINDSIGHT_API_RETAIN_LLM_STRATEGY": '{"mode": "round-robin", "cooldown_seconds": 120}',
    "HINDSIGHT_API_RETAIN_MAX_COMPLETION_TOKENS": "6000",
    "HINDSIGHT_API_CONSOLIDATION_LLM_PROVIDER": "groq", "HINDSIGHT_API_CONSOLIDATION_LLM_MODEL": "qwen/qwen3.8-27b",
    "HINDSIGHT_API_CONSOLIDATION_LLM_MAX_CONCURRENT": "1",
    "HINDSIGHT_API_LLM_MAX_BACKOFF": "86400", "HINDSIGHT_API_RETAIN_LLM_MAX_BACKOFF": "86400",
    "HINDSIGHT_API_CONSOLIDATION_LLM_MAX_BACKOFF": "86400", "HINDSIGHT_API_REFLECT_LLM_MAX_BACKOFF": "86400",
    "HINDSIGHT_API_LLM_INITIAL_BACKOFF": "15", "HINDSIGHT_API_RETAIN_LLM_INITIAL_BACKOFF": "15",
    "HINDSIGHT_API_LLM_MAX_RETRIES": "8", "HINDSIGHT_API_RETAIN_LLM_MAX_RETRIES": "8",
    "HINDSIGHT_API_WORKER_MAX_SLOTS": "3", "HINDSIGHT_API_ENABLE_AUTO_CONSOLIDATION": "false",
}
WINDOWS = os.name == "nt"
children: list[subprocess.Popen] = []


def say(mark: str, text: str) -> None:
    print(f"  {mark:<5} {text}", flush=True)


def stop(text: str, fix: str = "") -> None:
    say("STOP", text)
    if fix:
        print(f"        Fix: {fix}")
    shutdown()
    sys.exit(1)


def get(url: str, timeout: float = 5) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            body = r.read()
            try:
                return json.loads(body)
            except ValueError:
                return {}
    except (urllib.error.URLError, OSError, TimeoutError):
        return None


def port_busy(port: int) -> bool:
    """True if something already listens on this port (it answered no health check, so it is not ours)."""
    import socket
    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def post(url: str, timeout: float = 60) -> dict | None:
    req = urllib.request.Request(url, data=b"{}", method="POST", headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return {"error": exc.code, "detail": exc.read().decode(errors="replace")[:200]}
    except (urllib.error.URLError, OSError, TimeoutError, ValueError):
        return None


def wait_for(url: str, seconds: int, what: str) -> bool:
    end = time.time() + seconds
    shown = False
    while time.time() < end:
        if get(url) is not None:
            return True
        if not shown and time.time() > end - seconds + 15:
            say("...", f"waiting for {what}")
            shown = True
        time.sleep(2)
    return False


def env_file() -> dict[str, str]:
    path = BACKEND / ".env"
    if not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.split(" #")[0].strip().strip('"').strip("'")
    return out


def spawn(cmd: list[str], cwd: Path, log: str, extra_env: dict[str, str]) -> subprocess.Popen:
    LOGS.mkdir(exist_ok=True)
    f = open(LOGS / log, "w", encoding="utf-8")  # noqa: SIM115 - stays open for the child's lifetime
    kw: dict = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}
    p = subprocess.Popen(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         env={**os.environ, **extra_env}, **kw)
    children.append(p)
    return p


def shutdown() -> None:
    for p in children:
        if p.poll() is not None:
            continue
        if WINDOWS:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
        else:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    children.clear()


def check_python() -> None:
    missing = []
    for mod in ("fastapi", "uvicorn", "dotenv", "hindsight_client"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        stop(f"this Python lacks {', '.join(missing)}",
             "turn on the project's Python environment, or run: pip install -r backend/requirements.txt")
    say("ok", f"Python {sys.version.split()[0]} with the backend packages")


def check_frontend() -> str:
    npm = shutil.which("npm")
    if not npm:
        stop("Node.js (npm) is not installed", "install Node.js 20 or newer from nodejs.org, then run this again")
    node = shutil.which("node")
    out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip() if node else ""
    major = int(out.lstrip("v").split(".")[0]) if out.lstrip("v").split(".")[0].isdigit() else 0
    if major < 20:
        stop(f"Node.js {out or 'unknown version'} is too old for the page (Next.js 16)",
             "install Node.js 20 or newer (the LTS version) from nodejs.org, then run this again")
    if not (FRONTEND / "node_modules").exists():
        say("...", "installing frontend packages (first run only, about a minute)")
        # npm ci installs exactly the versions in package-lock.json, the ones CI tests.
        if subprocess.run([npm, "ci"], cwd=FRONTEND).returncode != 0:
            stop("installing the frontend packages failed", "read the messages above; check the internet connection")
    say("ok", f"Node.js {out} and the frontend packages")
    return npm


def start_hindsight(key: str, url: str) -> None:
    if get(f"{url}/health") is not None:
        say("ok", f"Hindsight memory is running at {url}")
        check_version(url)
        return
    if "localhost" not in url and "127.0.0.1" not in url:
        stop(f"Hindsight at {url} does not answer", "check HINDSIGHT_URL and HINDSIGHT_API_KEY in backend/.env")
    docker = shutil.which("docker")
    if not docker:
        stop("Docker is not installed", "install Docker Desktop, start it, then run this again; or use --offline")
    if subprocess.run([docker, "info"], capture_output=True).returncode != 0:
        stop("Docker is installed but not running", "open Docker Desktop, wait until it says running, then run this again")
    state = subprocess.run([docker, "ps", "-a", "--filter", f"name=^{CONTAINER}$", "--format", "{{.State}}"],
                           capture_output=True, text=True).stdout.strip()
    env = {**os.environ, **{k: key for k in KEY_VARS}}
    if state:
        say("...", "starting the Hindsight container")
        subprocess.run([docker, "start", CONTAINER], capture_output=True, env=env)
    else:
        say("...", "creating the Hindsight container (the first time downloads the image: a few minutes)")
        data = Path.home() / ".hindsight-docker"
        data.mkdir(exist_ok=True)
        cmd = [docker, "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped",
               "-p", "8888:8888", "-p", "9999:9999", "-v", f"{data}:/home/hindsight/.pg0"]
        for k in KEY_VARS:
            cmd += ["-e", k]
        for k, v in SETTINGS.items():
            cmd += ["-e", f"{k}={v}"]
        r = subprocess.run(cmd + [IMAGE], env=env, capture_output=True, text=True)
        if r.returncode != 0:
            stop("Docker could not start Hindsight: " + (r.stderr.strip().splitlines() or ["no message"])[-1],
                 "if port 8888 is in use, close the other Hindsight window first")
    if not wait_for(f"{url}/health", 600, "Hindsight to start (up to 10 minutes the first time)"):
        stop("Hindsight did not start", f"see: docker logs {CONTAINER}")
    say("ok", f"Hindsight memory is running at {url}")
    check_version(url)


def check_version(url: str) -> None:
    v = (get(f"{url}/version") or {}).get("api_version")
    if v and v not in TESTED_VERSIONS:
        say("WARN", f"Hindsight {v} is running; the demo was tested on {' and '.join(TESTED_VERSIONS)}. "
                    "Run python scripts/verify_hindsight.py before going on stage")
    elif v:
        say("ok", f"Hindsight version {v} (tested)")


def start_app(npm: str, offline: bool, key: str) -> None:
    health = get(f"{API}/api/health")
    want = "saved" if offline else "live"
    if health is not None and health.get("demo_mode") not in (None, want):
        stop(f"a backend from an earlier run is still open, in {health.get('demo_mode')} mode, not {want}",
             "close the other window that runs it (or restart the laptop), then run this again")
    if health is not None:
        say("ok", f"backend already running at {API} ({want} mode, left as it is)")
    elif port_busy(8000):
        stop("port 8000 is used by another program", "close that program (or restart the laptop), then run this again")
    else:
        extra = {"DEMO_MODE": "saved"} if offline else {"GROQ_API_KEY": key}
        spawn([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "8000"], BACKEND, "backend.log", extra)
        if not wait_for(f"{API}/api/health", 120, "the backend"):
            stop("the backend did not start", f"read {LOGS / 'backend.log'}")
        say("ok", f"backend at {API}" + (" (offline: saved answers)" if offline else ""))
    if get(WEB) is not None:
        say("ok", f"page already running at {WEB}")
    elif port_busy(3000):
        stop("port 3000 is used by another program", "close that program (or restart the laptop), then run this again")
    else:
        prod = build_page(npm)
        spawn([npm, "run", "start" if prod else "dev", "--", "-p", "3000"], FRONTEND, "frontend.log", {})
        if not wait_for(WEB, 180, "the page"):
            stop("the page did not start", f"read {LOGS / 'frontend.log'}")
        say("ok", f"page at {WEB}" + ("" if prod else " (development mode)"))


def build_page(npm: str) -> bool:
    """Serve a production build: faster and steadier on stage than development mode. Build only when the page's
    code changed since the last build. If the build fails, fall back to development mode and say so."""
    stamp = FRONTEND / ".next" / "BUILD_ID"
    sources = [f for d in ("app", "components", "lib", "public") for f in (FRONTEND / d).rglob("*") if f.is_file()]
    sources += [FRONTEND / n for n in ("package.json", "next.config.ts") if (FRONTEND / n).exists()]
    if stamp.exists() and all(f.stat().st_mtime <= stamp.stat().st_mtime for f in sources):
        say("ok", "page build is up to date")
        return True
    say("...", "building the page (about a minute, only after the code changed)")
    LOGS.mkdir(exist_ok=True)
    with open(LOGS / "build.log", "w", encoding="utf-8") as f:
        ok = subprocess.run([npm, "run", "build"], cwd=FRONTEND, stdout=f, stderr=subprocess.STDOUT).returncode == 0
    if not ok:
        say("WARN", f"the build failed, so the page runs in development mode (see {LOGS / 'build.log'})")
    return ok


GROQ_MODELS = ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b")  # the app's and Hindsight's models
LOW = 25  # requests left today below which the demo could run short


def groq_budget(key: str) -> dict[str, int]:
    """Requests left today per Groq model, from Groq's own rate-limit headers (one 1-token request each).
    The free plan gives each model 100 requests a day: a memory load or a rehearsal on demo day can use them up."""
    left: dict[str, int] = {}
    for model in GROQ_MODELS:
        req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", method="POST",
                                     data=json.dumps({"model": model, "max_tokens": 1,
                                                      "messages": [{"role": "user", "content": "hi"}]}).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                              # Groq's front door refuses Python's default client name (error 1010).
                                              "User-Agent": "hindsight-board-start-demo"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                headers = r.headers
        except urllib.error.HTTPError as e:
            headers = e.headers
        except (urllib.error.URLError, OSError, TimeoutError):
            say("WARN", "could not reach Groq to count today's requests (check the internet connection)")
            return left
        try:
            left[model] = int(headers.get("x-ratelimit-remaining-requests", ""))
        except ValueError:
            continue
    if not left:
        say("WARN", "could not read today's Groq request counts (the key may be wrong; the demo can still run)")
    else:
        line = ", ".join(f"{m.split('/')[-1]} {n}" for m, n in left.items())
        if min(left.values()) < LOW:
            say("WARN", f"Groq requests left today: {line}. Low: live answers may switch to saved ones. "
                        "Do not load memory or rehearse again today; the limit refills over 24 hours")
        else:
            say("ok", f"Groq requests left today: {line}")
    return left


def load_memory() -> None:
    """Queue whatever memory is missing. Both loads skip what is already stored, so this is safe every time."""
    # A note taught in a practice run changes every forecast. The demo starts without any.
    if post(f"{API}/api/forget-notes", timeout=120) is None:
        say("WARN", "could not check memory for taught notes; the stage check below shows any that remain")
    # Every run: queues only missing decisions, and adds the exact tags to memory loaded before they existed.
    r = post(f"{API}/api/seed", timeout=300)
    if not r or "error" in r:
        say("WARN", f"could not load the decisions: {r}")
    else:
        if r.get("retained_documents"):
            say("...", f"loading {r['retained_documents']} company memories (Hindsight reads them in the background)")
        if r.get("tags_added"):
            say("ok", f"added exact tags to {r['tags_added']} memories loaded earlier (no re-reading needed)")
    st = get(f"{API}/api/history/sip/status", timeout=30) or {}
    stored, running = st.get("stored"), (st.get("job") or {}).get("state") == "running"
    if stored is not None and stored < 125 and not running:
        say("...", f"loading the real-company tasks ({stored} of 125 stored so far)")
        r = post(f"{API}/api/history/sip/load", timeout=120)
        if not r or "error" in r:
            say("WARN", f"could not queue the real-company tasks: {r}")


def report(offline: bool) -> bool:
    pf = get(f"{API}/api/preflight", timeout=60)
    if pf is None:
        say("FAIL", f"the backend at {API} does not answer")
        return False
    print("\nStage check")
    for name, value in pf.get("checks", {}).items():
        say("FAIL" if str(value).startswith("FAIL") else "ok", f"{name}: {value}")
    if not offline:
        st = get(f"{API}/api/history/sip/status", timeout=30) or {}
        n = st.get("stored")
        if n is not None:
            say("ok" if n >= 125 else "WAIT", f"real company memory: {n} of 125 tasks"
                + ("" if n >= 125 else " (until it is full, the demo clicks show the saved answers)"))
    missing = pf.get("missing") or []
    say("FAIL" if missing else "ok", "saved answers: " + (", ".join(missing) if missing else "every demo click is covered"))
    ready = bool(pf.get("ready"))
    print("\n  READY: open " + WEB if ready else "\n  NOT READY yet: see the lines marked FAIL or WAIT above")
    return ready


def progress() -> tuple[str, bool]:
    """One line on both memory loads, and whether the stage check passes now."""
    pf = get(f"{API}/api/preflight", timeout=60) or {}
    loading = str(pf.get("checks", {}).get("memory_loading", ""))
    n = "".join(ch for ch in loading.split("retains")[0] if ch.isdigit()) if "retains" in loading else ""
    st = get(f"{API}/api/history/sip/status", timeout=30) or {}
    company = f"company decisions: Hindsight is still reading {n}" if n else "company decisions: loaded"
    return f"{company}; real company: {st.get('stored')} of 125 tasks", bool(pf.get("ready"))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--offline", action="store_true", help="saved answers only: no Docker, no key, no internet")
    ap.add_argument("--check", action="store_true", help="only print the stage check of a running app")
    ap.add_argument("--no-load", action="store_true", help="do not queue missing memory (saves the Groq daily budget)")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    os.chdir(ROOT)
    # Each line appears at once, also in a log file; a character the console cannot show never crashes it.
    sys.stdout.reconfigure(line_buffering=True, errors="replace")
    for sig in ("SIGTERM", "SIGHUP", "SIGBREAK"):  # window closed or process stopped: clean up like Ctrl+C
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
    if a.check:
        sys.exit(0 if report(offline=False) else 1)
    print("Hindsight Board: starting the demo" + (" (offline)" if a.offline else ""))
    check_python()
    npm = check_frontend()
    cfg = env_file()
    key = ""
    if not a.offline:
        key = os.environ.get("GROQ_API_KEY") or cfg.get("GROQ_API_KEY", "")
        if not key or key == PLACEHOLDER:
            stop("no Groq key in backend/.env",
                 "copy .env.example to backend/.env and put your key after GROQ_API_KEY=, or use --offline")
        say("ok", "Groq key found (not shown)")
        groq_budget(key)
        start_hindsight(key, cfg.get("HINDSIGHT_URL", HINDSIGHT).rstrip("/"))
    start_app(npm, a.offline, key)
    if not a.offline and not a.no_load:
        load_memory()
    ready = report(a.offline)
    if not a.no_browser:
        webbrowser.open(WEB)
    if not children:
        return
    print("\nLeave this window open. Ctrl+C stops the backend and the page (memory stays on disk).")
    try:
        last = ""
        while True:
            time.sleep(60)
            if not ready and not a.offline:
                line, ready = progress()
                if ready:
                    say("ok", "memory has finished loading and the stage check passes")
                    print(f"\n  READY: open {WEB}\n")
                elif line != last:
                    say("...", line)
                    last = line
            for p in children:
                if p.poll() is not None:
                    stop(f"a part of the demo stopped (exit code {p.returncode})", f"read the files in {LOGS}")
    except KeyboardInterrupt:
        print("\nStopping the backend and the page.")
        shutdown()


if __name__ == "__main__":
    main()
