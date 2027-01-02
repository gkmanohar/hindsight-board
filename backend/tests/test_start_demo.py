"""The one-command starter (scripts/start_demo.py): the parts that can go wrong on a presenter's laptop.
CI also starts the whole demo with it (--offline) before the browser test; these check the rest without Docker."""
import importlib.util
import os
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "start_demo.py"


@pytest.fixture()
def sd(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("start_demo", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "BACKEND", tmp_path / "backend")
    monkeypatch.setattr(mod, "FRONTEND", tmp_path / "frontend")
    monkeypatch.setattr(mod, "LOGS", tmp_path / "logs")
    (tmp_path / "backend").mkdir()
    (tmp_path / "frontend").mkdir()
    return mod


def test_reads_the_key_from_backend_env(sd):
    (sd.BACKEND / ".env").write_text(
        "# comment\nHINDSIGHT_URL=http://localhost:8888\nGROQ_API_KEY=\"abc123\"  # my key\nUSE_REFLECT=0\n\nbroken line\n")
    env = sd.env_file()
    assert env["GROQ_API_KEY"] == "abc123" and env["HINDSIGHT_URL"] == "http://localhost:8888" and "broken line" not in env


def test_no_env_file_means_no_key(sd):
    assert sd.env_file() == {}


def test_docker_gets_the_key_only_through_the_environment(sd, monkeypatch):
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw.get("env") or {}))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(sd.subprocess, "run", fake_run)
    monkeypatch.setattr(sd.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(sd, "get", lambda *a, **k: None)         # Hindsight not running yet
    monkeypatch.setattr(sd, "wait_for", lambda *a, **k: True)
    monkeypatch.setattr(sd.Path, "home", classmethod(lambda cls: sd.LOGS.parent))
    sd.start_hindsight("SECRET-KEY-VALUE", "http://localhost:8888")
    cmd, env = next(c for c in calls if "run" in c[0])
    assert not any("SECRET-KEY-VALUE" in part for part in cmd)
    assert all(env[k] == "SECRET-KEY-VALUE" for k in sd.KEY_VARS)
    assert all(["-e", k] == cmd[cmd.index(k) - 1:cmd.index(k) + 1] for k in sd.KEY_VARS)
    assert cmd[cmd.index("--name") + 1] == sd.CONTAINER and cmd[-1] == sd.IMAGE


def test_page_is_built_only_when_its_code_changed(sd, monkeypatch):
    builds = []

    def fake_run(cmd, **kw):
        builds.append(cmd)
        stamp = sd.FRONTEND / ".next" / "BUILD_ID"
        stamp.parent.mkdir(exist_ok=True)
        stamp.write_text("x")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(sd.subprocess, "run", fake_run)
    src = sd.FRONTEND / "app" / "page.tsx"
    src.parent.mkdir()
    src.write_text("v1")
    assert sd.build_page("npm") and len(builds) == 1          # no build yet
    assert sd.build_page("npm") and len(builds) == 1          # nothing changed
    later = time.time() + 5
    os.utime(src, (later, later))                             # e.g. after git pull
    assert sd.build_page("npm") and len(builds) == 2


def test_a_failed_build_falls_back_to_development_mode(sd, monkeypatch):
    monkeypatch.setattr(sd.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1))
    assert sd.build_page("npm") is False


def test_an_untested_hindsight_version_gets_a_warning(sd, monkeypatch, capsys):
    monkeypatch.setattr(sd, "get", lambda url, **k: {"api_version": "9.9.9"})
    sd.check_version("http://localhost:8888")
    assert "WARN" in capsys.readouterr().out
    monkeypatch.setattr(sd, "get", lambda url, **k: {"api_version": sd.TESTED_VERSIONS[-1]})
    sd.check_version("http://localhost:8888")
    assert "WARN" not in capsys.readouterr().out and "latest" not in sd.IMAGE


def test_an_old_node_stops_with_a_clear_fix(sd, monkeypatch, capsys):
    monkeypatch.setattr(sd.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(sd.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "v18.19.0\n", ""))
    with pytest.raises(SystemExit):
        sd.check_frontend()
    assert "too old" in capsys.readouterr().out


def test_progress_line_names_both_loads_and_notices_ready(sd, monkeypatch):
    answers = {"/api/preflight": {"checks": {"memory_loading": "FAIL 12 retains still processing; wait and check again"}, "ready": False},
               "/api/history/sip/status": {"stored": 80}}
    monkeypatch.setattr(sd, "get", lambda url, **k: answers[url.replace(sd.API, "")])
    line, ready = sd.progress()
    assert "still reading 12" in line and "80 of 125" in line and not ready
    answers["/api/preflight"] = {"checks": {}, "ready": True}
    answers["/api/history/sip/status"] = {"stored": 125}
    line, ready = sd.progress()
    assert "loaded" in line and ready


def test_a_backend_left_in_the_other_mode_stops_with_a_fix(sd, monkeypatch, capsys):
    monkeypatch.setattr(sd, "get", lambda url, **k: {"demo_mode": "live"})
    with pytest.raises(SystemExit):
        sd.start_app("npm", offline=True, key="")
    assert "live mode, not saved" in capsys.readouterr().out


def test_a_busy_port_is_named(sd, monkeypatch, capsys):
    monkeypatch.setattr(sd, "get", lambda url, **k: None)
    monkeypatch.setattr(sd, "port_busy", lambda port: port == 8000)
    with pytest.raises(SystemExit):
        sd.start_app("npm", offline=True, key="")
    assert "port 8000 is used by another program" in capsys.readouterr().out


def test_every_run_calls_load_so_old_memory_gets_exact_tags(sd, monkeypatch, capsys):
    posts = []
    monkeypatch.setattr(sd, "post", lambda url, **k: posts.append(url) or {"retained_documents": 0, "tags_added": 56})
    monkeypatch.setattr(sd, "get", lambda url, **k: {"stored": 125})
    sd.load_memory()
    assert posts == [f"{sd.API}/api/forget-notes", f"{sd.API}/api/seed"]
    assert "added exact tags to 56" in capsys.readouterr().out


def test_groq_budget_warns_when_a_model_is_nearly_used_up(sd, monkeypatch, capsys):
    import email.message

    class R:
        def __init__(self, n):
            self.headers = email.message.Message()
            self.headers["x-ratelimit-remaining-requests"] = str(n)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    left = iter([80, 60, 3])
    sent = []
    monkeypatch.setattr(sd.urllib.request, "urlopen", lambda req, timeout: sent.append(req) or R(next(left)))
    assert sd.groq_budget("secret-key") == {"openai/gpt-oss-20b": 80, "openai/gpt-oss-120b": 60, "qwen/qwen3.8-27b": 3}
    out = capsys.readouterr().out
    assert "WARN" in out and "qwen3.8-27b 3" in out and "secret-key" not in out
    assert all(r.get_header("Authorization") == "Bearer secret-key" for r in sent)
