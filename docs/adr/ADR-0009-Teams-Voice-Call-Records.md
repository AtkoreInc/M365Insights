# ADR-0009: Teams Voice Usage and Call Quality from Call Records

**Status:** Proposed
**Date:** November 2026
**Owner:** Infrastructure Operations
**Contributors:** Tom Garner, Vikash Pandey
**Related:** ADR-0003 Graph Data Collection; ADR-0004 Authentication Strategy; ADR-0005 Data Storage; ADR-0008 Non-Graph Data Sources

---

## Context

Teams Voice reported call queue configuration only. Infrastructure Operations
also needs to know what phone service is used and costs, which Teams Phone
licences and numbers are idle, how busy each queue is and how many calls go
unanswered, and where call quality is poor.

Microsoft Graph serves the call side:

- `communications/callRecords/getPstnCalls` and `getDirectRoutingCalls` -
  every PSTN call, with user, direction, duration, destination and charge.
- `communications/callRecords` with sessions and segments - every Teams call,
  with per-stream jitter, packet loss, round trip, concealment, network and
  device. Kept by Microsoft for about 30 days.
- `users` (assignedPlans) and `subscribedSkus` - Teams Phone and calling plan
  licences. `getTeamsUserActivityUserDetail` - Teams call counts.

Phone number inventory is not in Graph; Teams PowerShell
`Get-CsPhoneNumberAssignment` serves it.

## Decision

1. **One new permission, `CallRecords.Read.All` (application).** Every other
   read uses permissions already held. A Teams Administrator directory role on
   the service principal does not substitute: call records are authorised by
   the Graph application permission only.
2. **Phone numbers join the ADR-0008 export** (schema 3). One script, one file;
   a number failure never blocks the queue export. Holders are checked against
   the directory daily, as queue members are. Resource accounts are disabled
   by design and are checked for existence only.
3. **Day-keyed periods.** Call collectors receive the UTC day they collect
   (the platform passes the period to fetchers that ask for it) and request
   exactly that day. Re-looks replace the day: 3 days for PSTN logs, 1 day for
   call records.
4. **Call records are read once per day** and shared by the queue volume and
   quality collectors. One request per call for sessions is unavoidable.
5. **Site = Entra ID Office location.** No separate building/subnet mapping is
   maintained; subnet is stored for later use.
6. **Poor audio uses the Call Quality Dashboard thresholds**, measured on the
   stream each person heard: jitter > 30 ms, packet loss > 10%, round trip >
   500 ms, concealed > 7%, degradation > 1.0.
7. **Queue volume is derived, not reported by Microsoft.** A call reached a
   queue when the queue's resource account is a participant; it was answered
   when a person other than the caller connected with audio. Microsoft's own
   queue analytics are available only through its Power BI connector.
8. **Retention.** Call detail is personal data: PSTN and queue calls are kept
   400 days, quality legs 180 days, configurable. Pruned by the daily job.
9. **Per-person reports are Analyst**; site, network, device, number and queue
   summaries are Viewer (ADR-0004).

## Consequences

- Quality and queue volume history starts from the backfill: at most 30 days.
- The unused-licence finding is provisional until 90 days of PSTN history
  exist; the report says so.
- Large call days take minutes to collect. If throttling becomes a problem,
  restrict the quality read to selected call types.
- The answered/not-answered rule should be checked against the Teams admin
  center for a sample of calls after go-live and refined if needed.
