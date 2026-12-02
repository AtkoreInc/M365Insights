# M365 Insights Portal

A centralized, modular reporting platform for Microsoft 365 operational and
adoption data, owned by Atkore Infrastructure Operations.

This repository implements **Step 1** of the delivery plan: the shared platform
framework plus the first report module (Copilot Adoption), which exists to prove
the framework end to end.

Architecture decisions are recorded in [`docs/adr/`](docs/adr/).

---

## What is built

### Shared platform services

Per ADR-0001's *Build Once, Reuse Often* principle, these are implemented once
and consumed by every module:

| Service | Location | Responsibility |
|---|---|---|
| Storage | `m365insights/platform/storage/` | SQLite, versioned migrations, snapshot + run repositories |
| Collection | `m365insights/platform/graph/` | Graph client with paging, throttling, retry; collector contract |
| Authentication | `m365insights/platform/auth/` | Two identities (ADR-0004), Entra ID group role resolution |
| Reporting | `m365insights/platform/reporting/` | Report definitions, render engine, shared report shell |
| Export | `m365insights/platform/export/` | CSV, Excel, PDF from one implementation |
| Scheduler | `m365insights/platform/scheduler/` | Collection, aggregation, distribution, maintenance jobs |
| Distribution | `m365insights/platform/distribution/` | SMTP delivery, on-demand send, scheduled subscriptions |
| Module registry | `m365insights/platform/modules/` | Blueprint discovery and registration |

### Copilot Adoption module

`m365insights/modules/copilot_adoption/` contributes a collector definition,
three report definitions and two scheduled jobs — and writes **no** paging,
retry, template or export code of its own. That is the test of the framework.

| Report | Visualization | Minimum role |
|---|---|---|
| Copilot Adoption Trend | Trend line + KPI tiles | Viewer |
| Copilot Usage by Application | Bar | Viewer |
| Copilot User Detail | Table | **Analyst** |

Per-user detail is restricted to Analyst and above because the collection
identity reads tenant-wide activity data (ADR-0004).

---

## Deploying

The portal is deployed to Windows Server via iVistaar, served under
`/apps/<slug>/` rather than at the site root. Entrypoint is `app:app`.

See **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)** for the full procedure,
including two prerequisites the network team must confirm first: outbound
HTTPS to Microsoft Graph, and TLS on the gateway so the OAuth redirect URI can
be registered (Entra ID rejects non-https redirect URIs).

Before the first deploy, vendor the front-end assets from a machine with
internet access - the server has none:

```
python scripts/fetch_vendor.py
```

## Running locally

### Without Entra ID (demo mode)

