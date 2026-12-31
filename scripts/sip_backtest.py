"""Run the frozen SiP method on real data and print the scores.

    python scripts/sip_backtest.py            # test period, 2010-2014 (the result in the README)
    python scripts/sip_backtest.py --design   # design period, 2006-2009 (used to choose the method)

The method was frozen in commit 887e0f5 before the first test run. See backend/app/sip.py.
Data: SiP Task Effort Estimation, 2019, Dr Stephen Cullum / Software in Partnership Limited,
CC BY-NC-ND 4.0, https://github.com/Derek-Jones/SiP_dataset (original files in backend/data/sip/).
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from app import sip  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--design", action="store_true", help="score the design period instead of the test period")
ap.add_argument("--save", action="store_true", help="write the test summary to backend/data/sip_result.json")
args = ap.parse_args()
start, end = (2006, 2009) if args.design else (sip.TEST_FROM_YEAR, None)
result = sip.backtest(sip.load(), start, end)
print(json.dumps({"period": result["period"], "method": result["method"], "summary": result["summary"]}, indent=1))
if args.save and not args.design:
    out = Path(sip.__file__).resolve().parent.parent / "data" / "sip_result.json"
    out.write_text(json.dumps({"period": result["period"], "frozen_in_commit": "887e0f5", "method": result["method"],
                               "summary": result["summary"], "attribution": sip.ATTRIBUTION}, indent=1))
    print("saved", out)
