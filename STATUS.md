# M365 Insights Portal — Status

Updated 2026-12-02. The running log is `PROGRESS.md`. Decisions are `docs/adr/` ADR-0001 through ADR-0009.

## Now

- Repo `github.com/AtkoreInc/M365Insights`. Both Cursor and Claude Code work on branch `dev`, never directly on `master`; `master` changes only through a pull request that meets the merge gate in `HANDOFF.md` (CI green, `/code-review`, verified deploy, owner approval). Open PR: dev -> master (dependency bump). Teams Voice landed in `d00965f`; the handoff docs are `8ebec88`. 
- Working copy: `C:\Cursor Projects\m365-insights-portal`. `C:\M365 Insights` is not on this machine.
- Build **v29**. Open access, no sign-in; visitors are Analyst (ADR-0007). Collection is a separate app-only Graph identity, still on a client secret.
- Graph application permissions: `Reports.Read.All`, `User.Read.All`, `Group.Read.All`, `Organization.Read.All`, `CallRecords.Read.All` (last one granted 2026-11-05).
- Modules: Copilot Adoption, Leadership, Mailbox Health, Teams Voice. Copilot report shape is v2, `D180`.
- Production URL: `http://ushars19mog1:8080/apps/m365insights/`. Database: `D:\M365InsightsData\m365insights.db` (absolute `DATABASE_PATH`). Call-queue file: `D:\M365InsightsData\call_queues.json`. Backups: `D:\M365InsightsBackup`. iVistaar source: `D:\Projects\CoPilotInsights`.

## Recent change

`d00965f` (2026-12-02), “Add Teams Voice module, call-queue health, and deploy scripts”, is on `master`. 27 files, +4410 / −243. It had been on `teams-voice-module`; that branch is gone.

- New `m365insights/modules/teams_voice/`: queue health, PSTN usage, unused Teams Phone licences, phone numbers, queue volume, call quality. Migrations `0009_call_queue_health.sql` and `0010_teams_voice_usage_quality.sql`.
- ADR-0008 (call queues are not in Graph; PowerShell export) and ADR-0009 (call records and PSTN logs). Answered vs not answered is derived, not taken from Teams admin-center analytics.
- Scripts: `export_call_queues.ps1`, `backfill_teams_voice.py`, `deploy_production.ps1`. Deploy script backs up the database, refuses a size mismatch, and does not copy `.env`.
- Platform: collectors with nothing to collect are skipped; fetchers that take a second argument receive the period; the report period badge shows the collection window.
- Removed unused `m365insights/modules/leadership/collector.py` (collector lives in `groups.py`).

v29 is committed. `PROGRESS.md` still lists deploying it, and the one-time voice backfill, as not done.

## Still open

- Deploy v29 from `master`, then run `scripts/backfill_teams_voice.py` once from the live app folder and re-run `export_call_queues.ps1` so phone numbers are in the export.
- Check queue answered / not answered against Teams admin center for a few days (ADR-0009 decision 7).
- Review “(No office set)” in site reports (Entra Office location missing).
- Move the collection identity to a certificate (ADR-0004).
- Internal-CA TLS at the gateway, then `AUTH_MODE=entra` and `SESSION_COOKIE_SECURE=true`.
- Confirm leadership accepts the open-access risk in ADR-0007. Delete the unused portal sign-in app registration after that.
- Confirm mailbox collection has run and the utilisation report shows tenant data.
- Schedule the call-queue export weekly. Unattended `-Auth Secret` still needs a Teams admin role on the collection service principal and PowerShell 7 on the server.
- `executiveLeader` org-hierarchy rollup is undecided (2026-08-27 note in `PROGRESS.md`).

## Do not

- Do not put the database back under a folder iVistaar manages. A deploy wiped history when `DATABASE_PATH` was relative (2026-11-04).
- Do not ship `.env` in a deploy package, and do not enable `DEMO_MODE` off a developer machine.