Lets you exercise dashboards, charts and exports before the app registration
is approved.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env       # set DEMO_MODE=true and any SECRET_KEY
python seed.py 30 250      # synthetic data - see warning below
python run.py              # http://127.0.0.1:5000
```

> **`seed.py` generates synthetic data for development only.** It is generated,
> not collected, and must never be presented as tenant reporting. Demo mode
> bypasses authentication entirely and must never be enabled outside a
> developer machine.

### Against the tenant

1. Complete both Entra ID app registrations (see below).
2. Populate `.env` with `DEMO_MODE=false`.
3. `python run.py`, then check **Health** for configuration problems.

Production runs behind a WSGI server and reverse proxy — the Flask development
server is not permitted outside development (ADR-0002).

```bash
waitress-serve --port=8080 --call m365insights.app:create_app
```

---

## Entra ID setup

Two registrations, per ADR-0004. **This is the critical path** — admin consent
is a governance conversation, not a ticket. Start it early.

**Registration 1 — portal sign-in (delegated)**
- Redirect URI: `{host}/auth/callback`
- Delegated permission: `User.Read` only
- Emit the `groups` claim in the ID token

**Registration 2 — data collection (application)**
- Application permissions (read-only, admin-consented): `Reports.Read.All`,
  `User.Read.All`, `Group.Read.All`, `Organization.Read.All`, and
  `CallRecords.Read.All` for Teams Voice call reporting (ADR-0009)
- Certificate credentials preferred over a client secret
- Used only by the collector; never by the portal session

Then set `VIEWER_GROUPS`, `ANALYST_GROUPS` and `ADMIN_GROUPS` to Entra ID group
object IDs. Role membership is governed in Entra ID, not in this application.

---

## Email distribution

Configured through `.env`:

```
SMTP_HOST=frontend.corpnet.ad.local
SMTP_PORT=25
SMTP_FROM=copilotmonitor@atkore.com
PORTAL_BASE_URL=http://your-host:8080
ALLOWED_RECIPIENT_DOMAINS=atkore.com
```

**Send on demand** — open any report and click **Email this report**. Enter one
or more addresses, pick CSV, Excel or PDF, and optionally add a short message.

**Schedule** — **Scheduled reports** in the nav (Analyst and above). Choose a
report, recipients, format, and a daily, weekly or monthly cadence with an hour
in the configured business time zone. Each subscription can be tested, paused,
resumed or deleted. Owners manage their own; administrators manage any.

The distribution job runs hourly and sends only what is due, so a subscription's
configured hour is honoured without a job per subscription. A subscription is
never sent twice in one day.

### Guardrails

Reporting data names individual employees, so delivery is constrained:

- **Domain restriction.** Recipients must be within `ALLOWED_RECIPIENT_DOMAINS`
  (default `atkore.com`). Everything else is rejected and logged.
- **Per-user detail is blocked from email** unless `ALLOW_DETAIL_EMAIL=true`.
  Only enable with Security and Compliance approval.
- **No privilege escalation.** A subscription cannot send at a higher role than
  its owner held when it was created.
- **Everything is logged** — report, period, format, recipient count, trigger,
  and who caused it — visible on the Scheduled reports page.
- **Failures notify the subscription owner**, not just the log.
- **Attachments over `MAX_ATTACHMENT_MB`** are refused with a message directing
  the sender to link delivery instead.

> **Deviation from ADR-0006, recorded deliberately.** ADR-0006 specifies
> recipients as Entra ID users or groups resolved at send time, so that
> authorization applies to delivery. Free-text addresses cannot be
> role-resolved, and the guardrails above substitute for that control. This
> should be ratified or overturned in a superseding ADR.

---

## Adding a module

The framework's whole purpose. A new report domain needs no platform changes:

1. Create `m365insights/modules/<domain>/`.
2. Declare a `CollectorDefinition` (what to collect — the platform owns how).
3. Declare `ReportDefinition`s with columns, KPIs and a minimum role.
4. Add `module.py` exporting `MODULE = ModuleDefinition(...)` with a `setup()`
   that registers collectors, reports and jobs.
5. Add a migration in `m365insights/migrations/`.

It is discovered and registered at startup. Do not add a second web framework,
charting library or export path — extend the shared ones (ADR-0002, ADR-0006).

---

## Testing

```bash
pip install -r requirements-dev.txt
pytest tests -q
```

Checks cover snapshot idempotency and restatement handling, collector parsing
and pseudonymization detection, aggregation, role enforcement, export validity,
scheduler overlap prevention and ordering, and email recipient validation,
distribution guardrails and cadence logic.

---

## Known limitations

These are deliberate Phase 1 positions from the ADRs, not oversights:

- **SQLite, single writer, single instance.** Migration triggers to Azure SQL
  are listed in ADR-0005. Portability rules are enforced from day one.
- **In-process scheduler.** Tied to the single-instance constraint above; must
  move to a designated instance or external trigger before scaling out
  (ADR-0006).
- **The Copilot usage endpoint is on `beta`.** Microsoft's Copilot reporting
  endpoints are still evolving. `collector.py` documents this; validate the
  endpoint against current Graph documentation before the first production run
  and move to `v1.0` when available. The Health page flags `beta` runs.
- **Recent periods are provisional.** Microsoft restates recent reporting
  periods, so the collector re-collects a trailing window and reports label
  affected periods (ADR-0003).
- **Email relies on an SMTP relay that accepts mail from the application host.**
  There is no queue or retry across restarts: a send that fails is logged and
  the owner notified, but it is not automatically retried. A durable outbound
  queue is a candidate for a future ADR.
- **Subscription recipients are free text**, not Entra ID groups - see the
  deviation note under Email distribution.

---

## Open items requiring decisions

Carried from the ADRs; none are blocked on code:

- **Hosting model** — determines whether managed identity replaces certificate
  credentials (ADR-0004) and whether the in-process scheduler remains viable
  (ADR-0006).
- **Retention periods** — need Security and Compliance sign-off before any
  per-user detail module goes live (ADR-0005).
- **Sending mailbox** for scheduled distribution (ADR-0006).
- **Role group ownership** — which Entra ID groups map to Viewer, Analyst and
  Administrator.

---

## Delivery plan

1. **Framework + Copilot Adoption** — this repository
2. Copilot Chat + Agent Usage modules
3. Scheduled distribution
4. Governance review before opening the gate to workload #4

Per ADR-0001, Teams, SharePoint, OneDrive, Exchange Online, Licensing and
Security reporting are *future* modules prioritized through the normal IT
governance process.
