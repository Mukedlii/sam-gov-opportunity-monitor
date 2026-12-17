# SAM.gov Contract Opportunities — New & Amended Notices Only (No API Key)

**SAM.gov's own saved-search alerts never tell you when a notice you already found gets amended. This Actor does.**

About **45% of federal contract opportunities are amended after publication** — deadlines move, descriptions change, terms shift — and if you are tracking a solicitation in a spreadsheet, you find out late or never. This Actor watches the official SAM.gov data for you and, on every scheduled run, delivers **only** what is new and what changed:

- 🆕 **`notice-new`** — opportunities matching your filters, seen for the first time
- ✏️ **`notice-amended`** — previously published notices whose **deadline, description or terms changed**, including the ones SAM.gov re-publishes as a new version under the same solicitation number — with a `changedFields` list naming exactly what changed

No SAM.gov API key, no SAM.gov account, no login. The Actor reads the **official public daily extract** that SAM.gov Data Services publishes for bulk use (`ContractOpportunitiesFullCSV.csv`) — the sanctioned data path, not a scrape of the website.

## Why not just use SAM.gov alerts?

| | SAM.gov saved-search alerts | This Actor |
|---|---|---|
| Amendment alerts on notices you follow | ❌ No — manual per-notice "follow", and it only says "changed", not what | ✅ Yes — with the changed fields named |
| Alert content | Subject lines; notice body often missing | Full structured row: deadline, NAICS, PSC, set-aside, place of performance, description |
| Missed / days-late alerts | Documented, frequent | One deterministic daily diff of the official file |
| NAICS precision | Keyword bleed into wrong NAICS is a top complaint | Exact NAICS prefix matching on the code itself |
| Output | Email inbox | JSON/CSV dataset, API, webhooks, integrations |

## Filters

Build your saved search once; the delta state is kept **per filter combination**, so you can run several searches side by side:

- **NAICS codes / prefixes** — `5415` matches all of 5415xx
- **PSC codes / prefixes**
- **Set-aside codes** — `SBA`, `SDVOSBC`, `HZC`, `WOSB`, `EDWOSB`, `8A`, …
- **Agency** name fragments
- **Place-of-performance states**
- **Notice types** — Solicitation, Combined Synopsis/Solicitation, Sources Sought, Presolicitation, Special Notice, Award Notice, …
- **Keywords** in the title
- **Posted within N days** window (the extract is regenerated once a day, ~04:30 UTC)

Leave everything empty and you get the zero-config sample: **NAICS 5415\* posted in the last 7 days**.

## How the delta works

1. **First run** — every matching notice in the window is delivered as `notice-new` (your baseline) and snapshotted.
2. **Scheduled runs** (daily is ideal) — only first-seen notices and amendments are delivered. An unchanged feed delivers **zero rows**.
3. Amendments are detected two ways: a tracked notice whose watched fields changed, and a **new notice version published under an already-tracked solicitation number** — which is how SAM.gov issues amendments.

Turn **Only new & amended notices** off if you want the full matching set on every run instead.

## Pricing

Pay per event — you pay for delivered signal, not for polling:

| Event | Price | When |
|---|---|---|
| Feed check | **$0.005** | Once per run that reads the official extract |
| New notice delivered | **$0.002** ($2.00 / 1,000) | Per `notice-new` row |
| Amendment delivered | **$0.010** ($10.00 / 1,000) | Per `notice-amended` row |

A quiet day costs you half a cent. A first baseline run over a broad NAICS prefix is the only run that can get large — keep `postedWithinDays` at 2–7 and use **Max rows per run** as a hard cap.

## Input example

```json
{
  "naicsCodes": ["5415"],
  "setAsideCodes": ["SBA", "SDVOSBC"],
  "states": ["VA", "MD", "DC"],
  "postedWithinDays": 2,
  "onlyNewAndChanged": true,
  "maxItems": 500
}
```

## Output example

```json
{
  "eventType": "notice-amended",
  "noticeId": "a1b2c3…",
  "title": "IT Support Services — Region 4",
  "solNumber": "36C24826Q0123",
  "agency": "VETERANS AFFAIRS, DEPARTMENT OF",
  "postedDate": "2026-12-15 09:12:44",
  "responseDeadline": "01/06/2027 04:30 PM EST",
  "noticeType": "Combined Synopsis/Solicitation",
  "setAsideCode": "SDVOSBC",
  "naicsCode": "541512",
  "pscCode": "D399",
  "popState": "VA",
  "link": "https://sam.gov/workspace/contract/opp/a1b2c3…/view",
  "changedFields": ["responseDeadline", "description"],
  "amendmentReason": "fields-changed"
}
```

## Good to know

- **Freshness:** the extract is a daily snapshot (regenerated ~04:30 UTC), so this is a daily-digest tool, not a real-time feed — the same freshness every tool in this category has, because everyone reads the same official file or the rate-limited API.
- **Response deadlines** are output exactly as SAM.gov publishes them; SAM.gov itself uses mixed formats there.
- **Descriptions** are included, truncated to 4,000 characters; follow the `link` for attachments (attachments are not in the public extract).
- **Contacts:** contracting-officer contact columns from the extract are intentionally **not** re-published in the output.

## License

MIT — see [LICENSE](LICENSE). Source: this repository. Not affiliated with SAM.gov or the U.S. General Services Administration.
