-- Executive leadership hierarchy, synced from Active Directory to Entra ID and
-- read from Microsoft Graph as a directory extension.
--
-- Additive only: one new table. Nothing here alters or drops an existing table,
-- so Copilot trend history, mailbox snapshots and report subscriptions are
-- untouched. Migrations are recorded in schema_migration and only unapplied
-- scripts run, so this is safe to ship to a live database.
--
-- The source attribute holds a DISPLAY NAME ("Dulfer, David"), not a UPN or an
-- object id. The collector resolves that name to a UPN so the hierarchy can be
-- walked by a stable key; both the raw name and the resolved key are stored, so
-- a name that fails to resolve is reportable rather than silently dropping an
-- entire branch of the org.

CREATE TABLE org_user (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period            VARCHAR(10)  NOT NULL,
    collected_utc               VARCHAR(32)  NOT NULL,
    run_id                      INTEGER      NOT NULL,
    -- Lowercased UPN. Matches copilot_user_activity.user_key, which is how the
    -- rollup joins usage to the hierarchy.
    user_key                    VARCHAR(256) NOT NULL,
    object_id                   VARCHAR(128) NULL,
    display_name                VARCHAR(256) NULL,
    user_principal_name         VARCHAR(256) NULL,
    department                  VARCHAR(256) NULL,
    job_title                   VARCHAR(256) NULL,
    account_enabled             INTEGER      NULL,
    -- The raw attribute value, exactly as it arrives from the directory.
    leader_name                 VARCHAR(256) NULL,
    -- The resolved leader, lowercased UPN. NULL when the display name did not
    -- match exactly one enabled member account.
    leader_key                  VARCHAR(256) NULL,
    -- Why a leader did not resolve: 'ok', 'no_value', 'not_found', 'ambiguous'.
    -- Kept so the reports can distinguish "no leader recorded" from "leader
    -- recorded but unmatchable", which are different data quality problems.
    leader_resolution           VARCHAR(16)  NOT NULL DEFAULT 'no_value',
    CONSTRAINT uq_org_user UNIQUE (reporting_period, user_key),
    CONSTRAINT fk_org_user_run FOREIGN KEY (run_id) REFERENCES collection_run (id)
);

CREATE INDEX ix_org_user_period ON org_user (reporting_period);
CREATE INDEX ix_org_user_leader ON org_user (reporting_period, leader_key);
