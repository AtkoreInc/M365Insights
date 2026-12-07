# M365 Insights Portal — Progress Log

Running record of work, decisions and builds. Newest entries first.

**Owner:** Tom Garner, Infrastructure Operations, Atkore International
**Repo:** github.com/AtkoreInc/M365Insights (`master` only). Short status: `STATUS.md`.
**Governed by:** ADR-0001 … ADR-0009 (`docs/adr/`)

---

## Current state

| | |
|---|---|
| **Latest build** | v29, on `master` as `d00965f` (2026-12-02). Not deployed. Work continues on `dev`; `master` only via a gated PR (see `HANDOFF.md`). |
| **Portal access** | Open access, no sign-in (ADR-0007) |
| **Role granted to visitors** | `ANALYST` |
| **Collection identity** | App-only, client secret (cert migration outstanding — ADR-0004) |
| **Graph permissions** | `Reports.Read.All`, `User.Read.All`, `Group.Read.All`, `Organization.Read.All`, `CallRecords.Read.All` (granted 2026-11-05) |
| **Copilot report shape** | v2, `D180` |
| **Modules** | Copilot Adoption, Leadership, Mailbox Health, Teams Voice |
| **Call queue export** | `scripts\export_call_queues.ps1`, run weekly by hand (interactive sign-in) |

### Where things live

