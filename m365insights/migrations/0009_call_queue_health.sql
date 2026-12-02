-- Teams call queue health (ADR-0008).
--
-- Additive only: two new tables. Nothing here alters or drops an existing
-- table, so Copilot history, mailbox snapshots, leadership data and report
-- subscriptions are untouched.
--
-- New names (cq_queue / cq_agent) rather than the call_queue tables from the
-- parked v9-v12 builds. A database that ran one of those builds may still hold
-- them; IF NOT EXISTS and distinct names mean this script cannot collide with
-- them, and the old tables are simply left unused.
--
-- Rows are keyed by the date of the PowerShell export they came from, so each
-- weekly export becomes its own period and history accumulates.

CREATE TABLE IF NOT EXISTS cq_queue (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period     VARCHAR(10)   NOT NULL,
    collected_utc        VARCHAR(32)   NOT NULL,
    run_id               INTEGER       NOT NULL,
    export_utc           VARCHAR(32)   NULL,
    queue_id             VARCHAR(128)  NOT NULL,
    name                 VARCHAR(256)  NULL,
    queue_type           VARCHAR(32)   NULL,
    routing_method       VARCHAR(64)   NULL,
    agent_alert_time     INTEGER       NULL,
    overflow_threshold   INTEGER       NULL,
    overflow_action      VARCHAR(64)   NULL,
    overflow_target      VARCHAR(256)  NULL,
    timeout_threshold    INTEGER       NULL,
    timeout_action       VARCHAR(64)   NULL,
    timeout_target       VARCHAR(256)  NULL,
    resource_accounts    VARCHAR(1024) NULL,
    phone_numbers        VARCHAR(512)  NULL,
    resource_count       INTEGER       NOT NULL DEFAULT 0,
    CONSTRAINT uq_cq_queue UNIQUE (reporting_period, queue_id)
);

CREATE INDEX IF NOT EXISTS ix_cq_queue_period ON cq_queue (reporting_period);

-- One row per queue member. kind is User, Group (a distribution list or
-- Microsoft 365 group assigned to the queue) or Channel (a Teams channel).
-- status is the directory state when the portal checked it: Active, Disabled,
-- Deleted or Unknown - not the state at export time, so a person disabled
-- after the export still shows as departed.
CREATE TABLE IF NOT EXISTS cq_agent (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period     VARCHAR(10)   NOT NULL,
    collected_utc        VARCHAR(32)   NOT NULL,
    run_id               INTEGER       NOT NULL,
    queue_id             VARCHAR(128)  NOT NULL,
    queue_name           VARCHAR(256)  NULL,
    object_id            VARCHAR(128)  NOT NULL,
    kind                 VARCHAR(16)   NOT NULL,
    assigned_via         VARCHAR(16)   NULL,
    opt_in               INTEGER       NULL,
    display_name         VARCHAR(256)  NULL,
    user_principal_name  VARCHAR(256)  NULL,
    job_title            VARCHAR(256)  NULL,
    department           VARCHAR(256)  NULL,
    status               VARCHAR(16)   NOT NULL,
    status_detail        VARCHAR(512)  NULL
);

CREATE INDEX IF NOT EXISTS ix_cq_agent_period ON cq_agent (reporting_period, queue_id);
