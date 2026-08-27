"""Copilot Chat reporting and the v1/v2 report period rules."""
import pytest

from m365insights.modules.copilot_adoption import aggregation, reports
from m365insights.modules.copilot_adoption.collector import resolve_period
from m365insights.platform.storage.repositories import utcnow


def seed(db, period, rows):
    with db.write() as conn:
        # copilot_user_activity.run_id is a foreign key onto collection_run.
        cursor = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('copilot_adoption', 'copilot_user_activity', 'test',"
            " 'v1.0', ?, ?, 'success', ?)",
            (period, utcnow(), len(rows)),
        )
        run_id = cursor.lastrowid
        conn.executemany(
            "INSERT INTO copilot_user_activity"
            " (reporting_period, collected_utc, run_id, user_key, display_name,"
            "  copilot_chat_last_activity_date, chat_work_last_activity_date,"
            "  chat_web_last_activity_date, prompts_chat_work, prompts_chat_web,"
            "  prompts_all_apps, is_licensed, is_active)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
            [(period, utcnow(), run_id, r["user"], r["user"], r.get("chat"),
              r.get("work"), r.get("web"), r.get("work_prompts"),
              r.get("web_prompts"), r.get("all_prompts"), r.get("active", 1))
             for r in rows],
        )


# --- Period validation --------------------------------------------------

def test_d30_is_corrected_to_d28_under_v2():
    """D30 does not exist in v2 and would fail the whole collection run."""
    period, warning = resolve_period("v2", "D30")
    assert period == "D28"
    assert "not valid" in warning


def test_d28_is_corrected_to_d30_under_v1():
    assert resolve_period("v1", "D28")[0] == "D30"


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_d180_is_valid_in_both_versions(version):
    assert resolve_period(version, "D180") == ("D180", None)


def test_unknown_period_falls_back_rather_than_failing():
    period, warning = resolve_period("v2", "NONSENSE")
    assert period == "D180"
    assert warning


# --- Aggregation --------------------------------------------------------

def test_chat_users_counted_from_any_chat_date(db):
    seed(db, "2026-08-01", [
        {"user": "a@atkore.com", "work": "2026-08-01"},
        {"user": "b@atkore.com", "web": "2026-08-01"},
        {"user": "c@atkore.com", "chat": "2026-08-01"},
        {"user": "d@atkore.com", "active": 0},
    ])
    aggregation.rebuild(db)
    row = db.query_one("SELECT * FROM copilot_adoption_daily")
    assert row["licensed_users"] == 4
    assert row["chat_active"] == 3
    assert row["chat_work_active"] == 1
    assert row["chat_web_active"] == 1


def test_prompt_totals_stay_null_under_v1(db):
    """Null must not become zero: that would claim no prompts were submitted
    when in fact none were collected."""
    seed(db, "2026-08-01", [{"user": "a@atkore.com", "chat": "2026-08-01"}])
    aggregation.rebuild(db)
    row = db.query_one("SELECT * FROM copilot_adoption_daily")
    assert row["prompts_chat_work_total"] is None
    assert row["prompts_chat_web_total"] is None


def test_prompt_totals_sum_under_v2(db):
    seed(db, "2026-08-01", [
        {"user": "a@atkore.com", "work": "2026-08-01", "work_prompts": 10,
         "web_prompts": 4},
        {"user": "b@atkore.com", "work": "2026-08-01", "work_prompts": 5,
         "web_prompts": 1},
    ])
    aggregation.rebuild(db)
    row = db.query_one("SELECT * FROM copilot_adoption_daily")
    assert row["prompts_chat_work_total"] == 15
    assert row["prompts_chat_web_total"] == 5


# --- Report -------------------------------------------------------------

