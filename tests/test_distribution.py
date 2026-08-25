"""Email distribution: recipient validation, authorization guardrails,
cadence logic and delivery logging (ADR-0006)."""
from datetime import datetime

import pytest

from m365insights.modules.copilot_adoption import aggregation, reports
from m365insights.modules.copilot_adoption.collector import COLUMNS, TABLE
from m365insights.platform.auth.roles import Role
from m365insights.platform.distribution.mailer import (Attachment, DeliveryError,
                                                       Mailer, parse_recipients,
                                                       validate_recipients)
from m365insights.platform.distribution.service import DistributionService, is_due
from m365insights.platform.reporting.definitions import registry as report_registry
from m365insights.platform.reporting.engine import ReportEngine
from m365insights.platform.storage.repositories import (RunRepository,
                                                        SnapshotRepository)


@pytest.fixture(autouse=True)
def _register_reports():
    for definition in reports.DEFINITIONS:
        try:
            report_registry.register(definition)
        except ValueError:
            pass


@pytest.fixture()
def populated(db):
    runs, snaps = RunRepository(db), SnapshotRepository(db, TABLE)
    for period, active in (("2026-08-01", 2), ("2026-08-02", 4)):
        run_id = runs.start("copilot_adoption", "copilot_user_activity",
                            "ep", "beta", period)
        rows = []
        for i in range(10):
            row = {c: None for c in COLUMNS}
            row.update({"reporting_period": period,
                        "collected_utc": "2026-08-24T00:00:00Z", "run_id": run_id,
                        "user_key": f"u{i}@x.com", "user_principal_name": f"u{i}@x.com",
                        "display_name": f"User {i}", "is_licensed": 1,
                        "is_active": 1 if i < active else 0})
            rows.append(row)
        snaps.replace_period(period, rows, COLUMNS)
        runs.finish(run_id, "success", row_count=10)
    aggregation.rebuild(db)
    return db


def make_service(db, **kwargs):
    kwargs.setdefault("allowed_domains", ["atkore.com"])
    mailer = Mailer(host="127.0.0.1", port=9,
                    from_address="copilotmonitor@atkore.com")
    return DistributionService(db, ReportEngine(db), mailer, **kwargs)


# --- recipient handling ---------------------------------------------------

def test_parses_mixed_separators_and_dedupes():
    assert parse_recipients("A@atkore.com, b@atkore.com; A@atkore.com") == [
        "a@atkore.com", "b@atkore.com"]


def test_rejects_malformed_and_empty():
    assert validate_recipients(["nope"], ["atkore.com"])
    assert validate_recipients([], ["atkore.com"])


def test_blocks_unapproved_domain_but_allows_subdomain():
    assert validate_recipients(["x@gmail.com"], ["atkore.com"])
    assert validate_recipients(["x@mail.atkore.com"], ["atkore.com"]) == []


def test_recipient_limit_enforced():
    many = [f"u{i}@atkore.com" for i in range(60)]
    assert any("exceeds the limit" in p
               for p in validate_recipients(many, ["atkore.com"]))


# --- authorization guardrails --------------------------------------------

def test_detail_report_blocked_from_email_by_default(populated):
    service = make_service(populated)
    detail = next(d for d in reports.DEFINITIONS if d.key == "user_detail")
    assert any("per-user detail" in p
               for p in service.check_permitted(detail, Role.ANALYST, Role.ANALYST))


def test_detail_report_allowed_when_explicitly_enabled(populated):
    service = make_service(populated, allow_detail_to_free_text=True)
    detail = next(d for d in reports.DEFINITIONS if d.key == "user_detail")
    assert service.check_permitted(detail, Role.ANALYST, Role.ANALYST) == []


def test_viewer_cannot_email_analyst_report(populated):
    service = make_service(populated, allow_detail_to_free_text=True)
    detail = next(d for d in reports.DEFINITIONS if d.key == "user_detail")
    assert service.check_permitted(detail, Role.VIEWER, Role.VIEWER)


def test_subscription_cannot_escalate_above_owner(populated):
    service = make_service(populated)
    trend = next(d for d in reports.DEFINITIONS if d.key == "adoption_trend")
    assert any("higher role than its owner" in p
               for p in service.check_permitted(trend, Role.ADMINISTRATOR, Role.VIEWER))


# --- failure handling and logging ----------------------------------------

