# Deployment — Windows Server via iVistaar

The portal is deployed as a Flask app behind iVistaar's gateway, served under a
path prefix rather than at the site root:

```
http://<server>:8080/apps/<slug>/
```

## Entrypoint

```
app:app
```

`app.py` at the project root exposes a module-level WSGI object named `app`.
Importing it does not bind a port — the development server is guarded under
`if __name__ == "__main__":` and never runs under iVistaar.

## Before the first deploy

### 1. Vendor the front-end assets

The server has no public internet access, so Bootstrap and Chart.js are served
from the app rather than a CDN. **Run this once from a machine with internet**
(your workstation), then include the downloaded files with the app:

```
python scripts/fetch_vendor.py
```

This populates `m365insights/static/vendor/`. Without it the portal still runs,
but pages render unstyled and charts do not appear. The Health page lists any
missing files.

### 2. Set environment variables

Secrets are read from the environment, never from code. Configure at minimum:

```
SECRET_KEY=<random value>
TENANT_ID=<Entra tenant id>
AUTH_MODE=open
OPEN_ACCESS_ROLE=ANALYST
COLLECTION_CLIENT_ID=<collection app>
COLLECTION_CERT_PATH=<certificate>   # or COLLECTION_CLIENT_SECRET for dev
PORTAL_BASE_URL=http://<server>:8080/apps/<slug>
COPILOT_REPORT_VERSION=v2
COPILOT_REPORT_PERIOD=D180
SMTP_HOST=frontend.corpnet.ad.local
SMTP_FROM=copilotmonitor@atkore.com
```

**Report version and period must be compatible.** The valid period sets are not
identical: v1 accepts `D30` but not `D28`, and v2 accepts `D28` but not `D30`.
`D180` is valid in both. A mismatched pair is corrected at startup with a warning
rather than failing collection, but the correction is logged — check the Health
page if the period is not what you configured.

`COPILOT_REPORT_PERIOD` sets the window Microsoft aggregates over. It does not
backfill history: the trend charts still accumulate one collection at a time.

`PORTAL_BASE_URL` must be the address users actually browse to, including the
path prefix. It is used for the link back to the portal in emailed reports; a
loopback address here produces dead links in every email.

If you switch to `AUTH_MODE=entra` once TLS is available, add instead:

```
PORTAL_CLIENT_ID=<portal sign-in app>
PORTAL_CLIENT_SECRET=<portal sign-in secret>
REDIRECT_URI=https://<server>/apps/<slug>/auth/callback
VIEWER_GROUPS=<entra group object ids>
ANALYST_GROUPS=<entra group object ids>
ADMIN_GROUPS=<entra group object ids>
```

`SESSION_COOKIE_SECURE` defaults to `false` so the session cookie works over
plain http. **Set it to `true` once the portal is served over https.**

`URL_PREFIX` is normally unnecessary — the prefix is detected from the
gateway's forwarded headers. Set it only if the gateway sends none.

## Prerequisites the network team must confirm

These are the two items most likely to block a first deploy.

### Outbound HTTPS to Microsoft

The portal's entire purpose is reading Microsoft Graph, which is an external
API call. The server must be permitted outbound HTTPS (443) to:

- `login.microsoftonline.com` — token acquisition
- `graph.microsoft.com` — reporting data

Without these the app starts and serves pages, but every collection run fails.
Failures appear on the Health page rather than silently.

### HTTPS for the OAuth redirect URI — only when `AUTH_MODE=entra`

**Entra ID rejects non-HTTPS redirect URIs** for anything other than
`http://localhost`. A portal published at `http://<server>:8080/apps/<slug>/`
therefore cannot complete sign-in.

This is why the portal ships with `AUTH_MODE=open` (ADR-0007): it removes the
TLS dependency from the critical path. **Open access has no sign-in and no user
identity — the portal must stay reachable only from the internal network.**

