-- Teams Voice: PSTN usage, Teams Phone licences, phone numbers, call queue
-- volume and call quality (ADR-0009).
--
-- Additive only: five new tables and one new nullable column on cq_queue.
-- Nothing existing is altered in a way that touches its data, so Copilot
-- history, mailbox snapshots, leadership data, call queue health and report
-- subscriptions are untouched.
--
-- Day-keyed tables (vc_pstn_call, vc_queue_call, vc_leg) use the UTC date of
-- the call as reporting_period, so each day is its own period and a re-look
-- replaces that day rather than appending duplicates (ADR-0003).

-- Resource account object ids, so call records can be matched to the queue
-- whose resource account took the call. NULL until the next collection reads
-- the export again.
ALTER TABLE cq_queue ADD COLUMN resource_account_ids VARCHAR(2048) NULL;

-- Users holding Teams Phone or a calling plan, as of the collection date.
CREATE TABLE IF NOT EXISTS vc_user (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period     VARCHAR(10)   NOT NULL,
    collected_utc        VARCHAR(32)   NOT NULL,
    run_id               INTEGER       NOT NULL,
    user_id              VARCHAR(128)  NOT NULL,
    user_principal_name  VARCHAR(256)  NULL,
    display_name         VARCHAR(256)  NULL,
    account_enabled      INTEGER       NULL,
    department           VARCHAR(256)  NULL,
    office_location      VARCHAR(256)  NULL,
    usage_location       VARCHAR(8)    NULL,
    teams_phone          INTEGER       NOT NULL DEFAULT 0,
    calling_plan         VARCHAR(256)  NULL,
    comms_credits        INTEGER       NOT NULL DEFAULT 0,
    teams_call_count     INTEGER       NULL,
    teams_last_activity  VARCHAR(10)   NULL,
    CONSTRAINT uq_vc_user UNIQUE (reporting_period, user_id)
);
CREATE INDEX IF NOT EXISTS ix_vc_user_period ON vc_user (reporting_period);

-- One row per PSTN call: Microsoft Calling Plan / Operator Connect
-- (getPstnCalls) and Direct Routing (getDirectRoutingCalls).
CREATE TABLE IF NOT EXISTS vc_pstn_call (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period     VARCHAR(10)   NOT NULL,
    collected_utc        VARCHAR(32)   NOT NULL,
    run_id               INTEGER       NOT NULL,
    call_id              VARCHAR(128)  NOT NULL,
    source               VARCHAR(32)   NOT NULL,
    user_id              VARCHAR(128)  NULL,
    user_principal_name  VARCHAR(256)  NULL,
    display_name         VARCHAR(256)  NULL,
    office_location      VARCHAR(256)  NULL,
    department           VARCHAR(256)  NULL,
    start_utc            VARCHAR(32)   NULL,
    duration_seconds     INTEGER       NULL,
    call_type            VARCHAR(64)   NULL,
    direction            VARCHAR(16)   NULL,
    international        INTEGER       NULL,
    caller_number        VARCHAR(64)   NULL,
    callee_number        VARCHAR(64)   NULL,
    destination          VARCHAR(256)  NULL,
    charge               REAL          NULL,
    currency             VARCHAR(8)    NULL,
    successful           INTEGER       NULL,
    final_sip_code       INTEGER       NULL
);
CREATE INDEX IF NOT EXISTS ix_vc_pstn_period ON vc_pstn_call (reporting_period);
CREATE INDEX IF NOT EXISTS ix_vc_pstn_user ON vc_pstn_call (user_id);

-- Teams phone numbers, from the PowerShell export (Get-CsPhoneNumberAssignment).
-- status is the directory state of the assigned user when the portal checked.
CREATE TABLE IF NOT EXISTS vc_number (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period     VARCHAR(10)   NOT NULL,
    collected_utc        VARCHAR(32)   NOT NULL,
    run_id               INTEGER       NOT NULL,
    number               VARCHAR(64)   NOT NULL,
    number_type          VARCHAR(32)   NULL,
    activation_state     VARCHAR(32)   NULL,
    assignment_status    VARCHAR(64)   NULL,
    capability           VARCHAR(256)  NULL,
    city                 VARCHAR(128)  NULL,
    country              VARCHAR(8)    NULL,
    assigned_to_id       VARCHAR(128)  NULL,
    assigned_to_kind     VARCHAR(32)   NULL,
    display_name         VARCHAR(256)  NULL,
    user_principal_name  VARCHAR(256)  NULL,
    status               VARCHAR(16)   NULL,
    status_detail        VARCHAR(512)  NULL,
    CONSTRAINT uq_vc_number UNIQUE (reporting_period, number)
);
CREATE INDEX IF NOT EXISTS ix_vc_number_period ON vc_number (reporting_period);

-- Calls that reached a call queue's resource account, from call records.
CREATE TABLE IF NOT EXISTS vc_queue_call (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period     VARCHAR(10)   NOT NULL,
    collected_utc        VARCHAR(32)   NOT NULL,
    run_id               INTEGER       NOT NULL,
    call_id              VARCHAR(128)  NOT NULL,
    queue_id             VARCHAR(128)  NOT NULL,
    queue_name           VARCHAR(256)  NULL,
    start_utc            VARCHAR(32)   NULL,
    end_utc              VARCHAR(32)   NULL,
    caller               VARCHAR(256)  NULL,
    answered             INTEGER       NOT NULL DEFAULT 0,
    answered_by          VARCHAR(256)  NULL,
    wait_seconds         INTEGER       NULL,
    talk_seconds         INTEGER       NULL,
    duration_seconds     INTEGER       NULL
);
CREATE INDEX IF NOT EXISTS ix_vc_queue_call_period ON vc_queue_call (reporting_period, queue_id);

-- One row per user per audio leg of a call, with what that user heard and the
-- network and device they used. poor = 1 when any Microsoft Call Quality
-- Dashboard poor-audio threshold was crossed.
CREATE TABLE IF NOT EXISTS vc_leg (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period     VARCHAR(10)   NOT NULL,
    collected_utc        VARCHAR(32)   NOT NULL,
    run_id               INTEGER       NOT NULL,
    call_id              VARCHAR(128)  NOT NULL,
    leg_id               VARCHAR(256)  NOT NULL,
    call_type            VARCHAR(32)   NULL,
    start_utc            VARCHAR(32)   NULL,
    user_id              VARCHAR(128)  NULL,
    user_principal_name  VARCHAR(256)  NULL,
    display_name         VARCHAR(256)  NULL,
    office_location      VARCHAR(256)  NULL,
    platform             VARCHAR(64)   NULL,
    product              VARCHAR(64)   NULL,
    network_type         VARCHAR(32)   NULL,
    wifi_band            VARCHAR(32)   NULL,
    wifi_signal          INTEGER       NULL,
    subnet               VARCHAR(64)   NULL,
    capture_device       VARCHAR(256)  NULL,
    render_device        VARCHAR(256)  NULL,
    jitter_ms            REAL          NULL,
    packet_loss_pct      REAL          NULL,
    round_trip_ms        REAL          NULL,
    concealed_pct        REAL          NULL,
    degradation          REAL          NULL,
    poor                 INTEGER       NOT NULL DEFAULT 0,
    poor_reasons         VARCHAR(256)  NULL
);
CREATE INDEX IF NOT EXISTS ix_vc_leg_period ON vc_leg (reporting_period);
