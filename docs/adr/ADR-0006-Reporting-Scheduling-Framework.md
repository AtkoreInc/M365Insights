# ADR-0006: Reporting & Scheduling Framework

**Status:** Proposed
**Date:** August 2026
**Owner:** Infrastructure Operations
**Contributors:** Tom Garner, Vikash Pandey
**Related:** ADR-0001 — M365 Insights Portal Platform Strategy; ADR-0003 — Graph Data Collection; ADR-0004 — Authentication Strategy; ADR-0005 — Data Storage Strategy

---

## Context

ADR-0001 committed the platform to scheduled report distribution; CSV, Excel, and PDF export; interactive dashboards; and executive-level KPI reporting. It named Scheduling, the reporting engine, and the export engine as shared services, and stated plainly that no report module shall implement duplicate functionality already available in the platform.

Two of the four success criteria in ADR-0001 depend directly on this framework: executives receive scheduled reports, and no manual CSV exports are required. This ADR defines the framework that delivers them.

The framework covers three related concerns:

1. **Scheduling** — running collection and distribution jobs unattended, on time, without overlap.
2. **Reporting** — turning stored snapshots into dashboards and report views consistently across modules.
3. **Distribution and export** — rendering to CSV, Excel, and PDF and delivering to recipients.

## Decision

### Scheduling

A **single platform scheduler** owns all recurring work. Modules register job definitions; they do not start their own timers, threads, or background loops.

Job types:

| Type | Purpose |
|---|---|
| Collection | Retrieve data from Microsoft Graph (ADR-0003) |
| Aggregation | Build derived trend and KPI tables from snapshots (ADR-0005) |
| Distribution | Render and deliver scheduled reports |
| Maintenance | Retention purge, credential expiry checks, housekeeping |

Scheduler behavior, implemented once:

- **Overlap prevention.** A job instance will not start while a prior instance of the same job is still running. This is required, not optional, given the single-writer constraint in ADR-0005.
- **Ordering.** Distribution jobs depend on the collection and aggregation jobs feeding them. A distribution job whose upstream data is stale sends with an explicit staleness notice rather than sending silently against old data.
- **Time zone.** All schedules are defined in a single configured business time zone; all stored timestamps remain UTC (ADR-0005).
- **Missed runs.** If the platform was unavailable at the scheduled time, the job runs on next startup rather than being skipped, subject to a maximum catch-up window.
- **Failure handling.** Bounded retries with backoff, then the run is marked failed and surfaced. A failed job never fails silently.
- **Job history.** Every run is recorded with start time, end time, outcome, and row or recipient counts, queryable from the portal.

The scheduler runs in-process with the application in Phase 1, consistent with the lightweight posture of ADR-0002 and ADR-0005. If the platform later scales to multiple instances, the scheduler must move to a single designated instance or an external trigger, because two schedulers against one store would violate the overlap and single-writer constraints. This is tracked as an open item alongside the hosting decision.

### Reporting Engine

The reporting engine is the shared layer between stored data and every user-facing view.

- **Report definitions, not report code.** A module declares a report — its dataset, dimensions, measures, default period, and visualization type. The engine renders it. Modules do not write their own page templates, chart initialization, or export handlers.
- **Consistent shell.** Every report renders inside the same Bootstrap layout with the same period selector, filter controls, and export actions (ADR-0002). This is what delivers the consistent user experience named as a positive consequence in ADR-0001.
- **Standard visualizations.** A fixed set of Chart.js visualization types — trend line, bar, stacked bar, donut, and KPI tile. A module needing a visualization outside this set extends the shared set for everyone rather than adding a local one.
- **Executive KPI views.** KPI tiles are first-class report elements with a current value, a prior-period comparison, and a trend direction, satisfying the executive-level KPI reporting requirement.
- **Data freshness is always visible.** Every report displays the reporting period it covers and when that data was last collected. Because Microsoft restates recent periods (ADR-0003), reports covering provisional periods label them as provisional.
- **Authorization is enforced in the engine.** Report definitions declare the minimum role required, and the engine enforces it (ADR-0004). Authorization is never left to individual module templates.

