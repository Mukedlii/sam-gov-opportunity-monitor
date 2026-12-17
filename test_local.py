"""Local test for the SAM.gov monitor core.

Uses a real slice of the official extract (/tmp/sam_head.bin, the
first ~6 MB downloaded from SAM.gov Data Services) and proves the
delta contract:
  run 1 -> baseline rows, all notice-new
  run 2 -> 0 rows on unchanged data
  run 3 -> amendments only (one deadline change, one new notice
           version under an already-tracked solicitation number)
  run 4 -> onlyNewAndChanged off returns the full matching set
"""
import copy
import csv
import io
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "src"))
from sam_core import normalise_input, process_rows, state_key_for  # noqa: E402

FIXTURE = "/tmp/sam_head.bin"


def load_rows():
    raw = open(FIXTURE, "rb").read().decode("cp1252", errors="replace")
    return list(csv.DictReader(io.StringIO(raw)))[:600]


def main():
    failures = []

    def check(name, cond, detail=""):
        print(("PASS " if cond else "FAIL ") + name + (f" — {detail}" if detail else ""))
        if not cond:
            failures.append(name)

    rows = load_rows()
    opts = normalise_input({"naicsCodes": ["5415"], "postedWithinDays": 7})
    key = state_key_for(opts)
    check("state key has no colon", ":" not in key, key)

    items = {}
    out1, st1 = process_rows(copy.deepcopy(rows), opts, items)
    check("run1 returns rows", len(out1) > 0, f"{len(out1)} rows")
    check("run1 all notice-new",
          all(r["eventType"] == "notice-new" for r in out1))
    check("run1 stats agree", st1["newCount"] == len(out1)
          and st1["amendedCount"] == 0, str(st1))

    out2, st2 = process_rows(copy.deepcopy(rows), opts, items)
    check("run2 returns 0 rows", len(out2) == 0, f"{len(out2)} rows")

    rows3 = copy.deepcopy(rows)
    with_sol = next(r for r in rows3
                    if r["NaicsCode"].startswith("5415") and r["Sol#"])
    clone = copy.deepcopy(with_sol)
    clone["NoticeId"] = "test-amendment-notice-0001"
    rows3.insert(0, clone)
    victim = next(r for r in rows3
                  if r["NaicsCode"].startswith("5415")
                  and r["NoticeId"] != clone["NoticeId"]
                  and r["Sol#"] != with_sol["Sol#"])
    victim["ResponseDeadLine"] = "01/31/2027 05:00 PM EST"

    out3, st3 = process_rows(rows3, opts, items)
    amended = [r for r in out3 if r["eventType"] == "notice-amended"]
    check("run3 returns only amendments",
          len(out3) == len(amended) and len(amended) >= 2,
          f"{len(amended)} amended of {len(out3)}")
    by_reason = {}
    for r in amended:
        by_reason.setdefault(r["amendmentReason"], []).append(r)
    check("run3 sees new-version amendment",
          "new-version-of-solicitation" in by_reason)
    dl = [r for r in by_reason.get("fields-changed", [])
          if "responseDeadline" in (r.get("changedFields") or [])]
    check("run3 names the changed deadline field", len(dl) == 1,
          f"{len(dl)} rows")

    out4, _ = process_rows(copy.deepcopy(rows),
                           normalise_input({"naicsCodes": ["5415"],
                                            "postedWithinDays": 7,
                                            "onlyNewAndChanged": False}),
                           {})
    check("onlyNewAndChanged off returns full set",
          len(out4) == st1["newCount"],
          f"{len(out4)} unique notices (of {st1['matched']} matched rows)")

    out5, _ = process_rows(copy.deepcopy(rows), normalise_input({}), {})
    check("zero-config default = NAICS 5415 baseline",
          len(out5) == len(out1), f"{len(out5)} rows")

    print("\nRESULT:", "ALL PASS" if not failures else
          f"{len(failures)} FAILURES: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