To restore Entra sign-in later, the gateway must terminate TLS so the redirect
URI can be registered as `https://<server>/apps/<slug>/auth/callback`. Then set
`AUTH_MODE=entra`, populate the role groups, and set `SESSION_COOKIE_SECURE=true`.

## Access model

| `AUTH_MODE` | Sign-in | Role source |
|---|---|---|
| `open` (default) | None | `OPEN_ACCESS_ROLE` for everyone |
| `entra` | Entra ID, needs https | Entra ID group membership |

Under open access every route keeps its role check — the mode grants one role,
it does not disable authorization. `OPEN_ACCESS_ROLE=VIEWER` restricts visitors
to aggregate reporting but **also removes the ability to schedule reports**,
which requires `ANALYST`.

Changing `OPEN_ACCESS_ROLE` takes effect at startup, so redeploy or restart the
app after changing it.

## Deploy

1. Connect the app folder in iVistaar.
2. Set the entrypoint to `app:app`.
3. Deploy. iVistaar creates the virtualenv, installs `requirements.txt`, and
   starts the app under Waitress.

The root path answers `200` with a sign-in landing page, so the post-deploy
health check succeeds whether or not a user is authenticated.

## Behaviour under the prefix

- All links use Flask's `url_for()`; no absolute paths are hardcoded, so every
  URL stays under `/apps/<slug>/`.
- `PrefixMiddleware` (`m365insights/platform/wsgi.py`) reads
  `X-Forwarded-Prefix` / `SCRIPT_NAME` and rewrites the request so generated
  URLs carry the prefix. It also honours `X-Forwarded-Proto` and
  `X-Forwarded-Host`.
- Static assets are served through `url_for('static', ...)`, so they resolve
  under the prefix too.

## Runtime notes

- **Python 3.11–3.12.** Every dependency ships a prebuilt wheel; nothing
  requires a compiler or Visual Studio Build Tools.
- **Logs go to stdout/stderr**, never to a fixed file. This avoids the file
  handle that causes `WinError 32` on redeploy.
- **The database lives inside the app folder** (`data/m365insights.db` by
  default), resolved relative to the app root rather than the working
  directory. Set `DATABASE_PATH` to an absolute path to place it elsewhere.
- **SQLite connections are opened and closed per operation**, so no handle is
  held open across a redeploy.
- **The scheduler runs in-process** as a daemon thread, consistent with the
  single-instance posture in ADR-0005. If the app is ever scaled to multiple
  instances, the scheduler must move to one designated instance or an external
  trigger.

## Redeploy

Redeploy restarts the scheduled task. Schema migrations apply automatically at
startup and are idempotent, so no manual database step is needed.

## Branding

The Atkore master brand logo is at `m365insights/static/img/atkore-logo.png`
(single colour, `#47AA42`, transparent background). It is served locally like the
other front-end assets, so it works without internet access.

Because the mark is a single flat green on transparency, a green header would
render it invisible. The header is therefore white with a green rule beneath it,
and green is used for emphasis, buttons, charts and table headers rather than as
a large background field. The palette is defined once as CSS custom properties at
the top of `m365insights/static/css/portal.css` — change `--atk-green` there and
every surface follows.

To replace the logo, overwrite that file with an image of a similar aspect ratio
(the original is 1051x260). No template change is needed.

## Managing subscriptions

Under open access (ADR-0007) every visitor presents as the same principal, so
owner-based restriction cannot distinguish anyone. Subscriptions are therefore
shared: any Analyst may pause, delete or test-send any of them. When
`AUTH_MODE=entra` the original rule returns - owners manage their own, and
administrators manage all.

A subscription created under `DEMO_MODE` is owned by `demo@localhost`, an
identity nobody can present once deployed. Those are manageable from the portal
under open access, and from the command line in any mode:

```
python scripts/manage_subscriptions.py list
python scripts/manage_subscriptions.py delete <id>
python scripts/manage_subscriptions.py delete-orphans
```