### Export Engine

One export implementation serves every report. A module never writes export code.

| Format | Use | Behavior |
|---|---|---|
| CSV | Analysis and downstream ingestion | Full result set, UTF-8, standard delimiters |
| Excel | Business consumption | Formatted headers, typed columns, freeze panes, one sheet per report section |
| PDF | Executive and archival distribution | Server-side render of the report view including charts, with title, period covered, collection date, and page numbering |

All exports carry the same header block: report name, reporting period, collection timestamp, and generation timestamp. An exported file must be self-describing, because it will be read outside the portal where no context is available.

Exports respect the requesting user's authorization. A Viewer cannot export detail-level data they cannot view on screen.

### Distribution

Scheduled distribution is defined by subscription:

| Field | Purpose |
|---|---|
| `report` | Report definition to render |
| `schedule` | Cadence — daily, weekly, or monthly |
| `format` | PDF, Excel, or CSV |
| `recipients` | Entra ID users or groups |
| `delivery` | Email attachment, or link to the portal |
| `filters` | Optional saved filter context |

Rules:

- **Recipients are Entra ID users or groups**, resolved at send time, so distribution lists follow organizational changes rather than drifting (ADR-0004).
- **Authorization applies to delivery.** A subscription cannot deliver data the recipient is not authorized to see. Where a recipient's role does not permit the detail level, they receive the aggregate view or are excluded, and the subscription owner is told.
- **Delivery is logged.** Every send records recipients, format, report period, and outcome.
- **Failures notify the subscription owner**, not only the platform log.
- **Group-size and attachment-size limits are enforced**, with large exports delivered as a portal link rather than an attachment.
- **Subscriptions are owned.** Every subscription has a named owner responsible for its continued relevance; ownerless subscriptions are candidates for removal during governance review.

## Alternatives Considered

**Per-module schedulers and background threads.** Rejected. Multiple independent schedulers against a single-writer store produce overlapping writes and unpredictable failure modes, and it directly violates the no-duplicate-functionality rule in ADR-0001.

**Operating system cron or Windows Task Scheduler.** Rejected as the primary mechanism. It works, but moves job definitions outside the application and outside source control, and gives the portal no visibility into job history or failure state. It remains acceptable as an external trigger invoking the platform scheduler if the hosting model later requires it.

**Power Automate for distribution.** Rejected as the primary mechanism. It would split the distribution logic across two platforms with two governance models and two failure surfaces, and would leave the platform unable to report on its own delivery history.

**Per-module export handlers.** Rejected. It guarantees inconsistent file formats across modules, which is exactly the fragmented experience the platform exists to prevent.

**Client-side PDF generation.** Rejected. Output is browser-dependent, cannot run unattended for scheduled distribution, and cannot be produced by the scheduler at all.

## Consequences

**Positive**

- Directly delivers two of ADR-0001's success criteria: automated executive report delivery, and elimination of manual CSV exports.
- Adding a report becomes a declaration rather than an implementation, which is what makes new report domains addable without redesigning the platform.
- Consistent exports and a consistent report shell across every module.
- Job and delivery history make the platform's own reliability reportable.

**Negative**

- The scheduler is a single point of failure; if it stops, both collection and distribution stop.
- The in-process scheduler constrains the platform to a single application instance until the hosting decision is revisited.
- Server-side PDF rendering is the most operationally fragile component of the stack and needs its own maintenance attention (ADR-0002).
- The declarative report model constrains module authors; genuinely novel visualizations require extending the shared engine, which is slower than building one locally — this is a deliberate trade in favor of consistency.
- Email distribution introduces mailbox, size, and deliverability considerations that are outside the platform's control.

## Open Items

- Confirm the sending identity and mailbox used for scheduled distribution, and whether it requires a dedicated service mailbox.
- Confirm the hosting model, which determines whether the in-process scheduler remains viable.
- Agree the default distribution cadence and recipient groups for the initial Copilot executive reporting.
