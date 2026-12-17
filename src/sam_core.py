"""Core logic for the SAM.gov Contract Opportunities monitor.

Data source: SAM.gov's official public daily extract
(ContractOpportunitiesFullCSV.csv, SAM.gov Data Services) — the data
path SAM.gov itself publishes for bulk use. No API key, no account,
no login, no proxy: one HTTPS download, regenerated once a day.

The extract holds every active notice, newest first. This module
streams it, applies the user's filters, and diffs the matches against
the previous run's snapshot (kept in a named key-value store) so a
scheduled run delivers only:

  * "notice-new"     — a solicitation seen for the first time, and
  * "notice-amended" — a solicitation seen before whose deadline,
                       description or terms changed, OR that SAM.gov
                       re-published as a new notice row under the same
                       solicitation number (how SAM.gov issues
                       amendments: new NoticeId, same Sol#).

SAM.gov's own saved-search alerts never flag amendments; about 45% of
notices are amended after publication, which is the gap this Actor
exists to close.
"""
import hashlib
import json
from datetime import date, timedelta

EXTRACT_URL = (
    "https://sam.gov/api/prod/fileextractservices/v1/api/download/"
    "Contract%20Opportunities/datagov/ContractOpportunitiesFullCSV.csv"
    "?privacy=Public"
)

STATE_KEY_PREFIX = "samgov-state-"  # KV keys must not contain ':'
MAX_STATE_ITEMS = 25000
STOP_AFTER_OLD_ROWS = 3000  # tolerate slight disorder in the file
DESCRIPTION_MAX_CHARS = 4000

# Fields whose change marks a notice as amended. Description is tracked
# by hash only (it can be long); the rest are stored verbatim so the
# amendment row can name exactly what changed.
WATCHED_FIELDS = [
    "ResponseDeadLine", "Title", "Type", "BaseType", "SetASideCode",
    "SetASide", "NaicsCode", "ClassificationCode", "PopState",
    "PopCity", "ArchiveDate", "Active",
]
FIELD_LABELS = {
    "ResponseDeadLine": "responseDeadline",
    "Title": "title",
    "Type": "noticeType",
    "BaseType": "baseType",
    "SetASideCode": "setAsideCode",
    "SetASide": "setAside",
    "NaicsCode": "naicsCode",
    "ClassificationCode": "pscCode",
    "PopState": "popState",
    "PopCity": "popCity",
    "ArchiveDate": "archiveDate",
    "Active": "active",
    "Description": "description",
}


def _str_list(value):
    if not value:
        return []
    if isinstance(value, str):
        value = [value]
    out = []
    for item in value:
        s = str(item).strip()
        if s:
            out.append(s)
    return out


def normalise_input(raw):
    """Sanitise user input; never raises. Empty/garbled input falls
    back to the documented zero-config default (NAICS 5415*, last
    7 days) so a bare run always produces a meaningful sample."""
    raw = raw or {}
    opts = {
        "keywords": _str_list(raw.get("keywords")),
        "naicsCodes": _str_list(raw.get("naicsCodes")),
        "pscCodes": _str_list(raw.get("pscCodes")),
        "setAsideCodes": [s.upper() for s in _str_list(
            raw.get("setAsideCodes"))],
        "agencies": _str_list(raw.get("agencies")),
        "states": [s.upper() for s in _str_list(raw.get("states"))],
        "noticeTypes": _str_list(raw.get("noticeTypes")),
        "onlyNewAndChanged": raw.get("onlyNewAndChanged", True) is not False,
    }
    try:
        days = int(raw.get("postedWithinDays") or 7)
    except (TypeError, ValueError):
        days = 7
    opts["postedWithinDays"] = min(max(days, 1), 90)
    try:
        cap = int(raw.get("maxItems") or 500)
    except (TypeError, ValueError):
        cap = 500
    opts["maxItems"] = min(max(cap, 1), 5000)

    has_any_filter = any(opts[k] for k in (
        "keywords", "naicsCodes", "pscCodes", "setAsideCodes",
        "agencies", "states", "noticeTypes"))
    if not has_any_filter:
        opts["naicsCodes"] = ["5415"]  # zero-config default
    return opts


