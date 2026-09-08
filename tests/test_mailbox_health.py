"""Mailbox utilisation reporting."""
import pytest

from m365insights.modules.mailbox_health import reports
from m365insights.modules.mailbox_health.collector import DEFINITION, parse
from m365insights.platform.auth.roles import Role
from m365insights.platform.storage.repositories import utcnow

GB = 1024 ** 3


def seed(db, period, mailboxes):
    """mailboxes: (name, used_gb, capacity_gb or None, is_deleted)."""
    with db.write() as conn:
        cursor = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('mailbox_health', 'mailbox_usage', 'test', 'v1.0', ?, ?,"
            " 'success', ?)",
            (period, utcnow(), len(mailboxes)),
        )
        run_id = cursor.lastrowid
        conn.executemany(
            "INSERT INTO mailbox_usage (reporting_period, collected_utc, run_id,"
            " user_key, display_name, user_principal_name, is_deleted,"
            " storage_used_bytes, prohibit_send_receive_quota_bytes, item_count)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 100)",
            [(period, utcnow(), run_id, f"{name}@atkore.com", name,
              f"{name}@atkore.com", deleted, int(used * GB),
              int(capacity * GB) if capacity else None)
             for name, used, capacity, deleted in mailboxes],
        )


# --- Permissions --------------------------------------------------------

def test_needs_no_permission_beyond_the_one_already_held():
    """Adding this module must not require new admin consent (ADR-0004)."""
    assert DEFINITION.permissions == ("Reports.Read.All",)


def test_endpoint_targets_the_mailbox_usage_report():
    assert "getMailboxUsageDetail" in DEFINITION.graph_endpoint
    assert "$format=text/csv" in DEFINITION.graph_endpoint


# --- Parsing ------------------------------------------------------------

CSV_SAMPLE = (
    "Report Refresh Date,User Principal Name,Display Name,Is Deleted,"
    "Created Date,Last Activity Date,Item Count,Storage Used (Byte),"
    "Issue Warning Quota (Byte),Prohibit Send Quota (Byte),"
    "Prohibit Send/Receive Quota (Byte),Has Archive,Report Period\n"
    "2026-08-31,a@atkore.com,User A,False,2019-01-01,2026-08-30,100,"
    "10737418240,98784247808,99857989632,107374182400,True,7\n"
)


def test_parses_graph_csv_headers():
    row = parse(CSV_SAMPLE)[0]
    assert row["user_key"] == "a@atkore.com"
    assert row["storage_used_bytes"] == 10737418240
    assert row["prohibit_send_receive_quota_bytes"] == 107374182400
    assert row["has_archive"] == 1
    assert row["is_deleted"] == 0


def test_row_without_a_user_key_is_skipped():
    csv_text = CSV_SAMPLE + "2026-08-31,,,True,,,0,0,0,0,0,False,7\n"
    assert len(parse(csv_text)) == 1


def test_unmapped_column_does_not_fail_the_run():
    """A Microsoft column rename must degrade, not break collection."""
    rows = parse("User Principal Name,Brand New Column\nz@atkore.com,42\n")
    assert len(rows) == 1


# --- Reporting ----------------------------------------------------------

def test_top_mailboxes_ranks_by_percentage_not_absolute_size(db):
    """A small mailbox that is nearly full outranks a large one that is not."""
    seed(db, "2026-08-31", [
        ("bigbutfine", 78, 100, 0),
        ("smallandfull", 45, 50, 0),
    ])
    rows = reports.load_top_mailboxes(db)["rows"]
    assert rows[0]["display_name"] == "smallandfull"
    assert rows[0]["percent_used"] == 90.0


def test_requested_columns_are_present(db):
    seed(db, "2026-08-31", [("someone", 50, 100, 0)])
    row = reports.load_top_mailboxes(db)["rows"][0]
    for key in ("display_name", "user_principal_name", "used_gb", "quota_gb",
                "percent_used"):
        assert key in row
    assert row["used_gb"] == 50.0
    assert row["quota_gb"] == 100.0
    assert row["percent_used"] == 50.0


