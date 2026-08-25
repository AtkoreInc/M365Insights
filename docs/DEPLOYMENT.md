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
PORTAL_CLIENT_ID=<portal sign-in app>
PORTAL_CLIENT_SECRET=<portal sign-in secret>
COLLECTION_CLIENT_ID=<collection app>
COLLECTION_CERT_PATH=<certificate>   # or COLLECTION_CLIENT_SECRET for dev
REDIRECT_URI=https://<server>/apps/<slug>/auth/callback
PORTAL_BASE_URL=https://<server>/apps/<slug>
VIEWER_GROUPS=<entra group object ids>
ANALYST_GROUPS=<entra group object ids>
ADMIN_GROUPS=<entra group object ids>
SMTP_HOST=frontend.corpnet.ad.local
SMTP_FROM=copilotmonitor@atkore.com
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

### HTTPS for the OAuth redirect URI

**Entra ID rejects non-HTTPS redirect URIs** for anything other than
`http://localhost`. A portal published at `http://<server>:8080/apps/<slug>/`
therefore cannot complete sign-in.

The gateway must terminate TLS so the redirect URI can be registered as
`https://<server>/apps/<slug>/auth/callback`. Resolve this before registering
the portal sign-in app, or the registration will have to be redone.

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
