# ADR-0004: Authentication Strategy

**Status:** Proposed
**Date:** August 2026
**Owner:** Infrastructure Operations
**Contributors:** Tom Garner, Vikash Pandey
**Related:** ADR-0001 — M365 Insights Portal Platform Strategy; ADR-0002 — Technology Stack; ADR-0003 — Graph Data Collection

---

## Context

ADR-0001 names MSAL as the authentication component of the preferred stack and lists Authentication among the common services that shall be shared across all modules. It also notes a consistent security model as a benefit of the Graph First principle.

The platform has two distinct authentication problems, and conflating them is the most common failure mode in reporting portals:

1. **Portal access** — proving who is using the portal, and what they are permitted to see. This is interactive and user-scoped.
2. **Data collection** — reading tenant-wide Microsoft 365 reporting data on an unattended schedule. This is non-interactive and requires tenant-level permissions no individual user should hold on the portal's behalf.

The data involved is sensitive. Tenant-wide usage reporting exposes per-user activity across the organization, which makes both the permission set and the access model matters of governance, not just implementation.

## Decision

The platform will use **two separate identities with two separate authentication flows**, both implemented once as shared services and consumed by all modules.

### Identity 1 — Portal Sign-In (Delegated)

| Aspect | Decision |
|---|---|
| Flow | OAuth 2.0 authorization code flow with PKCE, via MSAL |
| Identity provider | Microsoft Entra ID, single-tenant |
| Purpose | Authenticate the human using the portal |
| Graph permissions | Minimal — sign-in and basic profile only |
| Session | Server-side session, short-lived, with idle timeout |
| Enforcement | Every route requires an authenticated session by default; anonymous access is opt-in per route and used only for health endpoints |

The portal sign-in identity is **never** used to read reporting data. Its only job is to establish who the user is so authorization can be applied.

### Identity 2 — Data Collection (Application / Client Credentials)

| Aspect | Decision |
|---|---|
| Flow | OAuth 2.0 client credentials, via MSAL confidential client |
| Identity | Dedicated Entra ID app registration, used only by the collector |
| Purpose | Unattended tenant-wide reporting collection (ADR-0003) |
| Credential type | Certificate credentials preferred over client secrets |
| Permission type | Application permissions, admin-consented |
| Scope discipline | Read-only. No write, no mail, no file content permissions, ever |

**Permission principle:** the collection identity holds the narrowest read-only report permission set required by the registered collector definitions, and nothing beyond it. Every permission added is justified against a specific dataset in a collector definition. A permission with no collector justifying it is removed.

### Authorization Inside the Portal

Authentication establishes identity; it does not grant access to data. The portal applies role-based authorization on top:

| Role | Access |
|---|---|
| Viewer | Aggregate and summary reporting |
| Analyst | Aggregate plus detail-level reporting |
| Administrator | All reporting, plus collection health, run history, and schedule configuration |

Role membership is driven by Entra ID security group membership, not by a list maintained inside the application. This keeps access governance in the same place as the rest of the organization's identity governance.

Because the collection identity reads tenant-wide user-level data, **the portal must not surface that data indiscriminately.** Detail-level, per-user views are restricted to Analyst and Administrator roles. Executive KPI and adoption-trend views — the primary consumption path in ADR-0001 — are aggregate and available to Viewers.

### Credential Handling

- Secrets and certificates are never committed to source control and never written to configuration files in the repository.
- Credentials are supplied to the runtime through a secret store or protected environment configuration.
- Certificate and secret expiry is tracked, with renewal scheduled ahead of expiration. An expired collection credential silently stops all collection, so expiry monitoring is a platform requirement, not an operational nicety.
- Token acquisition uses MSAL's token cache. Tokens are held in memory only and are never persisted to the reporting store or written to logs.
- Access tokens, refresh tokens, and client secrets must never appear in application logs, error pages, or exported reports.

## Alternatives Considered

**A single delegated identity for both portal and collection.** Rejected. It would require the signed-in user to personally hold tenant-wide reporting permissions, breaks entirely for unattended scheduled collection, and makes the data visible in the portal a function of who happens to be logged in.

**Client secrets instead of certificates.** Rejected as the preferred option. Secrets are easier to stand up but are higher risk in handling and rotation. A secret may be used for initial development only, with migration to certificate credentials before production use.

**Application-managed local accounts.** Rejected outright. It creates a second identity store outside Entra ID governance, with its own password handling and lifecycle, for no benefit.

**Managed identity.** Not selected now because it constrains the hosting model, which is not yet fixed. It remains the preferred direction if and when the platform is hosted on a compute service that supports it, and would remove standing credentials entirely. This should be revisited when hosting is decided.

## Consequences

**Positive**

- Clean separation between who is using the portal and what the platform is permitted to read.
- Unattended collection works without any user session present.
- Access governance lives in Entra ID groups alongside the rest of the organization's identity model.
- Read-only, least-privilege application permissions bound the blast radius of a credential compromise.

**Negative**

- Two identities to register, document, and maintain.
- Admin consent is required for the application permissions, which makes onboarding a governance step rather than a self-service one.
- Certificate lifecycle management becomes an ongoing operational responsibility, and expiry causes silent collection failure if unmonitored.
- Role definitions require agreement on who may see per-user activity data before the first detail-level module ships.

## Open Items

- Confirm the hosting model, then re-evaluate managed identity as a replacement for certificate credentials.
- Confirm the owning Entra ID groups for each portal role.
- Confirm whether tenant report privacy settings will conceal user identifiers, which interacts directly with the detail-level access model above and with the pseudonymization handling in ADR-0003.
