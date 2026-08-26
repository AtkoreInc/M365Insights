# ADR-0002: Technology Stack

**Status:** Proposed
**Date:** August 2026
**Owner:** Infrastructure Operations
**Contributors:** Tom Garner, Vikash Pandey
**Related:** ADR-0001 — M365 Insights Portal Platform Strategy

---

## Context

ADR-0001 established the M365 Insights Portal as a centralized, modular reporting platform and named a preferred implementation stack of Python, Flask, Microsoft Graph, MSAL authentication, Bootstrap, and Chart.js. That ADR stated the direction but did not record why each component was selected, what alternatives were considered, or what constraints the choice places on module authors.

This ADR ratifies that stack and documents the reasoning, so that future modules are built consistently and so that any future deviation is a conscious, reviewed decision rather than drift.

Constraints that shaped the choice:

- Infrastructure Operations owns the platform long term and must be able to maintain it with existing team skills.
- The primary data source is Microsoft Graph, which has first-party SDK and authentication support in the chosen language.
- Initial delivery must be fast — three Copilot modules — without foreclosing enterprise-grade evolution.
- The portal is a reporting and trending surface, not a real-time monitoring system, so the stack does not need streaming or sub-second latency capabilities.

## Decision

The M365 Insights Portal will be implemented on the following stack.

### Application Layer

| Component | Selection | Rationale |
|---|---|---|
| Language | Python 3.11+ | Existing team proficiency; strong Microsoft Graph and data-handling library support; low barrier for module contributors. |
| Web framework | Flask | Lightweight and unopinionated, which suits a modular framework where each report domain plugs in. Flask Blueprints map directly to the module model in ADR-0001. |
| Module pattern | Flask Blueprint per report domain | Each domain (Copilot, Agents, Teams, SharePoint, OneDrive, Licensing, Security) registers as a Blueprint against shared platform services. |
| WSGI server | Production WSGI server (e.g. Waitress or Gunicorn), fronted by a reverse proxy | The Flask development server is not permitted in any non-development environment. |

### Data Layer

| Component | Selection | Rationale |
|---|---|---|
| Data source | Microsoft Graph | Directly implements the Graph First principle in ADR-0001. |
| Authentication | MSAL | Microsoft-supported library; consistent security model across all modules. See ADR-0004. |
| Storage | Lightweight storage initially, with a defined migration path | ADR-0001 explicitly defers this. See ADR-0005. |
| Data handling | pandas for transformation and export shaping | Serves the CSV and Excel export requirements without bespoke code per module. |

### Presentation Layer

| Component | Selection | Rationale |
|---|---|---|
| UI framework | Bootstrap 5 | Delivers the consistent user experience named as a positive consequence in ADR-0001 without a front-end build pipeline. |
| Charting | Chart.js | Client-side, dependency-light, sufficient for adoption and trend visualizations. |
| Templating | Jinja2 | Ships with Flask; no additional dependency. |
| Front-end build | None | Server-rendered pages with CDN or vendored static assets. A JavaScript SPA framework is explicitly out of scope. |

### Supporting Components

| Concern | Selection |
|---|---|
| Scheduling | Application-level scheduler for collection and distribution jobs. See ADR-0006. |
| Excel export | openpyxl or equivalent |
| PDF export | Server-side HTML-to-PDF rendering |
| Dependency management | Pinned requirements file with a documented upgrade cadence |
| Source control | Git, hosted in the organization's GitHub repository |

## Alternatives Considered

**Power BI as the delivery platform.** Rejected as the primary implementation. Power BI is strong for visualization but weaker for the scheduled Graph collection, historical snapshotting, and multi-format export requirements in ADR-0001, and would place module logic in a surface Infrastructure Operations does not fully control. Power BI remains viable as a downstream consumer of the platform's stored data.

**PowerShell-based reporting scripts.** Rejected as the platform. This is the closest analogue to today's manual process and reproduces exactly the duplicated-effort and inconsistent-experience problems ADR-0001 set out to eliminate. PowerShell may still be used for operational tasks around the platform.

**Django instead of Flask.** Rejected. Django's batteries-included model brings an ORM, admin, and conventions heavier than a modular reporting portal requires, and its structure fits a single application better than a plug-in framework of independent modules.

**A JavaScript SPA front end (React or similar).** Rejected. It adds a build toolchain, a second language, and a second dependency tree for a workload that is predominantly server-rendered tables and charts.

## Consequences

**Positive**

- One stack, one set of conventions, one skill set to maintain.
- Blueprint modularity enforces the Build Once, Reuse Often principle structurally, not just by policy.
- No front-end build pipeline keeps the barrier to contributing a module low.
- Every component is either Microsoft-supported or a long-lived open-source project.

**Negative**

- Python and Flask are not a managed platform; Infrastructure Operations owns runtime, patching, and hosting.
- Chart.js covers standard visualizations but is less capable than a dedicated BI tool for ad-hoc exploration.
- Server-side PDF rendering introduces a dependency that requires its own maintenance attention.

## Compliance

- No module may introduce an additional web framework, charting library, or CSS framework without a superseding ADR.
- A module may add a domain-specific library where it does not duplicate an existing platform service, per the no-duplicate-functionality rule in ADR-0001.
- Stack changes require review through the normal IT governance process.
