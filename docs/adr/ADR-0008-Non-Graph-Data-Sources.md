# ADR-0008: Non-Graph Data Sources (Teams Call Queues)

**Status:** Accepted
**Date:** November 2026
**Owner:** Infrastructure Operations
**Contributors:** Tom Garner, Vikash Pandey
**Related:** ADR-0001 Platform Strategy; ADR-0003 Graph Data Collection (qualified); ADR-0004 Authentication Strategy

---

## Context

Users are assigned to Teams call queues directly or through groups. When they
leave, nothing removes them. Several queues have ended up empty or staffed only
by terminated users, and there is no report that shows it.

Call queue configuration is **not in Microsoft Graph** (re-checked November
2026). It is available only through Teams PowerShell `Get-CsCallQueue` and
`Get-CsOnlineApplicationInstance`. Agent *status*, however, is ordinary
directory data that Graph serves.

An earlier attempt (builds v9-v12, September 2026) ran the export unattended
as the collection app and was parked: Windows PowerShell 5.1 failed app
sign-in with an assembly conflict, and Teams PowerShell app sign-in also needs
a directory role on the service principal.

## Decision

1. **Graph remains the rule; a non-Graph source is a documented exception.**
   The exception is confined to one script that writes one file. The portal
   never runs PowerShell and modules still never construct Graph access.
2. **The export is a file contract.** `scripts/export_call_queues.ps1` writes
   JSON (`schemaVersion` 2) to `CALL_QUEUE_EXPORT_PATH`. The portal reads it
   through the ordinary ADR-0003 collector `fetcher` hook.
3. **Manual first.** The export defaults to interactive sign-in and is run
   weekly by a Teams administrator. Unattended runs (`-Auth Secret` /
   `Certificate`) are supported but wait on the directory role decision and
   PowerShell 7 on the server.
4. **Status comes from Graph, at collection time.** Every member is resolved
   via `users/{id}` (accountEnabled), `directory/deletedItems/{id}` and
   `groups/{id}` daily. Who is assigned is as of the export; whether they still
   work here is as of today. A lookup that fails for any reason other than
   not-found is **Unknown**, never departed.
5. **Each export is a period.** Rows are keyed by export date, so weekly
   exports accumulate history. Exports older than `CALL_QUEUE_MAX_AGE_HOURS`
   (default 8 days) are flagged on the report.
6. **Missing export is a skip, not a failure.** Collection checks for the file
   first and records no failed run until it exists.

## Consequences

- Queue membership is up to a week old; account status is up to a day old.
- Paging is the script's responsibility: `Get-CsCallQueue` returns only 100
  queues unless paged.
- New tables `cq_queue` / `cq_agent` (migration 0009). The v12 `call_queue`
  tables, if present in an older database, are left untouched and unused.
- When Microsoft adds call queues to Graph, the fetcher is replaced and the
  script retired; tables and reports are unaffected.
