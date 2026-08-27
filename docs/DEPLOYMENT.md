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
