-- Mailbox utilisation (ADR-0003 snapshot, ADR-0005 storage rules).
--
-- Sizes are stored as bytes exactly as Graph reports them. Gigabytes and
-- percentages are derived at read time rather than stored, so a change to the
-- GB convention or the quota basis never requires a re-collection.
--
-- Three quotas are retained because they mean different things operationally:
--   warning        - the user is nagged
--   prohibit_send  - the user can no longer send
--   prohibit_send_receive - the mailbox stops accepting mail entirely
-- The reports use prohibit_send_receive as the capacity denominator, falling
-- back down the list when a tenant leaves the higher ones unset.

CREATE TABLE mailbox_usage (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period            VARCHAR(10)  NOT NULL,
    collected_utc               VARCHAR(32)  NOT NULL,
    run_id                      INTEGER      NOT NULL,
    user_key                    VARCHAR(256) NOT NULL,
    display_name                VARCHAR(256) NULL,
    user_principal_name         VARCHAR(256) NULL,
    is_deleted                  INTEGER      NOT NULL DEFAULT 0,
    created_date                VARCHAR(10)  NULL,
    last_activity_date          VARCHAR(10)  NULL,
    item_count                  INTEGER      NULL,
    storage_used_bytes          INTEGER      NULL,
    warning_quota_bytes         INTEGER      NULL,
    prohibit_send_quota_bytes   INTEGER      NULL,
    prohibit_send_receive_quota_bytes INTEGER NULL,
    deleted_item_count          INTEGER      NULL,
    deleted_item_size_bytes     INTEGER      NULL,
    has_archive                 INTEGER      NULL,
    report_period               VARCHAR(8)   NULL,
    report_refresh_date         VARCHAR(10)  NULL,
    CONSTRAINT uq_mailbox_usage UNIQUE (reporting_period, user_key),
    CONSTRAINT fk_mailbox_usage_run FOREIGN KEY (run_id) REFERENCES collection_run (id)
);

CREATE INDEX ix_mailbox_usage_period ON mailbox_usage (reporting_period);
