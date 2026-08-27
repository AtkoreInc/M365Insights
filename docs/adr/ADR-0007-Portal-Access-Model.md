# ADR-0007: Portal Access Model — Open Access on the Internal Network

**Status:** Accepted
**Date:** August 2026
**Owner:** Infrastructure Operations
**Contributors:** Tom Garner, Vikash Pandey
**Related:** ADR-0004 — Authentication Strategy (partially superseded); ADR-0003 — Graph Data Collection; ADR-0006 — Reporting & Scheduling Framework

---

## Context

ADR-0004 specified two separate identities: delegated Entra ID sign-in for portal
access (Identity 1), and application client credentials for unattended collection
(Identity 2). Identity 2 is in service and unaffected by this decision.

Identity 1 cannot be completed as specified in the current deployment.

The portal is published by iVistaar behind IIS at:

```
http://ushars19mog1:8080/apps/m365insights/
```

**Entra ID rejects non-HTTPS redirect URIs for anything other than `localhost`
or `127.0.0.1`.** This constraint was recorded as a prerequisite in
`docs/DEPLOYMENT.md` before the first deploy and has now materialised: the
gateway does not terminate TLS, so no redirect URI for this address can be
registered, and the authorization code flow cannot complete. The observed
symptom was a sign-in that hung indefinitely, because the deployed
`REDIRECT_URI` still pointed at `http://127.0.0.1:18105/auth/callback` — a
loopback address that resolves to the visitor's own workstation rather than the
server.

Obtaining an internal-CA certificate and terminating TLS is the correct long-term
fix, but it is a dependency on another team with its own lead time. The reporting
platform has users waiting and its collection pipeline is already working.

## Decision

The portal will serve **all reporting to any user who can reach it on the
internal network, without an interactive sign-in.**

Access is introduced as a mode rather than a rewrite, so the Entra path remains
intact and can be re-enabled by configuration once TLS is available:

| `AUTH_MODE` | Behaviour |
|---|---|
| `open` (default) | No sign-in. Every visitor is granted the role in `OPEN_ACCESS_ROLE`. |
| `entra` | The delegated Entra ID sign-in of ADR-0004 Identity 1, unchanged. |

`OPEN_ACCESS_ROLE` defaults to `ANALYST`, which grants aggregate and
detail-level reporting plus schedule configuration — the stated requirement that
any user can see the data and schedule reports. The Health page, collection run
history and configuration diagnostics remain `ADMINISTRATOR`-only and are
therefore not exposed by the default.

The role model of ADR-0004 is **retained in full**. Open access grants one role;
it does not remove role enforcement. Every route keeps its `requires_role`
decorator, and raising or lowering access is a single configuration value rather
than a code change.

**Identity 2 is untouched.** Collection continues to authenticate to Entra ID
with application credentials, so the sensitivity of the underlying Graph
permissions is unchanged by this decision.

### Compensating controls

Because network reachability is now the access control, it must actually be a
control:

- The portal must remain reachable only from the internal corporate network. It
  must not be published externally, and no external DNS record should resolve to
  it.
- Waitress remains bound to `127.0.0.1`, so the app is reachable only through the
  IIS gateway and never directly.
- `ALLOW_DETAIL_EMAIL` stays `false`. Per-user detail reports are not emailable
  to free-text recipients without Security and Compliance approval (ADR-0004,
  ADR-0006).
- `ALLOWED_RECIPIENT_DOMAINS` stays restricted to `atkore.com`, so reporting that
  names employees cannot be mailed outside the organization.
- The configuration validator surfaces open access as a standing item on the
  Health page, so the posture is visible rather than forgotten.

## Consequences

**Positive**

- The platform delivers value now instead of waiting on a certificate request.
- No sign-in friction; adoption reporting is one click from a bookmark.
- The blocking dependency on TLS is removed from the critical path.
- The Entra implementation is preserved, not deleted — re-enabling is a config change.
- Collection security is unchanged.

**Negative**

- **There is no user identity, and therefore no per-user audit trail.** The
  distribution log records a shared mailbox as the actor rather than a person.
  Nothing records who viewed a report.
- Anyone on the corporate network who learns the URL can view Copilot adoption
  data, including per-user detail at the default `ANALYST` role.
- Subscriptions have no individual owner. Every visitor can edit or delete any
  schedule, because they all present as the same principal.
- This weakens the governance position of ADR-0004, which placed access
  governance in Entra ID groups alongside the rest of the organization's
  identity model. That alignment is lost while this mode is active.

**Risk acceptance:** the data exposed is tenant-internal Microsoft 365 usage
reporting that names employees. Serving it without identity is a governance
decision, not an implementation detail, and requires the acceptance of
Infrastructure Operations leadership. This ADR records the decision so it is
visible and revisitable rather than an undocumented configuration state.

## Alternatives Considered

**Terminate TLS and keep Entra sign-in.** The correct answer, and still the
target state. Deferred only because of certificate lead time, not because it was
rejected. Tracked as an open item below.

**Windows Integrated Authentication via IIS.** Genuinely attractive: it needs no
TLS, prompts the user for nothing on a domain-joined machine, and preserves a
real identity for audit. Not selected now because it requires an IIS
authentication change plus a rewrite of role resolution from Entra group object
IDs to Active Directory group lookup, which needs a directory query library the
offline deployment server does not have. Retained as the preferred fallback if
TLS remains blocked, since it satisfies the "no sign-in prompt" requirement
*without* discarding identity.

**Set `DEMO_MODE=TRUE`.** Rejected. It bypasses authentication but also disables
Graph collection, so the portal would show no real data.

**Application-managed local accounts.** Rejected for the same reasons as in
ADR-0004: a second identity store outside Entra ID governance, with its own
password lifecycle, for no benefit.

## Open Items

- Request an internal-CA certificate for the portal hostname and configure TLS at
  the gateway. On completion, set `AUTH_MODE=entra`, register the HTTPS redirect
  URI, and set `SESSION_COOKIE_SECURE=true`.
- If TLS is delayed beyond the next quarter, implement Windows Integrated
  Authentication as an interim identity-preserving alternative.
- Confirm leadership acceptance of the risk recorded above.
- Re-evaluate `OPEN_ACCESS_ROLE`. If per-user detail should not be broadly
  visible, lower it to `VIEWER` — noting that this also removes the ability to
  schedule reports, which is currently a stated requirement.