def state_key_for(opts):
    """One state record per filter combination, so different saved
    searches never pollute each other's delta."""
    sig_src = json.dumps({k: opts[k] for k in (
        "keywords", "naicsCodes", "pscCodes", "setAsideCodes",
        "agencies", "states", "noticeTypes")}, sort_keys=True)
    digest = hashlib.sha256(sig_src.encode("utf-8")).hexdigest()[:16]
    return STATE_KEY_PREFIX + digest


def _row_key(row):
    sol = (row.get("Sol#") or "").strip()
    if sol:
        return "sol-" + sol
    return "notice-" + (row.get("NoticeId") or "").strip()


def _desc_hash(row):
    desc = row.get("Description") or ""
    return hashlib.sha256(desc.encode("utf-8", "replace")).hexdigest()


def watched_snapshot(row):
    snap = {f: (row.get(f) or "").strip() for f in WATCHED_FIELDS}
    snap["DescriptionHash"] = _desc_hash(row)
    return snap


def fingerprint(snap):
    return hashlib.sha256(
        json.dumps(snap, sort_keys=True).encode("utf-8")).hexdigest()


def diff_fields(old_snap, row):
    changed = []
    for f in WATCHED_FIELDS:
        if old_snap.get(f, "") != (row.get(f) or "").strip():
            changed.append(FIELD_LABELS[f])
    if old_snap.get("DescriptionHash") != _desc_hash(row):
        changed.append("description")
    return changed


def matches(row, opts):
    title = (row.get("Title") or "")
    if opts["keywords"]:
        low = title.lower()
        if not any(k.lower() in low for k in opts["keywords"]):
            return False
    if opts["naicsCodes"]:
        naics = (row.get("NaicsCode") or "").strip()
        if not any(naics.startswith(p) for p in opts["naicsCodes"]):
            return False
    if opts["pscCodes"]:
        psc = (row.get("ClassificationCode") or "").strip()
        if not any(psc.startswith(p) for p in opts["pscCodes"]):
            return False
    if opts["setAsideCodes"]:
        if (row.get("SetASideCode") or "").strip().upper() \
                not in opts["setAsideCodes"]:
            return False
    if opts["agencies"]:
        dept = (row.get("Department/Ind.Agency") or "").lower()
        if not any(a.lower() in dept for a in opts["agencies"]):
            return False
    if opts["states"]:
        if (row.get("PopState") or "").strip().upper() \
                not in opts["states"]:
            return False
    if opts["noticeTypes"]:
        ntype = (row.get("Type") or "").strip().lower()
        if ntype not in [t.lower() for t in opts["noticeTypes"]]:
            return False
    return True


