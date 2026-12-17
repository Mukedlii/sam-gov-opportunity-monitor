"""SAM.gov Contract Opportunities — New & Amended Notices Only.

Reads SAM.gov's official public daily extract (Contract Opportunities
Data Services file — no API key, no account, no login) and returns
only new contract opportunities and amendments to already-published
ones, filtered by NAICS, PSC, set-aside, agency, place-of-performance
state, notice type and keywords. Delta state lives in a NAMED
key-value store, one record per filter combination, so scheduled runs
deliver only what changed. SAM.gov's own saved-search alerts do not
flag amendments; this Actor does.

Pricing (pay-per-event): "feed-check" $0.005 per run that reads the
official extract, "notice-new" $0.002 per new notice delivered,
"notice-amended" $0.010 per amendment delivered.
"""
import csv
import io
import os
import sys
import urllib.request
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from apify import Actor  # noqa: E402

from sam_core import (  # noqa: E402
    EXTRACT_URL, normalise_input, process_rows, state_key_for,
)

STORE_NAME = "sam-gov-monitor-state"


def _open_extract():
    req = urllib.request.Request(
        EXTRACT_URL,
        headers={"User-Agent": "sam-gov-opportunity-monitor/1.0 "
                               "(Apify Actor; official SAM.gov extract)"})
    resp = urllib.request.urlopen(req, timeout=120)  # follows 303 to S3
    text = io.TextIOWrapper(resp, encoding="cp1252", newline="")
    reader = csv.DictReader(text)
    if not reader.fieldnames or "NoticeId" not in reader.fieldnames:
        raise ValueError("extract did not start with the expected CSV "
                         "header (SAM.gov maintenance page?)")
    return reader


async def main() -> None:
    async with Actor:
        opts = normalise_input(await Actor.get_input() or {})
        Actor.log.info(
            "Filters: " + ", ".join(
                f"{k}={v}" for k, v in opts.items()))

        # A NAMED store is essential: Apify gives every run a fresh
        # default KV store, so delta state would never carry over.
        store = await Actor.open_key_value_store(name=STORE_NAME)
        skey = state_key_for(opts)
        record = await store.get_value(skey) or {"v": 1, "items": {}}
        items = record.get("items") or {}

        try:
            reader = _open_extract()
            rows, stats = process_rows(
                reader, opts, items, log=lambda m: Actor.log.info(m))
        except Exception as exc:  # noqa: BLE001 — never fail a run
            Actor.log.error(f"Extract unavailable: {exc}")
            await Actor.push_data({
                "eventType": "status",
                "status": "feed-unavailable",
                "detail": str(exc)[:300],
                "checkedAt": datetime.now(timezone.utc).isoformat(),
            })
            return

        record["items"] = items
        record["updatedAt"] = datetime.now(timezone.utc).isoformat()
        await store.set_value(skey, record)

        for row in rows:
            await Actor.push_data(row)

        Actor.log.info(
            f"Done: rows read={stats['rowsRead']}, "
            f"matched={stats['matched']}, new={stats['newCount']}, "
            f"amended={stats['amendedCount']}, "
            f"state size={stats['stateSize']}.")

        # Pay-per-event charging (best-effort).
        charges = [("feed-check", 1)]
        if stats["newCount"]:
            charges.append(("notice-new", stats["newCount"]))
        if stats["amendedCount"]:
            charges.append(("notice-amended", stats["amendedCount"]))
        for event_name, count in charges:
            try:
                await Actor.charge(event_name=event_name, count=count)
                Actor.log.info(f"Charged {count} x '{event_name}' event.")
            except Exception as exc:  # noqa: BLE001
                Actor.log.warning(f"'{event_name}' charge skipped: {exc}")