def test_deleted_mailboxes_are_excluded(db):
    seed(db, "2026-08-31", [("live", 50, 100, 0), ("removed", 99, 100, 1)])
    rows = reports.load_top_mailboxes(db)["rows"]
    assert [r["display_name"] for r in rows] == ["live"]


def test_missing_quota_yields_null_percent_not_a_fabricated_one(db):
    """A null quota must not become 0% or 100%: neither is supported by data."""
    seed(db, "2026-08-31", [("noquota", 55, None, 0)])
    row = reports.load_top_mailboxes(db)["rows"][0]
    assert row["quota_gb"] is None
    assert row["percent_used"] is None


def test_unmeasurable_mailboxes_sort_last_but_stay_visible(db):
    seed(db, "2026-08-31", [("noquota", 55, None, 0), ("full", 95, 100, 0)])
    rows = reports.load_top_mailboxes(db)["rows"]
    assert rows[0]["display_name"] == "full"
    assert rows[-1]["display_name"] == "noquota"


def test_top_report_is_limited_to_ten(db):
    seed(db, "2026-08-31",
         [(f"user{i:02d}", i, 100, 0) for i in range(1, 26)])
    assert len(reports.load_top_mailboxes(db)["rows"]) == reports.TOP_N


def test_kpis_count_at_risk_and_approaching(db):
    seed(db, "2026-08-31", [
        ("critical", 95, 100, 0),
        ("alsocritical", 91, 100, 0),
        ("approaching", 80, 100, 0),
        ("fine", 10, 100, 0),
        ("unmeasured", 50, None, 0),
    ])
    kpis = {k["key"]: k["value"] for k in reports.load_top_mailboxes(db)["kpis"]}
    assert kpis["at_risk"] == 2
    assert kpis["warning"] == 1
    # The unmeasurable mailbox is excluded from the denominator, not counted
    # as healthy.
    assert kpis["measured"] == 4


def test_at_risk_worklist_returns_all_not_just_ten(db):
    seed(db, "2026-08-31",
         [(f"user{i:02d}", 95, 100, 0) for i in range(15)])
    rows = reports.load_mailboxes_at_risk(db)["rows"]
    assert len(rows) == 15


def test_at_risk_excludes_healthy_mailboxes(db):
    seed(db, "2026-08-31", [("full", 95, 100, 0), ("fine", 20, 100, 0)])
    rows = reports.load_mailboxes_at_risk(db)["rows"]
    assert [r["display_name"] for r in rows] == ["full"]


def test_quota_falls_back_when_the_ceiling_is_unset(db):
    """Tenants that leave prohibit-send-receive unset still get a percentage."""
    with db.write() as conn:
        run_id = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('mailbox_health','mailbox_usage','t','v1.0','2026-08-31',"
            " ?, 'success', 1)", (utcnow(),)).lastrowid
        conn.execute(
            "INSERT INTO mailbox_usage (reporting_period, collected_utc, run_id,"
            " user_key, display_name, user_principal_name, is_deleted,"
            " storage_used_bytes, warning_quota_bytes)"
            " VALUES ('2026-08-31', ?, ?, 'w@atkore.com', 'W', 'w@atkore.com',"
            " 0, ?, ?)",
            (utcnow(), run_id, int(45 * GB), int(50 * GB)))
    row = reports.load_top_mailboxes(db)["rows"][0]
    assert row["percent_used"] == 90.0


def test_reports_are_restricted_to_analyst():
    """Per-user detail, so ADR-0004 applies."""
    for definition in reports.DEFINITIONS:
        assert definition.minimum_role is Role.ANALYST


def test_empty_database_does_not_error(db):
    payload = reports.load_top_mailboxes(db)
    assert payload["rows"] == []
    assert payload["period"] is None


def test_unknown_period_returns_nothing(db):
    seed(db, "2026-08-31", [("someone", 50, 100, 0)])
    assert reports.load_top_mailboxes(db, period="1999-01-01")["rows"] == []