def test_unapproved_recipient_rejected_and_logged(populated):
    service = make_service(populated)
    result = service.send_report("copilot_adoption.adoption_trend",
                                 "outsider@gmail.com", "pdf",
                                 actor_role=Role.VIEWER, actor_email="t@atkore.com")
    assert not result.ok
    entry = service.log.recent()[0]
    assert entry["outcome"] == "rejected"


def test_unreachable_server_fails_gracefully_and_is_logged(populated):
    service = make_service(populated)
    result = service.send_report("copilot_adoption.adoption_trend",
                                 "tgarner@atkore.com", "csv",
                                 actor_role=Role.VIEWER, actor_email="t@atkore.com")
    assert not result.ok
    assert service.log.recent()[0]["outcome"] == "failed"


def test_oversized_attachment_rejected():
    mailer = Mailer(host="127.0.0.1", port=9, from_address="x@atkore.com",
                    max_attachment_mb=1)
    with pytest.raises(DeliveryError, match="portal link"):
        mailer.build_message(["a@atkore.com"], "s", "<p>h</p>", "t",
                             Attachment(b"x" * 2 * 1024 * 1024, "big.pdf",
                                        "application/pdf"))


def test_message_headers_suppress_auto_replies():
    mailer = Mailer(host="127.0.0.1", port=9,
                    from_address="copilotmonitor@atkore.com")
    message = mailer.build_message(["a@atkore.com"], "Subject", "<p>x</p>", "x")
    assert message["Auto-Submitted"] == "auto-generated"
    assert "copilotmonitor@atkore.com" in message["From"]


# --- cadence --------------------------------------------------------------

def test_daily_due_only_after_configured_hour():
    sub = {"cadence": "daily", "hour_local": 7, "day_of_week": None,
           "day_of_month": None}
    assert is_due(sub, datetime(2026, 8, 25, 6, 0), None) is False
    assert is_due(sub, datetime(2026, 8, 25, 7, 30), None) is True


def test_not_sent_twice_in_one_day():
    sub = {"cadence": "daily", "hour_local": 7, "day_of_week": None,
           "day_of_month": None}
    assert is_due(sub, datetime(2026, 8, 25, 9, 0),
                  datetime(2026, 8, 25, 7, 5)) is False
    assert is_due(sub, datetime(2026, 8, 26, 9, 0),
                  datetime(2026, 8, 25, 7, 5)) is True


def test_weekly_fires_only_on_chosen_weekday():
    sub = {"cadence": "weekly", "hour_local": 7, "day_of_week": 0,
           "day_of_month": None}
    assert is_due(sub, datetime(2026, 8, 24, 8, 0), None) is True   # Monday
    assert is_due(sub, datetime(2026, 8, 25, 8, 0), None) is False  # Tuesday


def test_monthly_fires_only_on_chosen_day():
    sub = {"cadence": "monthly", "hour_local": 7, "day_of_week": None,
           "day_of_month": 1}
    assert is_due(sub, datetime(2026, 9, 1, 8, 0), None) is True
    assert is_due(sub, datetime(2026, 9, 2, 8, 0), None) is False


# --- subscriptions --------------------------------------------------------

def test_subscription_lifecycle(populated):
    service = make_service(populated)
    sub_id = service.subscriptions.create(
        report_name="copilot_adoption.adoption_trend",
        recipients="tgarner@atkore.com", export_format="pdf",
        delivery_mode="attachment", cadence="weekly", hour_local=7,
        day_of_week=0, owner_email="tgarner@atkore.com", owner_name="Tom Garner",
        send_as_role="VIEWER", enabled=1)
    assert service.subscriptions.get(sub_id)["cadence"] == "weekly"
    assert len(service.subscriptions.enabled()) == 1
    service.subscriptions.set_enabled(sub_id, False)
    assert service.subscriptions.enabled() == []
    service.subscriptions.delete(sub_id)
    assert service.subscriptions.all() == []


def test_paused_subscription_is_not_sent(populated):
    service = make_service(populated)
    sub_id = service.subscriptions.create(
        report_name="copilot_adoption.adoption_trend", recipients="v@atkore.com",
        export_format="csv", delivery_mode="attachment", cadence="daily",
        hour_local=0, day_of_week=None, owner_email="t@atkore.com",
        owner_name="T", send_as_role="VIEWER", enabled=1)
    service.subscriptions.set_enabled(sub_id, False)
    assert "0 sent" in service.run_due_subscriptions()