def test_chat_report_shape(db):
    seed(db, "2026-07-01", [{"user": "a@atkore.com", "work": "2026-07-01",
                             "work_prompts": 3, "web_prompts": 2}])
    seed(db, "2026-08-01", [
        {"user": "a@atkore.com", "work": "2026-08-01", "work_prompts": 8,
         "web_prompts": 2},
        {"user": "b@atkore.com", "web": "2026-08-01", "work_prompts": 0,
         "web_prompts": 6},
    ])
    aggregation.rebuild(db)
    payload = reports.load_chat_usage(db)

    assert payload["period"] == "2026-08-01"
    assert len(payload["rows"]) == 2
    current = payload["rows"][-1]
    assert current["chat_active"] == 2
    assert current["chat_adoption_rate"] == 1.0
    assert current["prompts_total"] == 16
    assert [k["label"] for k in payload["kpis"]] == [
        "Chat Users", "Chat Adoption", "Chat Prompts"]


def test_chat_report_reports_uncollected_prompts_honestly(db):
    seed(db, "2026-08-01", [{"user": "a@atkore.com", "chat": "2026-08-01"}])
    aggregation.rebuild(db)
    payload = reports.load_chat_usage(db)
    assert payload["rows"][-1]["prompts_total"] is None
    prompts = [k for k in payload["kpis"] if k["label"] == "Chat Prompts"][0]
    assert prompts["value"] == "Not collected"


def test_chat_appears_in_the_app_breakdown(db):
    seed(db, "2026-08-01", [{"user": "a@atkore.com", "work": "2026-08-01"}])
    aggregation.rebuild(db)
    payload = reports.load_app_breakdown(db)
    assert "Copilot Chat" in [r["application"] for r in payload["rows"]]


def test_chat_report_is_registered_and_viewer_visible():
    definition = [d for d in reports.DEFINITIONS if d.key == "chat_usage"][0]
    assert definition.title == "Copilot Chat Usage"
    assert definition.exportable
    from m365insights.platform.auth.roles import Role
    assert definition.minimum_role is Role.VIEWER


def test_empty_database_does_not_error(db):
    payload = reports.load_chat_usage(db)
    assert payload["rows"] == []
    assert payload["kpis"] == []


# --- Most Active Users --------------------------------------------------

def test_top_users_ranks_by_prompts(db):
    seed(db, "2026-08-01", [
        {"user": "low@atkore.com", "work": "2026-08-01", "work_prompts": 2,
         "web_prompts": 1, "all_prompts": 3},
        {"user": "high@atkore.com", "work": "2026-08-01", "work_prompts": 40,
         "web_prompts": 10, "all_prompts": 50},
    ])
    aggregation.rebuild(db)
    rows = reports.load_top_users(db)["rows"]
    assert [r["user_principal_name"] or r["display_name"] for r in rows] == [
        "high@atkore.com", "low@atkore.com"]
    assert rows[0]["rank"] == 1


def test_top_users_excludes_inactive(db):
    seed(db, "2026-08-01", [
        {"user": "active@atkore.com", "work": "2026-08-01", "all_prompts": 5},
        {"user": "idle@atkore.com", "active": 0},
    ])
    aggregation.rebuild(db)
    rows = reports.load_top_users(db)["rows"]
    assert len(rows) == 1


def test_top_users_falls_back_to_breadth_when_prompts_are_null(db):
    """Under report version v1 there are no prompt counts, so the ranking must
    still produce a meaningful order rather than an arbitrary one."""
    seed(db, "2026-08-01", [
        {"user": "one-app@atkore.com", "chat": "2026-08-01"},
        {"user": "two-app@atkore.com", "chat": "2026-08-01", "work": "2026-08-01"},
    ])
    aggregation.rebuild(db)
    rows = reports.load_top_users(db)["rows"]
    assert rows[0]["apps_used"] >= rows[-1]["apps_used"]


def test_top_users_is_restricted_to_analyst():
    definition = [d for d in reports.DEFINITIONS if d.key == "top_users"][0]
    from m365insights.platform.auth.roles import Role
    assert definition.minimum_role is Role.ANALYST


def test_top_users_handles_a_period_with_no_data(db):
    assert reports.load_top_users(db, period="1999-01-01")["rows"] == []