### Front-end assets and the bundled stylesheet

`static/css/portal-base.css` ships with the app and implements the Bootstrap
subset the templates use. Pages are therefore styled on a fresh extract, before
`scripts/fetch_vendor.py` has ever been run — the previous failure mode, where a
new deployment folder rendered as unstyled HTML, no longer occurs.

It loads *before* `vendor/bootstrap.min.css`, so when the real Bootstrap is
present it takes precedence and the bundled file becomes a no-op.

**Charts still require `vendor/chart.umd.min.js`.** There is no CSS substitute
for Chart.js, so run this once per environment from a machine with internet
access and keep the downloaded files with the app:

```
python scripts/fetch_vendor.py
```

## Mailbox Health module

Reports Exchange Online mailbox size against quota, to catch mailboxes before
they stop accepting mail.

It uses `reports/getMailboxUsageDetail`, covered by the **same
`Reports.Read.All`** the collection identity already holds for Copilot adoption.
Adding the module requires no new admin consent (ADR-0004).

Two reports, both Analyst and above because they are per-user detail:

| Report | Purpose |
|---|---|
| Top Mailbox Utilisation | The 10 fullest mailboxes, plus counts at risk |
| Mailboxes At Risk | Every mailbox at or above 90%, the full worklist |

Sizes are stored as bytes exactly as Graph reports them; gigabytes and
percentages are derived at read time. Capacity is `Prohibit Send/Receive Quota`,
falling back to `Prohibit Send` then `Issue Warning` when a tenant leaves the
higher values unset. A mailbox with no usable quota shows a blank percentage and
sorts last — it is never assumed to be 0% or 100%.

`MAILBOX_REPORT_PERIOD` defaults to `D7`. Mailbox size is a point-in-time
measure rather than an activity count, so a longer window returns the same
current figure per user.

## Leadership module (adoption by executive leader)

Rolls Copilot adoption up the executive leadership hierarchy that is synced from
Active Directory into Entra ID as a directory extension.

### Hierarchy source

By default the hierarchy comes from the per-leader dynamic groups:

    <Leader Name> - Full Team Employees Only

These are authoritative and self-updating, and the structure is **derived from
set containment** rather than matching names: each group holds a leader's entire
downstream org, so if Dulfer's team is a strict subset of Stampfel's, Stampfel
is above Dulfer. A person's immediate leader is the leader of the smallest team
containing them.

That removes three problems the directory attribute had — display-name
ambiguity, service and room accounts, and stale values — because the group
membership defines the population.

Confirm the portal can see the groups before the first collection:

```
python scripts/discover_leader_groups.py
```

It lists each matching group, its member count, whether it is dynamic, and the
leader name parsed from it. If the naming convention differs, set
`ORG_GROUP_SUFFIX` and `ORG_GROUP_PATTERN`.

**Leader name matching.** The group name and the account rarely agree exactly —
a group called `Matt Kline - Full Team Employees Only` belongs to an account
named `Kline, Matthew`. Name parts are compared with a prefix rule, which
handles both the `Last, First` ordering and a shortened first name. A surname
must still match exactly, so a wrong person is never picked. For names no rule
can bridge (Bill/William, Bob/Robert), map them explicitly:

```
ORG_LEADER_ALIASES=Bill Waltz=wwaltz@atkore.com,Bob Smith=rsmith@atkore.com
```

Anything unmatched is reported in **Leadership Data Quality** rather than
guessed at.

### Setup

Requires, as application permissions on the collection app, admin-consented
(ADR-0004):

- **`Group.Read.All`** — the leadership groups and their membership
- **`User.Read.All`** — member properties

Both are new beyond `Reports.Read.All`.

### Reports

| Panel | Minimum role |
|---|---|
| Copilot Adoption by Executive Leader | Viewer |
| Leadership Data Quality | Analyst |

