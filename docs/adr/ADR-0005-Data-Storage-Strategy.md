# ADR-0005: Data Storage Strategy

**Status:** Proposed
**Date:** August 2026
**Owner:** Infrastructure Operations
**Contributors:** Tom Garner, Vikash Pandey
**Related:** ADR-0001 — M365 Insights Portal Platform Strategy; ADR-0003 — Graph Data Collection; ADR-0004 — Authentication Strategy

---

## Context

ADR-0001 stated that data storage may evolve over time, that initial implementations may use lightweight storage for rapid delivery while preserving a migration path to enterprise databases, and that detailed storage decisions would be documented separately. This ADR is that separate document.

The storage requirements follow from decisions already made:

- **Historical trending** is a core platform property (ADR-0001), so storage must retain point-in-time snapshots, not just the current state.
- **Collection is idempotent and restatements are expected** (ADR-0003), so the store must support replacing a reporting period's rows in place rather than accumulating duplicates.
- **The workload is read-heavy and batch-written.** Collection writes on a schedule; the portal reads on page view. There is no high-concurrency transactional requirement, because the portal is not a real-time monitoring solution.
- **The data is sensitive.** It includes tenant-wide, per-user activity data (ADR-0004), which carries retention and access obligations.

## Decision

### Phase 1 — Initial Delivery: SQLite

Initial delivery uses **SQLite** as the lightweight storage option ADR-0001 anticipated.

Justification:

- Zero infrastructure provisioning, which is what makes rapid delivery of the three initial Copilot modules possible.
- Ships with Python; no additional server component to operate (ADR-0002).
- Entirely adequate for the expected data volume — aggregated daily and per-period reporting rows for a single tenant — under a read-heavy, single-writer access pattern.
- Fully relational, so the schema built in Phase 1 is the schema that migrates.

Constraints accepted in Phase 1:

- A single writer. Collection jobs must not run concurrently against the same database.
- No native network access; the database file is local to the application host.
- Backup is file-level and must be scheduled explicitly.

### Phase 2 — Enterprise Database

The platform migrates to a managed enterprise relational database — Azure SQL Database or SQL Server — when any of the following triggers occur:

| Trigger | Rationale |
|---|---|
| More than one application instance must access the store | SQLite does not support this safely |
| Concurrent collection jobs are required across modules | Single-writer constraint becomes limiting |
| Query performance degrades below acceptable page-render times | Volume has outgrown the engine |
| Enterprise backup, HA, or DR requirements are formally applied to the platform | File-level backup no longer satisfies policy |
| The dataset must be shared with downstream consumers such as Power BI | Network-accessible store required |

Migration is a platform-level change. Because all data access goes through the shared data layer, no report module changes.

### Preserving the Migration Path

The following rules are binding from day one. They are what make Phase 1 a starting point rather than a trap:

1. **No raw SQL in modules.** All data access goes through the shared data-access layer. Modules never open a database connection directly.
2. **Portable schema only.** No SQLite-specific types, functions, or behaviors. Explicit, standard column types throughout — the platform does not rely on SQLite's flexible typing.
3. **Explicit typing for dates and numbers.** Dates stored in ISO 8601, UTC. Numeric measures stored as numeric types, never text.
4. **Versioned migrations from the first release.** Schema changes ship as ordered, reversible migration scripts. The schema is never modified by hand.
5. **Surrogate keys plus declared natural keys.** Every snapshot table declares the natural key used for idempotent replacement (ADR-0003).

### Data Model Principles

- **Snapshot tables** record, for each dataset, both the reporting period the data describes and the collection timestamp at which it was observed. These are distinct columns and both are retained, because Microsoft restates recent periods (ADR-0003).
- **A run table** records every collection attempt with its outcome, row count, Graph endpoint, and API version, making data freshness and collection health queryable.
- **Aggregate and trend tables** may be derived from snapshots for query performance, but are always reproducible from the snapshots — derived data is never the system of record.
- **Reference data** (module registry, schedule definitions, retention classes) is stored in the same database, versioned with the schema.

### Retention and Protection

- Retention is defined per dataset as a retention class in the collector definition, not hard-coded per module. Retention periods are set through governance with input from Security and Compliance, and must be agreed before the first module carrying user-level detail goes live.
- Detail-level, per-user rows and long-horizon aggregate trend rows may carry different retention. Aggregate trends can be retained longer than the per-user detail they were derived from, which is the preferred posture for a platform whose stated purpose includes ROI measurement and executive reporting.
- Purge of expired data is an automated scheduled job, logged like any other platform job.
- The database is encrypted at rest and is treated as a sensitive data store for backup, access, and handling purposes.
- Access to the underlying store is restricted to the platform service identity and named administrators. Portal users reach data only through the application's authorization model (ADR-0004).

## Alternatives Considered

**Start directly on Azure SQL.** Rejected for Phase 1. It is the correct long-term target and is named as the Phase 2 destination, but provisioning, networking, and cost approval ahead of the first module works against the incremental delivery principle in ADR-0001. The migration rules above keep this option cheap to exercise later.

**Flat files — CSV, JSON, or Parquet on a file share.** Rejected. Trivial to write, but idempotent period replacement, run tracking, and trend queries all become bespoke code, and the result is closer to the manual-export process ADR-0001 exists to replace.

**SharePoint list storage.** Rejected. Item limits, throttling, and query constraints make it unsuitable as a trending store, and it inverts the platform's role by making a Microsoft 365 workload both a data source and a data store.

**A data warehouse or lakehouse (Fabric, Synapse).** Rejected as premature. Appropriate if the platform later expands to many workloads at high volume, but disproportionate to three Copilot modules for a single tenant. Not foreclosed — Phase 2's network-accessible relational store is a reasonable staging point toward it.

**NoSQL document store.** Rejected. The data is tabular, periodic, and queried relationally for trends. A document model adds no advantage here.

## Consequences

**Positive**

- The first modules ship without waiting on infrastructure provisioning.
- The migration path is real, because portability is enforced by rules rather than intended by hope.
- Snapshot-plus-run modeling makes both trending and data-freshness reporting first-class.
- Migration is a platform change, not a per-module rewrite.

**Negative**

- Phase 1 carries genuine constraints — single writer, single host, file-level backup — that bound how far the platform can scale before migration becomes mandatory.
- The portability rules impose discipline that will occasionally feel unnecessary while SQLite is still in use.
- A migration event will eventually have to be planned, tested, and executed; deferring it is a decision to do it later, not to avoid it.
- Retention policy for tenant-wide user-level data must be agreed with Security and Compliance before the first detail-level module goes live, which is a governance dependency on the delivery schedule.

## Open Items

- Confirm hosting model, which determines the Phase 2 target and interacts with the managed identity question in ADR-0004.
- Agree retention classes and periods with Security and Compliance.
- Define the backup schedule and restore test procedure for Phase 1.
