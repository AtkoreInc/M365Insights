# M365 Insights Portal

Read `HANDOFF.md` first (protocol and newest log entry), then `STATUS.md`.
Cursor works on this project too, at other times. Both tools work on `dev`,
never directly on `master`. `master` only receives a pull request from `dev`
once CI is green, `/code-review` has passed and a deploy has been verified (see
`HANDOFF.md`). At the end of a session, commit, push to `origin/dev`, and add a
log entry to `HANDOFF.md`.
