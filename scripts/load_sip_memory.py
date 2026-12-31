"""Load the SiP demo tasks (backend/app/sip_demo.py) into Hindsight and wait until they are stored.

    python scripts/load_sip_memory.py            # queue the tasks and wait
    python scripts/load_sip_memory.py --status   # how many are stored

On a free Groq plan this takes hours (one model call per task); Hindsight waits out rate limits itself.
Tasks already in the bank are skipped, so it is safe to run again.
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app import history, sip_demo  # noqa: E402
from app.memory import make_store  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--status", action="store_true")
args = ap.parse_args()
store = make_store()
want = sip_demo.selection()
if not args.status:
    loader = history.Loader()
    loader.start(store, sip_demo.BANK, want, sip_demo.NAME)
    while loader.status(sip_demo.BANK)["state"] == "running":
        time.sleep(1)
    print("queue:", loader.status(sip_demo.BANK))
while True:
    try:
        stored = len(history.memory_tasks(store, sip_demo.BANK, fresh=True))
        pending = store.pending(sip_demo.BANK)
    except Exception as exc:  # noqa: BLE001  Hindsight restarting: the queued tasks wait inside it
        print(f"{time.strftime('%H:%M:%S')} Hindsight not answering ({type(exc).__name__}); trying again in a minute", flush=True)
        stored = pending = None
    if stored is not None:
        print(f"{time.strftime('%H:%M:%S')} stored {stored} of {len(want)}, pending {pending}", flush=True)
    if args.status or pending == 0:
        break
    time.sleep(60)