Both panels drill down. Selecting a **leader** opens that leader's people with
Copilot licence and activity status; selecting a **data quality state** opens
the people behind it, so the underlying records can be corrected.

The drill-down targets are deliberately **not listed as panels** — they are
empty until something is selected, which reads as a broken report.

Team Detail shows state only — no prompt volumes and no ranking — so it
supports "who could we help adopt this" rather than comparing named
individuals' productivity.

### Groups, renames and exclusions

Groups are discovered by **containing** `ORG_GROUP_MARKER` (default
`Full Team Employees Only`), not by an exact name, so a group that is added,
removed or renamed is picked up on the next collection without a code change.
The leader is taken from immediately before the marker phrase, so a group
renamed with a prefix still resolves correctly.

`ORG_EXCLUDE_PEOPLE` omits people from leadership reporting entirely, by name
or UPN, comma separated. It is set to the top of the organisation, whose team
is the whole company and whose row adds nothing to a per-leader comparison. A
name written either way round matches, so `Bill Waltz` finds `Waltz, Bill`.

### Scope of what is shown

The rollup is aggregate: counts and rates per leader. The drill-down adds named
people with licence and activity **state**, deliberately without prompt volumes
or any ranking, so it answers "who could we help adopt Copilot" rather than
comparing individuals' output.

Two protections remain on the aggregate view:

- Groups below `ORG_MIN_GROUP_SIZE` (default 5) are suppressed. A leader with
  two reports would otherwise disclose individual behaviour by arithmetic.
- The reported population is the leadership groups' membership, so these totals
  are smaller than the tenant-wide adoption report, which counts every licensed
  user. That difference is expected, not a discrepancy.

### Which accounts are reported

The reported population is the membership of the leadership groups. That is the
whole rule — no heuristics are needed. Service accounts, shared mailboxes, room
and phone accounts and people without a mailbox are simply not members, so they
never appear.

One consequence worth knowing before anyone compares reports: these totals are
**smaller than the tenant-wide Copilot Adoption figures**, which count every
licensed user regardless of group membership. That difference is expected.


## Local development copy

The working copy lives at `C:\M365 Insights`. The folder name contains a space,
so quote the path in any scheduled task, shortcut or script that refers to it.

A virtual environment belongs to its folder and is deliberately excluded from
the deploy copy (`/XD .venv`), so a new or moved location needs its own:

```
cd "C:\M365 Insights"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
python run.py
```

Confirm `Get-Command python` resolves inside `.venv` before installing —
a prompt showing `(.venv)` can persist after the folder it refers to has gone,
and the packages then land in the global interpreter instead.

**If the app folder is moved,** check that the Microsoft Defender attack surface
reduction exclusion still covers the new path. It is pinned to an exact
location, not inherited.


## Teams Voice module

Finds call queues that will not be answered: queues with no agents, queues
whose agents have all left, departed users still assigned, single-agent queues
and queues with no resource account. See ADR-0008 for why this uses an export
file rather than Graph.

### How the data gets in

1. **Export** - `scripts\export_call_queues.ps1` reads every queue with Teams
   PowerShell (`Get-CsCallQueue`, paged past the default 100) and writes
   `CALL_QUEUE_EXPORT_PATH`.
2. **Collect** - the daily `teams_voice.collect` job reads the file and checks
   every member against Entra ID: Active, Disabled, Deleted or Unknown. Status
   is re-checked daily, so someone disabled after the export is still caught.
   Until the first export exists, the job skips without logging a failure.

### Running the export (weekly, by hand)

In PowerShell 7 (`pwsh`) with the MicrosoftTeams module, as a Teams
administrator:

```
cd "C:\M365 Insights"
.\scripts\export_call_queues.ps1
.\.venv\Scripts\python.exe scripts\collect_now.py teams_voice
```

The second line is optional - the daily job picks the file up anyway.