| Purpose | Path |
|---|---|
| Dev / test copy | `C:\Cursor Projects\m365-insights-portal`. `C:\M365 Insights` is not on this machine. |
| Staging extract | `C:\temp-portal` |
| iVistaar source | `D:\Projects\CoPilotInsights` |
| Deployed app | iVistaar's own app folder, with its own venv |
| **Production database** | `D:\M365InsightsData\m365insights.db` (absolute `DATABASE_PATH`, outside iVistaar's folder) |
| Call queue export | `D:\M365InsightsData\call_queues.json` |
| Database backups | `D:\M365InsightsBackup` |
| Portal URL | `http://ushars19mog1:8080/apps/m365insights/` |

### Reports

| Module | Report | Minimum role |
|---|---|---|
| Copilot Adoption | Copilot Adoption Trend | Viewer |
| Copilot Adoption | Copilot Usage by Application | Viewer |
| Copilot Adoption | Copilot Chat Usage | Viewer |
| Copilot Adoption | Most Active Users | Analyst |
| Copilot Adoption | Copilot User Detail | Analyst |
| Leadership | Copilot Adoption by Executive Leader | Viewer |
| Leadership | Leadership Data Quality | Analyst |
| Leadership | Team Detail, Data Quality Detail | Viewer (drill-down, not listed) |
| Mailbox Health | Top Mailbox Utilisation | Analyst |
| Mailbox Health | Mailboxes At Risk | Analyst |
| Teams Voice | Call Queue Health | Viewer |
| Teams Voice | Call Queues | Viewer |
| Teams Voice | Call Queue Detail | Viewer (drill-down, not listed) |
| Teams Voice | PSTN Usage by Site | Viewer |
| Teams Voice | PSTN Usage by User | Analyst |
| Teams Voice | Unused Teams Phone Licences | Analyst |
| Teams Voice | Phone Numbers | Viewer |
| Teams Voice | Call Quality by Site / Network / Device | Viewer |
| Teams Voice | Poor Call Detail | Analyst (drill-down, not listed) |
| Teams Voice | Call Queue Volume | Viewer |
| Teams Voice | Call Queue Calls | Analyst (drill-down, not listed) |

---

## Open items

- [ ] **Deploy v29**, then run `scripts\backfill_teams_voice.py` once from the live app folder, and re-run `export_call_queues.ps1` so phone numbers are exported.
- [ ] **Check queue answered / not answered** against Teams admin center queue analytics for a few days of calls (ADR-0009 decision 7).
- [ ] **Review "(No office set)"** in the site reports - users missing Office location in Entra ID.
- [ ] **Migrate to certificate credentials** for the collection identity (ADR-0004).
- [ ] **Obtain an internal-CA certificate** and terminate TLS at the gateway. Then set `AUTH_MODE=entra`, register the HTTPS redirect URI, and set `SESSION_COOKIE_SECURE=true`.
- [ ] **Confirm leadership acceptance** of the open-access risk recorded in ADR-0007.
- [ ] **Confirm the Defender ASR exclusion** covers `D:\Projects\CoPilotInsights` if that is now a permanent location.
- [ ] **Delete the portal sign-in app registration** (`6a1ef2e4-…`) — unused under open access.
- [ ] **Verify mailbox collection** has run at least once and the utilisation report shows real data.
- [ ] Decide on the `executiveLeader` org-hierarchy rollup (see 2026-08-27 entry).
- [ ] **Schedule the call queue export** weekly in Task Scheduler (`pwsh -File D:\Projects\CoPilotInsights\scripts\export_call_queues.ps1 -Auth Secret`) and subscribe to Call Queue Health.
- [ ] **Decide on unattended call queue export**: assign Teams Administrator (or Teams Communications Administrator) to the collection service principal, install PowerShell 7 on the server, then schedule `-Auth Secret`.
- [ ] Consider updating `seed.py` to generate chat and prompt data for local testing.

### Parked

Nothing parked. Call queue reporting resumed in v26 (see 2026-11-04).

---

## Log

### 2026-11-05 — CallRecords.Read.All granted

`CallRecords.Read.All` (application) added to the collection app and
admin-consented. Next: deploy v29, run `scripts\backfill_teams_voice.py` once
from the live app folder, re-run the call queue export for phone numbers.
No code change; build remains v29.

### 2026-11-05 — Teams Voice: PSTN usage, licences, numbers, queue volume and call quality (build v29)

Added four report areas to the Teams Voice module, governed by new ADR-0009.

- **PSTN usage by site and user** - `getPstnCalls` and
  `getDirectRoutingCalls`, one UTC day per period, re-looked 3 days. Site is
  the Entra ID Office location. Minutes, international minutes, charges.
- **Unused Teams Phone licences** - Teams Phone / calling plan holders from
  `assignedPlans` (plan names from `subscribedSkus`) with no PSTN calls in 90
  days, plus disabled accounts still licensed. Teams-to-Teams call count from
  the Teams usage report. Flagged provisional until 90 days of history exist.
- **Phone numbers** - `export_call_queues.ps1` now also exports
  `Get-CsPhoneNumberAssignment` (schema 3). Report shows unassigned numbers,
  numbers held by leavers and numbers not used in 90 days.
- **Call queue volume** - call records matched to queues by resource account
  object id (new `cq_queue.resource_account_ids`). Answered = a person other
  than the caller connected with audio. Offered, answered, not answered,
  answer rate, average / longest wait, average talk.
- **Call quality by site, network and device** - per-person audio legs from
  call record sessions, poor by Call Quality Dashboard thresholds. Drill to the
  poor calls.

Platform change: collector fetchers that declare a second parameter now
receive the period being collected. Existing fetchers unaffected.

New: migration `0010_teams_voice_usage_quality.sql` (5 tables + 1 column,
additive), `calls.py`, `directory.py`, `voice_reports.py`,
`scripts/backfill_teams_voice.py`, `tests/test_teams_voice_calls.py` (13
tests), ADR-0009, `.env.example` VOICE_* settings, DEPLOYMENT.md section.

**Permissions decision:** only `CallRecords.Read.All` is new. The app's Teams
Administrator directory role does not cover Graph call records - that role
authorises Teams PowerShell (the export), not Graph application APIs.
`Reports.Read.All` was already held.

Retention: PSTN and queue calls 400 days, quality legs 180 days, pruned daily.

### 2026-11-04 — Production deploy of v28; database moved out of iVistaar's folder

**Incident.** After deploying v28, the dashboards showed no history. The
database lived at `D:\iVistaar\apps\m365insights\data\m365insights.db`
(relative `DATABASE_PATH`), inside iVistaar's app folder. The likely cause is
iVistaar rebuilding that folder on deploy, after which the app started on a
new, empty database. The deploy script itself does not write to the database.
Moving the database out had been recommended earlier, then deferred - the
wrong call.

**Recovery.** Restored from the backup the deploy script took
(`D:\M365InsightsBackup`, 43.7 MB) to `D:\M365InsightsData\m365insights.db`,
and set `DATABASE_PATH=D:\M365InsightsData\m365insights.db` in both
`D:\Projects\CoPilotInsights\.env` and the live app's `.env`. History
confirmed restored. No iVistaar deploy can now remove the database.

**Call queues.** Export run unattended as the collection app
(`pwsh -File scripts\export_call_queues.ps1 -Auth Secret`) after granting the
app its Teams directory role; collected with
`.\venv\Scripts\python.exe scripts\collect_now.py teams_voice` from the live
app folder. Teams Voice now shows data.

**Rule from here:** before any deploy, confirm `DATABASE_PATH` is absolute and
outside every folder iVistaar manages.

### 2026-11-04 — Safe production deploy script; package no longer carries .env (build v28)

Production database located at `D:\iVistaar\apps\m365insights\data\m365insights.db`
(43.7 MB). `DATABASE_PATH` in `D:\Projects\CoPilotInsights\.env` is the
relative `data/m365insights.db`, which resolves inside iVistaar's app folder,
not the source folder. Moving it out (absolute path under `D:\M365InsightsData`)
deferred - history has survived every iVistaar deploy since August.

- Packages no longer include `.env`. Extracting a zip straight over a live
  folder can no longer replace production settings. `.env.example` remains.
- New `scripts/deploy_production.ps1`: backs up the live database and checks
  the size matches (stops without deploying if not), copies code with
  `robocopy /E` excluding data, databases and `.env`, then appends any missing
  call queue settings to the `.env` files after backing them up. Never writes
  to the database.
- No code change to the portal itself since v27.

### 2026-11-04 — Call queue export returned names only; fixed (build v27)

First real run of the v26 export: 107 queues collected, 0 agents. Cause: the
export called `Get-CsCallQueue -ExcludeContent`, which Microsoft documents as
returning only each queue's name and id - no agents, users, groups or resource
accounts. It was added to keep paging light; it stripped everything the report
needs.

- Export: `-ExcludeContent` removed (paging and `-Sort Name` kept). New guard:
  if every queue comes back with no agents and no resource account, the script
  stops without writing, leaving the previous export in place.
- Portal: if the latest export has no agents or resource accounts for any
  queue, Call Queue Health and Call Queues say the export is incomplete
  instead of reporting every queue as empty.
- Test added for the names-only case (9 Teams Voice tests).
- Re-running the export and collection the same day replaces the bad
  2026-11-04 period; no clean-up needed.

### 2026-11-04 — Teams Voice: Call Queue Health (build v26)

**Why:** users leave and stay assigned to call queues. Nothing removes them,
so several queues have ended up empty or full of terminated users.

**Re-checked:** call queues are still not in Microsoft Graph. `Get-CsCallQueue`
remains the only source. Recorded in ADR-0008 (new).

**Approach - manual first.** The September attempt (v9-v12) failed on
unattended PowerShell sign-in. This time the export defaults to interactive
sign-in, run weekly by hand; the portal does the rest.

- `scripts/export_call_queues.ps1` - rewritten. Pages past the 100-queue
  default (the v12 script did not), `-Auth Interactive | Secret | Certificate`,
  records how each agent is assigned (Direct / Group / Channel) and opt-in,
  writes atomically to `CALL_QUEUE_EXPORT_PATH`. Works in 5.1 and 7 for
  interactive; app sign-in needs 7.
- New module `teams_voice`: two collectors read the export; every member is
  checked against Entra ID **daily** (Active / Disabled / Deleted / Unknown),
  so a leaver shows the day after their account is disabled even if the
  export is a week old. A failed lookup is Unknown, never "departed".
- Reports: **Call Queue Health** (issues: no agents, everyone left or opted
  out, group with no members, departed users assigned, single working agent,
  no resource account, unchecked agents, stale export), **Call Queues** (every
  queue with health, routing, counts, resource account, number, overflow,
  timeout), hidden **Call Queue Detail** drill-down.
- "Departed" = disabled or deleted account. Departed people assigned via a
  group are flagged "remove from the assigned group".
- Migration 0009: new tables `cq_queue`, `cq_agent` (IF NOT EXISTS). Old v12
  `call_queue` tables, if present, are untouched.
- Missing export = skip, not failure, in both the daily job and
  `collect_now.py` (new generic `skip_reason()` hook).
- Settings: `CALL_QUEUE_EXPORT_PATH`, `CALL_QUEUE_MAX_AGE_HOURS` (192).
- Tests: `tests/test_teams_voice.py` (8).
- Also corrected "Latest build" in Current state, which had been left at v24.

### 2026-09-18 — Dev copy moved to `C:\M365 Insights`

The working copy now lives at `C:\M365 Insights`, not
`C:\m365-insights-portal\m365-insights-portal`. Deploy commands updated
throughout.

Two consequences to check at the new location:

- **The Defender ASR exclusion** was pinned to the old exact path. Confirm it
  covers `C:\M365 Insights`, or the app is running outside it.
- **The folder name contains a space.** Quote the path in any scheduled task,
  shortcut or script that references it, or the argument is split.

A virtual environment is per-folder and is not copied by the deploy (`/XD
.venv`), so the new location needs its own:

```
cd "C:\M365 Insights"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
```

### 2026-09-18 — Period badge shows the window, not the date (build v24)

The badge read "Period: 2026-09-18", which is when the data was gathered - and
that was already on the "Collected" badge beside it. It now states the window
the numbers actually cover:

| Module | Badge |
|---|---|
| Copilot Adoption | Period: 180 days |
| Mailbox Health | Period: 7 days |
| Leadership | Period: Current |

The window is read from the **collector registry** at render time rather than
stored, so changing `COPILOT_REPORT_PERIOD` updates the badge on the next
restart and the two can never disagree. "Current" is used for a point-in-time
snapshot such as the directory, since that is not a window at all. A module with
several collectors lists each.

The exact reporting date is kept as a tooltip on the badge, so nothing is lost.

### 2026-09-08 — Leader lookup by any name part; attribute validation (build v23)

**Two leaders still showed "no account matched".** The v22 lookup searched Graph
on the *longest* name part, which is only sometimes the surname:

    David Dulfer  -> "Dulfer" -> finds "Dulfer, David"   works by luck
    Angel Lowe    -> "Angel"  -> misses "Lowe, Angel"
    Steven Reid   -> "Steven" -> misses "Reid, Steven"

Now tries every name part until one matches, with the same strict comparison
confirming it. The `First Last` / `Last, First` difference is handled regardless
of which word is longer.

**Data quality returned to reporting Active Directory records.** Tom's point:
small teams and people in several groups are both expected at Atkore, and
listing them buried the records that actually need fixing. Removed both.

The `executiveLeader` attribute is collected again — **for validation only**,
never to build the hierarchy, which still comes entirely from group membership
(migration 0008, one nullable column). That restores the two findings that
matter:

- a value naming somebody with no account, grouped by the offending value, so
  one departed leader shows as one row affecting N people (the `Paree, Lee`
  case)
- accounts with no value at all

Both drill into the individual records, showing the attribute value alongside
the group leader so the correction is obvious.

### 2026-09-08 — Leader lookup, actionable data quality, vendor auto-fetch (build v22)

**Leader titles were blank and names came from the group.** One root cause for
both: leaders are not members of their own group, so their account could only be
found if they happened to appear in *another* leader's group. Kline did — which
is why he alone showed a title and the "Kline, Matthew" form — and the other
twelve did not.

Leaders are now looked up directly in the directory by surname, confirmed with
the same strict name comparison. Every row shows the account's real display name
and title. This also cleared the Data Quality page, which had been reporting all
thirteen leaders as "no account found" for exactly the same reason.

**Data quality rewritten to report issues, not inventory.** The v20 version
listed every group and its size, which is not actionable. It now reports only:

- a group whose named leader has no directory account
- a team below the suppression threshold, with the reason its figures are blank
- **people in more than one leadership group** — they are counted under each, so
  cross-leader totals exceed real headcount
- **licensed people with no activity** — unused licences, the clearest adoption
  opportunity

Each row carries a "What To Do" column and drills into the affected people, and
the page says "No issues found" plainly when there is nothing to fix.

**Vendor assets fetch themselves on startup.** The front-end libraries cannot be
committed, so every redeploy wiped them and the "Chart unavailable" banner
returned. The app now downloads them in a background thread when they are
missing. It never blocks or fails startup — an air-gapped host still runs, and
the Health page warning still covers the case. `VENDOR_AUTO_FETCH=false`
disables it.

### 2026-09-08 — Leadership collection was silently skipped (build v21)

v20 collected nothing for Leadership. `scripts/collect_now.py` discovered
collectors by importing a submodule literally named `collector` — but the
leadership module declares its collector in `groups.py`, since `collector.py`
was deleted in v18 when the attribute source was removed. The
`ModuleNotFoundError` was caught and the module skipped without a word.

- Discovery now scans **every** submodule of each module package, so a
  collector can be declared anywhere.
- `collect_now.py` warns when a module package yields no importable collector,
  because that is nearly always a bug rather than a choice.
- The collector's `dataset` label was still `org_user`; corrected to
  `org_group_member` so the run history is accurate.

The v20 report and schema work was correct — nothing had been written for it to
read.

### 2026-09-08 — Rollup reworked to direct reports; favicon (build v20)

**The bug the screenshot exposed.** "Direct" was computed as the people whose
*smallest containing team* was that leader's, so a leader with no sub-leader in
the dataset showed their entire org as direct (Jones, Reid, Teerlinck and Dulfer
all had Direct == Total Org), while Waltz showed 7 direct against 2,048 total.
It never meant "immediate reports".

**Root cause, and Tom's answer:** the groups are already maintained upstream so
that each contains exactly the people to count under that leader. The portal
should read membership and do no recursion at all. That is now the model.

- New table `org_group_member`, one row per person per group (migration 0007,
  additive). Replaces the one-row-per-person `org_user`, which is left in place
  but no longer written.
- No tree, no set containment, no descendants walk. All removed.
- Columns are now **Direct Reports, Direct Reports Licensed, Direct Reports
  Active, Adoption Rate**. Total Org columns gone.
- **Adoption rate is active over HEADCOUNT, not over licences.** Against
  licences a team with two licences both active reads 100% while the other
  forty people have no access; against headcount it answers what leadership
  actually asks. This changed every figure on the panel and is the most
  important line in this entry.
- Bill Waltz excluded — the `ORG_EXCLUDE_PEOPLE` value had not taken effect in
  the deployed `.env`, so it ships set in the packaged copy.

**Also fixed: leaders are not members of their own groups.** Confirmed by Tom.
The previous code required that to identify a leader, which would have made a
leader unresolvable and hidden their team. Leader accounts are now matched
across the whole collected population instead, and a leader who does appear in
their own group is excluded from their own direct-report count.

Data Quality now lists each leadership group and its size, drilling into the
members, and flags any group whose leader has no matching account.

**Favicon** built from the supplied logo: white surround trimmed, squared, and
shipped as both `.ico` (16/32/48/64) and a 256px `.png`.

### 2026-09-04 — Panel visibility, exclusions, quality drill-down (build v19)

Five changes in one pass.

1. **Team Detail is no longer a listed panel.** `ReportDefinition` gained a
   `hidden` flag and the registry filters on it. Drill-down targets are empty
   until something is selected, which reads as a broken report. Still fully
   reachable by link.

2. **Bill Waltz excluded.** New `ORG_EXCLUDE_PEOPLE`, set to `Bill Waltz`.
   Removes the person, their group and their team row. Matches a name written
   either way round, so the configured `Bill Waltz` finds `Waltz, Bill`.

3. **Group discovery matches on CONTAINING the marker phrase**, not ending with
   it, and the leader is parsed from immediately before that phrase. A group
   renamed with a prefix — `EMEA - Bob Smith - Full Team Employees Only` — still
   yields `Bob Smith`. Groups added, removed or renamed are picked up on the
   next collection with no code change, which was the explicit requirement.

4. **Kline resolved.** Tom renamed the group to `Matthew Kline`, which now
   matches `Kline, Matthew` exactly. The prefix rule from v18 would have caught
   `Matt` as well, so both paths work.

5. **Data Quality drills down.** Selecting a state lists the individual people
   behind it, with the leader their group names, so records can be corrected at
   source. Each state carries a plain-language explanation — "top of the
   organisation" is labelled as expected, not a fault.

Verified end to end against all 13 real group names: 61 people, 10 leaders,
Waltz absent from every surface, 100% hierarchy coverage, and the quality
drill-down correctly identifying the one person at the top of the chain.

### 2026-09-04 — Drill-down, name matching, attribute source removed (build v18)

Three changes, all driven by what the live data showed.

**1. Leader name matching rewritten.** The Data Quality report exposed real
problems: "Kline, Matt" unresolved for 32 people, "Paree, Lee" for 8, a literal
"Null" for 2. Tom identified the cause — the group is named
`Matt Kline - Full Team Employees Only` but the account is `Kline, Matthew`.
The same flaw was in the group code, which matched the parsed group name against
`displayName` exactly.

Now compares name *parts* with a prefix rule, so `Matt Kline` matches
`Kline, Matthew` regardless of ordering or the shortened first name. A surname
must still match exactly, so `Matt Kline` cannot match `Klinesmith, Matthew`.
For names no rule can bridge (Bill/William, Bob/Robert) there is an explicit
`ORG_LEADER_ALIASES` override rather than a guessed nickname table — a wrong
match would attribute an entire organisation to the wrong person.

**2. Attribute source deleted.** Tom confirmed the fallback was not wanted.
`collector.py` and its tests are gone; the groups are the single source. This
removes a code path that produced confusing output — the "unresolved value"
rows above were all from it.

**3. Drill-down added.** Selecting a leader on the rollup opens **Team Detail**:
their people, direct and indirect, with Copilot licence and activity status.

Also removed the **Unassigned** row from the rollup. Under the group source it
is only ever the top of the chain, who already appears as a leader in their own
right — listing them again read as a data gap. Genuine failures stay in the
Data Quality report, which is where a data problem belongs. That report now
labels "no leader above them" as expected rather than a fault, and marks only
real mismatches as PROBLEM.

**Access decision.** Team Detail was built Analyst-gated. Tom's call: the portal
link is shared with a specific audience and org structure is public internally,
and under open access every visitor is granted ANALYST anyway, so the gate had
no practical effect. Set to Viewer.

The boundary that makes that defensible is in the report's *shape*, not its role
gate: it shows licence and activity **state** only — no prompt volumes, no
ranking, no ordering by usage. A test asserts those columns are absent. It
answers "who could we help adopt Copilot", not "who is working hardest".

### 2026-09-04 — Graph advanced-query header (build v17)

Group discovery failed with:

    Request_UnsupportedQuery: Operator 'endsWith' is not supported because the
    'ConsistencyLevel:eventual' header is missing

Not a permission problem — `Group.Read.All` was correctly granted. `endsWith` is
a Graph *advanced query* and is served only with `ConsistencyLevel: eventual`
alongside `$count=true`.

- `GraphClient.get_paged` and `get_json` gained an `advanced=` flag that adds
  the header. Off by default, so every existing collector is unchanged.
- Group discovery now also **falls back** to listing groups and filtering
  locally if the advanced query is rejected for any other reason. A few more
  requests, but it cannot be blocked by a query-shape restriction.
- The discovery script no longer blames permissions for every failure; it
  distinguishes a rejected query from a rejected credential.

### 2026-09-04 — Hierarchy now read from leadership groups (build v16)

Tom has a dynamic Entra group per executive leader, named
`<Leader Name> - Full Team Employees Only`, with accurate membership, and
granted `Group.Read.All`. This is a strictly better source than the directory
attribute and is now the default.

**The hierarchy is derived from set containment, not from any leader field.**
Each group holds a leader's *entire* downstream org, so if Dulfer's team is a
strict subset of Stampfel's, Stampfel sits above Dulfer. A person's immediate
leader is the leader of the smallest team containing them; a leader's own leader
is the one above, since they are a member of their own team. This is
self-correcting — it cannot disagree with the membership it is derived from.

Three problems disappear outright:

- **Display-name ambiguity.** Membership is object ids. "Dulfer, David" versus
  "Dulfer, Dave" stops mattering.
- **Service accounts, rooms, phones.** Not members, so the elaborate
  person-detection rule from v15 is unnecessary on this path.
- **Stale values.** Dynamic rules mean joiners, leavers and moves flow through
  without anything else being maintained.

Kept the attribute collector as `ORG_HIERARCHY_SOURCE=attribute`, so the v14/v15
work is a fallback rather than wasted.

Added `scripts/discover_leader_groups.py` to confirm the naming convention
matches and the app can read the groups before the first collection — it lists
each group, its member count, whether it is dynamic, and the parsed leader name.

Verified on a four-level nested org: 17 people, every immediate leader correct,
the chain Dulfer → Stampfel → Pregenzer → Waltz derived purely from membership,
94.1% coverage with the only unassigned person being the CEO, which is correct.

**Not verified against the live tenant.** My delegated session cannot list
groups (no `Group.Read.All`), so the group names and shapes are modelled from
Tom's description. The discovery script is the check.

### 2026-09-04 — Person detection rewritten (build v15)

Tom flagged that the "No leader recorded" count looked inflated by non-people,
and supplied the decisive fact: the attribute is written by a PowerShell job
that walks the AD `manager` chain **for real people only**, so service accounts
and shared mailboxes never carry it — though they do have the (null) attribute.

Checked the live directory: 1,931 accounts have an `employeeId`, 3,734 enabled
accounts do not. The second group is mostly guests, rooms, phones and service
accounts — **but also real contractors** such as Palmisano (Grant Thornton) and
Moraes (CI&T), who have a leader and no employee number. Tom then clarified that
contractors with an E5 mailbox carry the attribute because they are subject to
cyber training. So `employeeId` is not an employee/contractor distinction at
all, just a "has this been populated" signal.

Replaced the keyword heuristics with a three-signal rule. An account is a person
when **any** hold:

1. `executiveLeader` is populated (employees and contractors)
2. It is named as someone else's leader (keeps the top of the chain)
3. `employeeId` is populated (employee awaiting the attribute — a real gap)

No signal works alone: employeeId alone drops contractors, the leader attribute
alone drops the CEO. Signal 2 requires the whole population, so selection is a
collection-wide pass rather than per record.

Additionally: room and equipment mailboxes are excluded by their own department,
because a few carry a stale leader value from before the population script was
corrected.

Verified against directory shapes taken from the live tenant: 25 accounts → 19
people. `SAPServiceES1`, `kioskuser`, `Incident Management`, conference rooms,
reception phones and guests all dropped; all three contractors kept; the CEO
kept. The remaining "No leader recorded" figure is now genuine — real people
awaiting the attribute — which is exactly the reporting signal Tom wanted.

### 2026-09-04 — Leadership module: adoption by executive leader (build v14)

**The attribute was there all along.** `getAvailableExtensionProperties`
returns an empty list in this tenant even though the property exists and is
readable — a discovery API limitation, not a sync failure. Reading it directly
by name works:

    extension_0d1a6d3b017f4e9e9a58fb6d758cd431_executiveLeader

Found by listing the **Tenant Schema Extension App** and building the property
name from its AppId. Confirmed a genuine multi-level chain:
Garner, Tom → Dulfer, David (VP IT) → Stampfel, John (President - BU) →
Pregenzer, John (COO) → Waltz, Bill.

New `leadership` module: collector, two reports, daily job. Migration
`0006_org_hierarchy.sql`, additive only. Restored the optional `fetcher` hook on
`CollectorDefinition` — here it is a *Graph* read in a different shape (paged
directory JSON rather than a CSV report), so it does not touch Graph First.

**Reports**
- **Copilot Adoption by Executive Leader** (Viewer) — licensed and active counts
  per leader, both direct reports and full downstream org, with adoption rate.
- **Leadership Data Quality** (Analyst) — coverage percentage and the exact
  attribute values that fail to resolve, for correction in AD.

**Governance — the load-bearing design decision.** These reports are aggregate
only: how many people under a leader are licensed and active, never who. A
per-leader list of named individuals' activity is a management surveillance
tool, not an adoption metric, and ADR-0004 already restricts per-user detail on
that basis. A test asserts the rollup's column set contains no individual
identifier, so this cannot be loosened by accident.

- Groups below `ORG_MIN_GROUP_SIZE` (default 5) are suppressed — a leader with
  two reports would otherwise disclose individual behaviour by arithmetic.
- People with no resolvable leader get an explicit **Unassigned** row rather
  than being dropped, so totals reconcile against the main adoption report.

**Source data problems handled, not papered over**
- The attribute is a **display name**, not a UPN. Resolved to a UPN at
  collection time; failures recorded as `not_found` or `ambiguous` and reported,
  never guessed. The tenant really does contain both "Dulfer, David" and
  "Dulfer, Dave", so this is not theoretical.
- Disabled duplicates are excluded from candidacy, so a stale account does not
  make every reference to that name ambiguous.
- Two-pass resolution, so it does not depend on the order Graph returns users.
- **Room and equipment accounts carry the attribute** and are excluded, or they
  would inflate every leader's headcount.
- Directory **cycles** (A leads B, B leads A) are walked iteratively with a
  visited set. Verified not to hang.
- Self-references are treated as no leader.

**Data safety verified.** Built a database at the pre-0006 schema with three
periods of trend history and a subscription, then upgraded: only `0006` applied,
and the trend rows and subscription came back identical.

### 2026-09-04 — executiveLeader attribute not yet visible in Graph

Tom synced an `executiveLeader` attribute from Active Directory to Entra ID.
Checked whether Graph can read it. It cannot, yet:

- `POST /directoryObjects/getAvailableExtensionProperties` returns an **empty
  list**, both filtered to `isSyncedFromOnPremises: true` and unfiltered. No
  directory extension properties are registered in the tenant at all.
- `onPremisesExtensionAttributes` 1-15 are unchanged (only `extensionAttribute1`
  is populated).
- `employeeOrgData`, `employeeType`, `division`, `costCenter` are all null.
- No matching schema extension.

The user object *is* syncing: `onPremisesSyncEnabled` is true and
`onPremisesLastSyncDateTime` was 2026-09-03T16:56Z.

Most likely cause: syncing an attribute within AD is not the same as enabling it
as a **directory extension** in Entra Connect. That is a separate opt-in step
(Optional features, then "Directory extension attribute sync"), which registers
the attribute on the tenant schema extension app and makes it visible as
`extension_{appId}_executiveLeader`. Until that runs, Graph has nothing to read.

**Follow-up the same day:** Tom added `executiveLeader (user) [string]` in the
Entra Connect wizard, completed it, and ran a full sync. Re-checked: still no
extension properties registered, and — the key signal —
`onPremisesLastSyncDateTime` is **still 2026-09-03T16:56:43Z**, unmoved across
two sync attempts. An export that touched the object would have advanced it.

That points upstream of Graph, at the export stage rather than the
configuration. Leading candidates: Entra Connect in **staging mode** (syncs but
never exports), the initial cycle still running, or export errors. Confirmed my
own delegated access can read `/users`, so the empty extension list is unlikely
to be a permissions artifact, though Tom should confirm with admin credentials.

Design intent when the attribute becomes available is unchanged from the
2026-08-27 entry: aggregate first, suppress small groups, do not surface named
individuals under their leader.

### 2026-09-02 — Call queue work shelved; v13 is the baseline (build v13)

Teams call queue reporting is **parked**, not abandoned. The blocker is
environmental rather than a defect in the portal: `Connect-MicrosoftTeams` fails
with

    Could not load file or assembly 'Microsoft.IdentityModel.JsonWebTokens,
    Version=8.3.0.0'

on both the test machine (module 7.6.x) and the deployment server (7.9.0), under
Windows PowerShell 5.1. Interactive `Get-CsCallQueue` works; only *application*
authentication fails, because it takes a different code path. The assembly ships
for .NET while 5.1 runs on .NET Framework. Known issue: MicrosoftTeams 7.6.0 is
publicly reported broken with this exact error, and the Graph and Teams modules
are documented as using incompatible copies of that DLL.

Untried when work stopped: running the export under PowerShell 7 (`pwsh`), where
assembly loading is isolated. The Entra **directory role** for the service
principal was also never confirmed assigned — Teams PowerShell derives its RBAC
from the directory role in the token, not from API permissions, so that remains
a second unverified gate.

**v13 = v8 with the call queue work removed**, plus one fix worth keeping:

- Removed: the `teams_voice` module, migration `0006_call_queues.sql`,
  `export_call_queues.ps1`, `diagnose_call_queues.py`, ADR-0008, and the
  `fetcher` hook on `CollectorDefinition`. No call queue code remains.
- Kept from v10: `scripts/collect_now.py` now discovers collectors from the
  module packages instead of hard-coding Copilot. Without this, Mailbox Health
  (shipped in v7) cannot be triggered by hand at all — a real gap unrelated to
  call queues.

Nothing about this affects collected data. The call queue tables were additive
and never populated; a database that ran v9-v12 keeps `call_queue` and
`call_queue_agent` as empty unused tables, which is harmless. Copilot trend
history, mailbox snapshots and report subscriptions are untouched either way.

The v9-v12 packages remain available if the PowerShell environment is ever
sorted out.

### 2026-09-01 — Progress log added (build v8)

Created this file at the repo root. It is updated as part of any change from
here on, not as a separate request: a dated entry plus refreshed current-state
sections, included in the delivered zip.

Also confirmed with Tom that the deployment and dev machines are private and the
credentials in `.env` are not considered exposed. Secret rotation removed from
the open items list; certificate migration remains as an ADR-0004 item.

v8 is v7 plus this log — no code changes.

### 2026-09-01 — Mailbox Health module (build v7)

Added a second module reporting Exchange Online mailbox utilisation. Confirmed
before building that `reports/getMailboxUsageDetail` is covered by the
`Reports.Read.All` the collection identity already holds — **no new admin
consent required.**

- New module `mailbox_health`: collector, two reports, daily scheduled job.
- **Top Mailbox Utilisation** — 10 fullest mailboxes; columns DisplayName,
  UserPrincipalName, UsedGB, QuotaGB, PercentUsed. KPI tiles for at-risk (90%+),
  approaching (75%+), and measured count.
- **Mailboxes At Risk** — every mailbox at or above 90%, the full worklist
  rather than a top-ten dashboard view.
- Migration `0005_mailbox_usage.sql`.
- Sizes stored as bytes exactly as Graph reports them; GB and percentages
  derived at read time so the storage convention is never baked into
  collected data.

Decisions:
- **Ranked by percentage, not absolute size** — a 45/50 GB mailbox (90%)
  outranks a 78/100 GB one (78%), because it is closer to failing.
- **Capacity = Prohibit Send/Receive**, falling back to Prohibit Send then
  Issue Warning when a tenant leaves the higher values unset.
- **A mailbox with no readable quota shows blank, not 0% or 100%**, and sorts
  last. Either number would be a claim the data does not support.
- Both reports are Analyst+ — per-user detail, consistent with ADR-0004.

Known gap: `collect_now.py` only runs the Copilot collector. The mailbox job
runs on the scheduler, so it needs a cycle or an app restart to first populate.

### 2026-08-27 — Org-hierarchy rollup investigated, not built

Asked whether usage could be broken down recursively by an `executiveLeader`
attribute. Findings:

- **No standard `executiveLeader` property exists** on the Graph user object.
  A control test showed Graph silently drops unknown `$select` properties, so
  its absence could not be proven either way from here. Likely a custom
  directory extension, a Viva Insights concept, or a synced HR attribute.
- **The `manager` relationship works today** and is walkable without any custom
  attribute. SQLite recursive CTEs make the rollup straightforward.
- **Would need `User.Read.All`** as a new application permission with admin
  consent — a documented ADR-0004 addition, not a quiet one.

Recommendation recorded: build aggregate-first (counts and rates per leader),
suppress groups below ~5 people so individuals cannot be identified by
subtraction, and do not surface named individuals under their manager. A
recursive per-leader view of individual usage is functionally a management
surveillance tool and needs sign-off before it is built.

### 2026-08-27 — Most Active Users, chart diagnostics (build v6)

- New **Most Active Users** report: top 50 active licensed users, ranked by
  prompts submitted, then breadth of Copilot surfaces used, then active days.
  Analyst+. Falls back to breadth when prompt counts are null under report v1.
- Every report page now shows buttons linking to sibling reports in the same
  module, so navigation no longer requires a trip back to the module page.
- **Chart failure is now self-diagnosing.** A missing Chart.js previously left a
  silently blank space; the page now shows "Chart unavailable" naming the exact
  fix. This immediately identified the real cause of the missing trend graph.

### 2026-08-27 — Navbar module link removed (build v5)

Removed the module link loop from the navbar at Tom's request. Everything else
left as-is; the brand link and home-page cards still cover that navigation.

### 2026-08-27 — Bundled stylesheet, `.env` in the package (build v4)

Two recurring deployment failures fixed at the root:

- **`portal-base.css`** — implements the Bootstrap subset the templates use
  (verified against all 117 classes across 9 templates) and ships with the app.
  A fresh extract is now styled before `fetch_vendor.py` has ever run. It loads
  *before* `vendor/bootstrap.min.css`, so real Bootstrap still takes precedence.
  This ended the "page renders as jumbled HTML" failure for good.
- **`.env` included in the delivered zip** with credentials populated, so a new
  deployment folder is not missing its configuration.

Still cannot ship: `chart.umd.min.js`. There is no CSS substitute for Chart.js,
so `python scripts/fetch_vendor.py` remains a one-time step per environment.

### 2026-08-27 — Back button and stuck subscription (build v3)

Two bugs reported, both real:

- **Back button did nothing from a report.** Root cause was not the template:
  the module home route *redirected to its first report*, so "Back to Copilot
  Adoption" bounced straight back to the page being left. Fixed by giving each
  module a real landing page (`render_module_home()` in the platform, so future
  modules inherit it).
- **Subscription left over from DEMO_MODE could not be deleted.** It was owned
  by `demo@localhost`, an identity nobody can present once sign-in is gone —
  permanently unreachable. Under open access every visitor is the same
  principal, so owner comparison can only strand records; subscriptions are now
  shared and any Analyst may manage them. **The owner rule is unchanged when
  `AUTH_MODE=entra`**, with a test pinning that.
- Added `scripts/manage_subscriptions.py` (`list`, `delete <id>`,
  `delete-orphans`) for cases the UI cannot reach.

### 2026-08-26 — Atkore branding, Copilot Chat, v2/D180 (build "branded")

Six requested changes, all delivered:

1. **Atkore colours** — palette built on `#47AA42`, defined once as CSS custom
   properties. A green header would have made the single-colour logo invisible,
   so the header is white with a green rule and green carries emphasis instead.
2. **Atkore logo** — navbar, footer, favicon, landing page.
3. **Navbar alignment fixed** — the name and role badge were inline with the nav
   links and drifting; now a vertically-centred block with a divider rule.
4. **Breadcrumbs on every page** — `Portal Home › Module › Report`, with a
   "← Back to [parent]" button that walks the hierarchy rather than browser
   history (users arrive directly from links in scheduled report emails).
5. **Copilot Chat Usage report** — full parity: chart, exports, email,
   scheduling. Chat also added to the app breakdown and user detail. Migration
   `0004_copilot_chat.sql`.
6. **Collection switched to v2 / D180.**

Two decisions worth remembering:
- **Chat activity counts from any of three dates** Microsoft reports (v1 supplies
  one; v2 splits work and web), so counts stay correct under either version.
- **Uncollected prompts display "Not collected", never zero.** A zero would
  falsely claim nobody submitted prompts.

Caught during this work: **v2 does not accept `D30`** (it uses `D28`), and the
deployed `.env` said `D30`. That combination would have failed every collection
run with an opaque Graph error. Added a startup guard that corrects mismatched
version/period pairs with a logged warning instead of failing.

### 2026-08-26 — Open access, ADR-0007 (build "openaccess")

**The blocker:** Entra ID rejects non-HTTPS redirect URIs for anything other
than `localhost`. The portal is published at `http://ushars19mog1:8080/...`
with no TLS at the gateway, so the authorization code flow could never complete.
The deployed `.env` also still had `REDIRECT_URI` pointing at
`http://127.0.0.1:18105/auth/callback` — a loopback address resolving to the
visitor's own workstation, which is why sign-in hung with no error.

`docs/DEPLOYMENT.md` had flagged this exact prerequisite before the first deploy.

**The decision (ADR-0007):** access is granted by network reachability. Added
`AUTH_MODE`:

| Mode | Behaviour |
|---|---|
| `open` (default) | No sign-in; every visitor granted `OPEN_ACCESS_ROLE` |
| `entra` | The original ADR-0004 delegated sign-in, unchanged |

Implemented as a mode rather than a rewrite, so the Entra path is preserved and
re-enabling it is a config change once TLS exists.

- Identity 2 (collection) untouched — still app-only against Entra ID.
- Every `requires_role` decorator retained: open access grants *one* role, it
  does not disable authorization. Health remains Administrator-only.
- No new dependency added. LDAP/Windows Integrated Auth was considered and
  rejected for now — it preserves identity and needs no TLS, but requires a
  directory-query library the offline server does not have. Recorded in ADR-0007
  as the preferred fallback if TLS stays blocked.

**Accepted trade-off, recorded rather than left undocumented:** there is no user
identity, so nothing logs who viewed per-user Copilot data, and all
subscriptions share one principal. `ALLOW_DETAIL_EMAIL=false` and the
`atkore.com` domain restriction still hold the line on data leaving the org.

### 2026-08-26 — Deployment troubleshooting

Worked through the initial iVistaar deployment. Startup log was clean; the
`RequestsDependencyWarning` is cosmetic and the ADR-0004 client-secret warning
is the app's own guardrail firing as designed.

Recurring environment issues encountered and resolved:
- **Half-copied folder** caused an iVistaar deploy failure; a fresh copy worked.
- **Stale venv activation** repeatedly showed `(.venv)` in the prompt while
  `python` resolved to the global install. Recreating the venv fixes it. Note
  iVistaar builds its own environment from `requirements.txt`, so a broken local
  venv never affects the deployed app.
- **`.env` and `static/vendor` do not travel in the zip** (gitignored /
  not committable). Every new deployment folder needs both.

---

## Conventions

**Deploy sequence** — extract to `C:\temp-portal`, copy into the app folder,
never move or rename it (Defender ASR exclusion is pinned to the exact path):

```powershell
robocopy "C:\temp-portal\m365-insights-portal" "C:\M365 Insights" `
  /E /XD .venv venv data .git __pycache__ .pytest_cache /XF .env
```

`/XF .env` protects existing configuration. Omit it only when seeding a brand
new location. Robocopy exit codes 0–7 are success.

**Per-environment one-time steps:** place `.env`, run
`python scripts/fetch_vendor.py`, create the venv.

**Never commit** `.env` — it holds both client secrets (ADR-0004). Verify with
`git check-ignore -v .env` before any commit.
