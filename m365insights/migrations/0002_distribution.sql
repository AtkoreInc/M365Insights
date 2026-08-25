-- ADR-0006: scheduled distribution. Subscriptions are owned; every send is logged.

CREATE TABLE report_subscription (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    report_name         VARCHAR(128) NOT NULL,
    recipients          VARCHAR(2000) NOT NULL,
    export_format       VARCHAR(8)   NOT NULL,
    delivery_mode       VARCHAR(16)  NOT NULL DEFAULT 'attachment',
    cadence             VARCHAR(16)  NOT NULL,
    hour_local          INTEGER      NOT NULL DEFAULT 7,
    day_of_week         INTEGER      NULL,
    day_of_month        INTEGER      NULL,
    -- ADR-0006: every subscription has a named owner responsible for its
    -- continued relevance. Ownerless subscriptions are removal candidates.
    owner_email         VARCHAR(256) NOT NULL,
    owner_name          VARCHAR(256) NULL,
    -- The role the subscription sends at. Cannot exceed the owner's role at
    -- creation time, so a subscription can never escalate access.
    send_as_role        VARCHAR(16)  NOT NULL DEFAULT 'VIEWER',
    enabled             INTEGER      NOT NULL DEFAULT 1,
    created_utc         VARCHAR(32)  NOT NULL,
    last_sent_utc       VARCHAR(32)  NULL,
    last_outcome        VARCHAR(16)  NULL
);

CREATE INDEX ix_report_subscription_enabled ON report_subscription (enabled, cadence);

CREATE TABLE delivery_log (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    subscription_id     INTEGER      NULL,
    report_name         VARCHAR(128) NOT NULL,
    reporting_period    VARCHAR(16)  NULL,
    export_format       VARCHAR(8)   NOT NULL,
    recipients          VARCHAR(2000) NOT NULL,
    recipient_count     INTEGER      NOT NULL DEFAULT 0,
    trigger_type        VARCHAR(16)  NOT NULL,
    actor_email         VARCHAR(256) NULL,
    sent_utc            VARCHAR(32)  NOT NULL,
    outcome             VARCHAR(16)  NOT NULL,
    detail              VARCHAR(2000) NULL,
    CONSTRAINT fk_delivery_log_subscription
        FOREIGN KEY (subscription_id) REFERENCES report_subscription (id)
);

CREATE INDEX ix_delivery_log_sent ON delivery_log (sent_utc);
