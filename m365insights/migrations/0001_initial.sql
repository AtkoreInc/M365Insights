-- ADR-0005: portable schema, explicit types, no SQLite-specific constructs.
-- Dates are ISO 8601 UTC strings. Measures are numeric types, never text.

CREATE TABLE collection_run (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    module              VARCHAR(64)  NOT NULL,
    dataset             VARCHAR(64)  NOT NULL,
    graph_endpoint      VARCHAR(512) NOT NULL,
    graph_version       VARCHAR(16)  NOT NULL,
    period              VARCHAR(16)  NULL,
    started_utc         VARCHAR(32)  NOT NULL,
    finished_utc        VARCHAR(32)  NULL,
    outcome             VARCHAR(16)  NOT NULL,
    row_count           INTEGER      NOT NULL DEFAULT 0,
    pseudonymized       INTEGER      NOT NULL DEFAULT 0,
    error_message       VARCHAR(2000) NULL
);

CREATE INDEX ix_collection_run_dataset ON collection_run (module, dataset, started_utc);

-- ADR-0003: reporting_period (what the data describes) and collected_utc
-- (when it was observed) are distinct and both retained, because Microsoft
-- restates recent periods.
CREATE TABLE copilot_user_activity (
    id                          INTEGER PRIMARY KEY AUTOINCREMENT,
    reporting_period            VARCHAR(10)  NOT NULL,
    collected_utc               VARCHAR(32)  NOT NULL,
    run_id                      INTEGER      NOT NULL,
    user_key                    VARCHAR(256) NOT NULL,
    display_name                VARCHAR(256) NULL,
    user_principal_name         VARCHAR(256) NULL,
    department                  VARCHAR(256) NULL,
    last_activity_date          VARCHAR(10)  NULL,
    teams_last_activity_date    VARCHAR(10)  NULL,
    word_last_activity_date     VARCHAR(10)  NULL,
    excel_last_activity_date    VARCHAR(10)  NULL,
    powerpoint_last_activity_date VARCHAR(10) NULL,
    outlook_last_activity_date  VARCHAR(10)  NULL,
    onenote_last_activity_date  VARCHAR(10)  NULL,
    loop_last_activity_date     VARCHAR(10)  NULL,
    is_licensed                 INTEGER      NOT NULL DEFAULT 0,
    is_active                   INTEGER      NOT NULL DEFAULT 0,
    CONSTRAINT uq_copilot_user_activity UNIQUE (reporting_period, user_key),
    CONSTRAINT fk_copilot_user_activity_run FOREIGN KEY (run_id) REFERENCES collection_run (id)
);

CREATE INDEX ix_copilot_user_activity_period ON copilot_user_activity (reporting_period);

-- Derived trend table. Reproducible from snapshots; never the system of record.
CREATE TABLE copilot_adoption_daily (
    reporting_period     VARCHAR(10) NOT NULL,
    licensed_users       INTEGER     NOT NULL DEFAULT 0,
    active_users         INTEGER     NOT NULL DEFAULT 0,
    adoption_rate        REAL        NOT NULL DEFAULT 0,
    teams_active         INTEGER     NOT NULL DEFAULT 0,
    word_active          INTEGER     NOT NULL DEFAULT 0,
    excel_active         INTEGER     NOT NULL DEFAULT 0,
    powerpoint_active    INTEGER     NOT NULL DEFAULT 0,
    outlook_active       INTEGER     NOT NULL DEFAULT 0,
    computed_utc         VARCHAR(32) NOT NULL,
    CONSTRAINT pk_copilot_adoption_daily PRIMARY KEY (reporting_period)
);

CREATE TABLE job_run (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    job_name       VARCHAR(128) NOT NULL,
    job_type       VARCHAR(32)  NOT NULL,
    started_utc    VARCHAR(32)  NOT NULL,
    finished_utc   VARCHAR(32)  NULL,
    outcome        VARCHAR(16)  NOT NULL,
    detail         VARCHAR(2000) NULL
);

CREATE INDEX ix_job_run_name ON job_run (job_name, started_utc);
