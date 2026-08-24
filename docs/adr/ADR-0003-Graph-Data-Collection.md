# ADR-0003: Graph Data Collection

**Status:** Proposed
**Date:** August 2026
**Owner:** Infrastructure Operations
**Contributors:** Tom Garner, Vikash Pandey
**Related:** ADR-0001 — M365 Insights Portal Platform Strategy; ADR-0004 — Authentication Strategy; ADR-0005 — Data Storage Strategy

---

## Context

ADR-0001 established Graph First as an architectural principle: Microsoft Graph is the preferred source of data whenever available. It also established that the platform stores historical snapshots to enable adoption trends, usage trends, ROI measurement, and executive reporting, and that the portal is explicitly not a real-time monitoring solution.

What ADR-0001 did not define is *how* collection works — the mechanics that every module must share if the Build Once, Reuse Often principle is to hold. Without a single collection contract, each module would implement its own paging, throttling, retry, and snapshot logic, which is precisely the duplicated effort ADR-0001 set out to eliminate.

Two properties of the Microsoft 365 reporting data materially shape this decision:

1. **Reporting data is not real-time.** Usage and activity reports are published on a lag and are periodically restated. A collection design that assumes same-day completeness will produce trend lines that silently change after the fact.
2. **Tenant privacy settings can pseudonymize user-level report data.** Where display names and UPNs are concealed at the tenant level, the collector receives obfuscated identifiers. This must be detected and surfaced, not silently rendered as missing data.

## Decision

Data collection will be implemented as a **shared platform service**, not as per-module code. Modules declare *what* to collect; the platform owns *how* it is collected, retried, and persisted.

### Collection Contract

Each report module registers a collector definition specifying:

| Field | Purpose |
|---|---|
| `module` | Owning report domain (e.g. `copilot`, `agents`) |
| `dataset` | Logical dataset name, unique within the module |
| `graph_endpoint` | Microsoft Graph resource to call |
| `graph_version` | `v1.0` or `beta`, recorded explicitly |
| `permissions` | Required Graph application permissions |
| `period` | Aggregation window requested from Graph |
| `schedule` | Collection cadence |
| `key_fields` | Fields forming the natural key for deduplication |
| `retention` | Retention class for collected snapshots |

### Platform-Owned Collection Behavior

The shared collector service implements the following once, for all modules:

- **Authentication.** Token acquisition and caching via the shared authentication service (ADR-0004). Collectors never handle credentials directly.
- **Paging.** Full traversal of `@odata.nextLink` until exhaustion. Partial page reads are treated as a failed run, never as a complete dataset.
- **Throttling and retry.** Honor HTTP 429 `Retry-After` headers; exponential backoff with jitter on transient 5xx responses; a bounded retry ceiling after which the run is marked failed.
- **Run tracking.** Every collection attempt writes a run record capturing dataset, start and end time, Graph endpoint and API version, row count, and outcome. A dataset with no successful run for its expected window is a reportable condition.
- **Idempotency.** Re-running a collection for a period that already has data replaces that period's rows rather than appending duplicates, keyed on `key_fields`.
- **Restatement handling.** Because Microsoft restates recent reporting periods, the collector re-collects a trailing re-look window on each run and overwrites those periods, rather than treating the first observation as final.
- **Snapshot semantics.** Each successful run persists a point-in-time snapshot stamped with both the reporting period the data describes and the collection timestamp at which it was observed. These two dates are distinct and both are retained.
- **Pseudonymization detection.** Where returned user identifiers are concealed by tenant report privacy settings, the run is flagged and the condition is surfaced in the portal, so that a pseudonymized report is never mistaken for a data quality defect.

### Initial Datasets

Matching the initial delivery scope in ADR-0001:

| Module | Dataset | Content |
|---|---|---|
| Copilot Adoption | Copilot user activity | Per-user Copilot activity across Microsoft 365 applications |
| Copilot Chat | Copilot chat activity | Chat usage volumes and active-user counts |
| Agent Usage | Agent usage | Agent invocation and usage metrics |

Exact Graph endpoint paths, API versions, and response schemas for these datasets are recorded in the collector definitions in the repository and validated against current Microsoft Graph documentation at implementation time. They are deliberately not hard-coded into this ADR, because Microsoft's Copilot reporting endpoints are still evolving and an ADR should not become the authoritative schema reference.

### Rules

- No module may call Microsoft Graph directly. All access is through the shared collector service.
- Every Graph call records the API version used. Where a `beta` endpoint is required, the collector definition must state it explicitly, and a migration to `v1.0` is tracked as follow-up work.
- Where Microsoft Graph does not expose a required dataset, the gap is documented and an alternative source proposed through governance — the Graph First principle is a preference with an escape hatch, not an absolute prohibition.
- Collection failures are visible in the portal. Silent failure is treated as a defect.

## Alternatives Considered

**Per-module collection code.** Rejected. It duplicates paging, throttling, and retry logic across every module and directly violates the no-duplicate-functionality rule in ADR-0001.

**On-demand collection at page render.** Rejected. It makes the portal dependent on Graph availability and latency for every page view, cannot build history, and would push the platform toward the real-time posture ADR-0001 explicitly excludes.

**Manual CSV export from the Microsoft 365 Admin Center.** Rejected. Eliminating manual CSV exports is one of the stated success criteria of ADR-0001.

## Consequences

**Positive**

- One implementation of the hard parts — paging, throttling, retry, idempotency — maintained in one place.
- Historical trending becomes a platform property rather than a per-module feature.
- Adding a new report domain becomes largely a matter of declaring a collector definition.
- Run tracking makes data freshness and collection health auditable.

**Negative**

- The shared collector is a single point of failure; an outage stops collection for every module.
- Modules with unusual Graph shapes may need extensions to the shared contract rather than local workarounds.
- Reliance on Microsoft's reporting lag and restatement behavior means the most recent periods are provisional by design, and this must be communicated in the UI.
- Copilot reporting endpoints are still maturing; endpoint changes will require collector updates.