def _posted_date(row):
    raw = (row.get("PostedDate") or "")[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def to_output(row, event_type, changed_fields=None, reason=None):
    desc = row.get("Description") or ""
    out = {
        "eventType": event_type,
        "noticeId": (row.get("NoticeId") or "").strip(),
        "title": (row.get("Title") or "").strip(),
        "solNumber": (row.get("Sol#") or "").strip(),
        "agency": (row.get("Department/Ind.Agency") or "").strip(),
        "subTier": (row.get("Sub-Tier") or "").strip(),
        "office": (row.get("Office") or "").strip(),
        "postedDate": (row.get("PostedDate") or "").strip(),
        "responseDeadline": (row.get("ResponseDeadLine") or "").strip(),
        "noticeType": (row.get("Type") or "").strip(),
        "baseType": (row.get("BaseType") or "").strip(),
        "setAsideCode": (row.get("SetASideCode") or "").strip(),
        "setAside": (row.get("SetASide") or "").strip(),
        "naicsCode": (row.get("NaicsCode") or "").strip(),
        "pscCode": (row.get("ClassificationCode") or "").strip(),
        "popCity": (row.get("PopCity") or "").strip(),
        "popState": (row.get("PopState") or "").strip(),
        "popZip": (row.get("PopZip") or "").strip(),
        "popCountry": (row.get("PopCountry") or "").strip(),
        "active": (row.get("Active") or "").strip(),
        "archiveDate": (row.get("ArchiveDate") or "").strip(),
        "awardNumber": (row.get("AwardNumber") or "").strip(),
        "awardDate": (row.get("AwardDate") or "").strip(),
        "awardAmount": (row.get("Award$") or "").strip(),
        "awardee": (row.get("Awardee") or "").strip(),
        "link": (row.get("Link") or "").strip(),
        "additionalInfoLink": (row.get("AdditionalInfoLink") or "").strip(),
        "description": desc[:DESCRIPTION_MAX_CHARS],
    }
    if event_type == "notice-amended":
        out["changedFields"] = changed_fields or []
        out["amendmentReason"] = reason or "fields-changed"
    return out


def process_rows(rows, opts, items, log=lambda m: None):
    """Diff a stream of extract rows against `items` (the state dict,
    mutated in place). Returns (output_rows, stats)."""
    cutoff = date.today() - timedelta(days=opts["postedWithinDays"] - 1)
    out_rows = []
    stats = {"rowsRead": 0, "matched": 0, "newCount": 0,
             "amendedCount": 0, "skippedOld": 0}
    seen_this_run = set()
    old_streak = 0

    for row in rows:
        stats["rowsRead"] += 1
        posted = _posted_date(row)
        if posted is not None and posted < cutoff:
            stats["skippedOld"] += 1
            old_streak += 1
            if old_streak >= STOP_AFTER_OLD_ROWS:
                log(f"Stopping early: {STOP_AFTER_OLD_ROWS} consecutive "
                    f"rows older than {cutoff}.")
                break
            continue
        old_streak = 0
        if not matches(row, opts):
            continue
        stats["matched"] += 1

        key = _row_key(row)
        if key in seen_this_run:
            # The file is newest-first: the first version of a notice
            # in this run is the current one. Later rows with the same
            # key are superseded versions — ignore them entirely so
            # they can neither emit nor regress the snapshot.
            continue
        seen_this_run.add(key)
        notice_id = (row.get("NoticeId") or "").strip()
        snap = watched_snapshot(row)
        fp = fingerprint(snap)
        entry = items.get(key)

        if not opts["onlyNewAndChanged"]:
            out_rows.append(to_output(row, "notice-new"))
            stats["newCount"] += 1
        elif entry is None:
            out_rows.append(to_output(row, "notice-new"))
            stats["newCount"] += 1
        else:
            known_ids = entry.get("n", [])
            changed = diff_fields(entry.get("w", {}), row)
            if notice_id and notice_id not in known_ids:
                out_rows.append(to_output(
                    row, "notice-amended", changed,
                    reason="new-version-of-solicitation"))
                stats["amendedCount"] += 1
            elif changed:
                out_rows.append(to_output(
                    row, "notice-amended", changed,
                    reason="fields-changed"))
                stats["amendedCount"] += 1

        # Merge this version into state.
        if entry is None:
            items[key] = {"f": fp, "w": snap, "n": [notice_id] if notice_id
                          else [], "d": (row.get("PostedDate") or "")[:10]}
        else:
            ids = entry.get("n", [])
            if notice_id and notice_id not in ids:
                ids.append(notice_id)
                entry["n"] = ids[-10:]
            entry["f"] = fp
            entry["w"] = snap
            entry["d"] = max(entry.get("d", ""),
                             (row.get("PostedDate") or "")[:10])

        if len(out_rows) >= opts["maxItems"]:
            log(f"maxItems ({opts['maxItems']}) reached; stopping.")
            break

    # Prune state so a broad saved search cannot grow without bound.
    if len(items) > MAX_STATE_ITEMS:
        keep = sorted(items.items(),
                      key=lambda kv: kv[1].get("d", ""), reverse=True)
        items.clear()
        items.update(dict(keep[:MAX_STATE_ITEMS]))
        log(f"State pruned to {MAX_STATE_ITEMS} entries.")

    stats["stateSize"] = len(items)
    return out_rows, stats
