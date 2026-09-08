-- Leadership reporting keyed by group membership.
--
-- Additive only: one new table, nothing altered or dropped. Copilot trend
-- history, mailbox snapshots and report subscriptions are untouched.
--
-- Replaces the one-row-per-person shape of org_user. The groups are maintained
-- so that each one already contains exactly the people to report under that
-- leader, so a person appears once per group they belong to and the portal does
-- no recursion of its own. org_user is left in place but no longer written.

CREATE TABLE org_group_member (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period            VARCHAR(10)  NOT NULL,
    collected_utc               VARCHAR(32)  NOT NULL,
    run_id                      INTEGER      NOT NULL,
    -- The leader whose group this membership belongs to.
    leader_name                 VARCHAR(256) NOT NULL,
    leader_key                  VARCHAR(256) NULL,
    leader_job_title            VARCHAR(256) NULL,
    user_key                    VARCHAR(256) NOT NULL,
    object_id                   VARCHAR(128) NULL,
    display_name                VARCHAR(256) NULL,
    user_principal_name         VARCHAR(256) NULL,
    department                  VARCHAR(256) NULL,
    job_title                   VARCHAR(256) NULL,
    account_enabled             INTEGER      NULL,
    CONSTRAINT uq_org_group_member UNIQUE (reporting_period, leader_name, user_key),
    CONSTRAINT fk_org_group_member_run FOREIGN KEY (run_id) REFERENCES collection_run (id)
);

CREATE INDEX ix_org_group_member_period ON org_group_member (reporting_period);
CREATE INDEX ix_org_group_member_leader ON org_group_member (reporting_period, leader_name);