**The export and the live app must agree on the file.** Set
`CALL_QUEUE_EXPORT_PATH` to the same absolute path (for example
`D:\M365InsightsData\call_queues.json`) in the `.env` of both the copy you run
the script from and the live iVistaar app.

### Running it unattended (later)

`-Auth Secret` (or `-Auth Certificate`) signs in as the collection app so the
export can be a scheduled task. It needs, in addition to the current
permissions:

- `Organization.Read.All` application permission (already granted), and
- a Microsoft Entra directory role on the app's service principal (Teams
  Administrator, or Teams Communications Administrator). Teams PowerShell
  authorises from the role; without it the export connects and returns no
  queues.

Run it under PowerShell 7. Windows PowerShell 5.1 fails app sign-in with
`Could not load file or assembly Microsoft.IdentityModel.JsonWebTokens`.

### Reports

| Report | Shows |
|---|---|
| Call Queue Health | One row per issue type, what to do, and how many queues / people. Select an issue to see them. |
| Call Queues | Every queue: health, routing, agents (assigned / working / departed), how agents are assigned, resource account, number, overflow and timeout. Select a queue for its members. |

"Departed" means the account is disabled or deleted. "Working" means an
active account that has not opted out of the queue. A departed person assigned
through a group is flagged with "remove from the assigned group" - removing
them from the queue directly would not stick.

Schedule **Call Queue Health** weekly from Subscriptions to email the list.

### Usage, licences, numbers, queue volume and call quality (v29, ADR-0009)

**One new permission:** grant the collection app the Microsoft Graph
**application** permission `CallRecords.Read.All` and admin-consent it. The
app's Teams Administrator directory role does not stand in for it: call
records and PSTN logs are served only to apps holding the Graph permission.
`Reports.Read.All`, `User.Read.All` and `Organization.Read.All` are already
held. Until it is granted, the call reports say so and everything else in the
module keeps working.

**After granting it, load history once** (from the live app folder):

```
.\venv\Scripts\python.exe scripts\backfill_teams_voice.py
```

90 days of PSTN calls and the last 30 days of call records (all Microsoft
keeps). Call records cost one Graph request per call, so a busy day takes a
few minutes; progress is printed per day. Safe to re-run.

**Re-run the call queue export** (`export_call_queues.ps1`, v29 or later) so it
includes phone numbers (`Get-CsPhoneNumberAssignment`). The collection app's
Teams Administrator role covers it.

Daily, `teams_voice.collect` then re-reads the last 3 days of PSTN calls and
the last day of call records (Microsoft publishes them late), prunes call
detail past its retention (400 days; quality 180 days) and re-checks licences.

| Report | Shows | Role |
|---|---|---|
| PSTN Usage by Site | Calls, minutes, international minutes and charges per office, last 30 days. Select a site for its users. | Viewer |
| PSTN Usage by User | The same per person. | Analyst |
| Unused Teams Phone Licences | Licensed users with no PSTN calls in 90 days, and disabled accounts still licensed. | Analyst |
| Phone Numbers | Unassigned numbers, numbers held by leavers, numbers not used in 90 days. | Viewer |
| Call Quality by Site / Network / Device | Poor audio rate and main causes. Select a row for the poor calls (Analyst). | Viewer |
| Call Queue Volume | Offered, answered, not answered, answer rate and wait per queue. Select a queue for its calls (Analyst). | Viewer |

**Site** is the user's *Office location* in Entra ID. People with none are
grouped under "(No office set)" - that row is also a data quality list.

**Poor audio** uses Microsoft's Call Quality Dashboard thresholds: jitter over
30 ms, packet loss over 10%, round trip over 500 ms, over 7% of audio
concealed, or degradation over 1.0, measured on what each person heard.

**Queue answered / not answered** is derived from call records: a call is
answered when a person other than the caller connected with audio. Check a few
days against the Teams admin center queue analytics after go-live; see
ADR-0009.
