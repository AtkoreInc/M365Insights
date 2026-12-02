"""Teams Voice: call queue health from a PowerShell export (ADR-0008)."""
import json

import pytest

from m365insights.modules.teams_voice import collector, reports
from m365insights.platform.graph.client import GraphError
from m365insights.platform.graph.collector import CollectorService

USERS = {
    "ok1": {"displayName": "Smith, Ann", "userPrincipalName": "ann@x",
            "accountEnabled": True},
    "ok2": {"displayName": "Jones, Bob", "userPrincipalName": "bob@x",
            "accountEnabled": True},
    "off": {"displayName": "Gone, Carl", "userPrincipalName": "carl@x",
            "accountEnabled": False},
}


class FakeGraph:
    def get_json(self, endpoint, advanced=False):
        object_id = endpoint.split("/")[-1].split("?")[0]
        if endpoint.startswith("users/"):
            if object_id == "boom":
                raise GraphError("Graph request failed: 403 Forbidden")
            if object_id in USERS:
                return USERS[object_id]
            raise GraphError("Graph request failed: 404 Request_ResourceNotFound")
        if endpoint.startswith("directory/deletedItems/"):
            raise GraphError("Graph request failed: 404 gone")
        return {"displayName": "Helpdesk", "mail": "hd@x"}


def agent(object_id, via="Direct", opt_in=True):
    return {"objectId": object_id, "kind": "User", "assignedVia": via,
            "optIn": opt_in}


RA = [{"objectId": "ra", "userPrincipalName": "cq@x", "phoneNumber": "+1"}]


@pytest.fixture()
def collected(db, tmp_path, monkeypatch):
    path = tmp_path / "call_queues.json"
    monkeypatch.setenv("CALL_QUEUE_EXPORT_PATH", str(path))
    from datetime import datetime, timezone
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {"schemaVersion": 2, "exportedUtc": stamp, "queues": [
        {"queueId": "q1", "name": "Healthy", "resourceAccounts": RA,
         "agents": [agent("ok1"), agent("ok2")]},
        {"queueId": "q2", "name": "Empty", "resourceAccounts": RA,
         "agents": []},
        {"queueId": "q3", "name": "Leavers", "resourceAccounts": RA,
         "agents": [agent("off"), agent("deleted"), agent("ok1", opt_in=False)]},
        {"queueId": "q4", "name": "Solo", "resourceAccounts": [],
         "agents": agent("ok2", via="Group")},  # single object, as PS emits
        {"queueId": "q5", "name": "Unchecked", "resourceAccounts": RA,
         "agents": [agent("boom"), agent("ok1"), agent("ok2")]},
    ]}
    path.write_text(json.dumps(payload), encoding="utf-8-sig")
    service = CollectorService(db, lambda version: FakeGraph())
    service.run(collector.QUEUES)
    service.run(collector.AGENTS)
    return db


def codes(result):
    return {row["state_code"] for row in result["rows"]}


def test_missing_export_is_a_skip(tmp_path, monkeypatch):
    monkeypatch.setenv("CALL_QUEUE_EXPORT_PATH", str(tmp_path / "none.json"))
    assert collector.skip_reason()


def test_no_data_explains_how_to_get_it(db):
    result = reports.load_health(db)
    assert result["rows"] == [] and "export_call_queues" in result["explanation"]


def test_issues_detected(collected):
    found = codes(reports.load_health(collected))
    assert {"empty", "nobody", "departed", "single", "no_ra",
            "unknown"} <= found


def test_failed_lookup_is_unknown_not_departed(collected):
    rows = reports.load_detail(collected, leader="departed")["rows"]
    assert {r["user"] for r in rows} == {"carl@x", "deleted"}
    unknown = reports.load_detail(collected, leader="unknown")["rows"]
    assert [r["status"] for r in unknown] == ["Unknown"]


def test_opted_out_is_not_working(collected):
    queues = {r["name"]: r for r in reports.load_queues(collected)["rows"]}
    assert queues["Leavers"]["health"] == "Nobody working"
    assert queues["Leavers"]["working"] == 0
    assert queues["Healthy"]["health"] == "OK"


def test_group_departure_says_fix_the_group(db, tmp_path, monkeypatch):
    path = tmp_path / "cq.json"
    monkeypatch.setenv("CALL_QUEUE_EXPORT_PATH", str(path))
    path.write_text(json.dumps({"exportedUtc": "2026-11-01T00:00:00Z",
        "queues": [{"queueId": "q", "name": "Q", "resourceAccounts": RA,
                    "agents": [agent("off", via="Group"), agent("ok1"),
                               agent("ok2")]}]}))
    service = CollectorService(db, lambda version: FakeGraph())
    service.run(collector.QUEUES)
    service.run(collector.AGENTS)
    row = reports.load_detail(db, leader="departed")["rows"][0]
    assert "group" in row["note"]


def test_names_only_export_is_not_reported_as_empty_queues(db, tmp_path,
                                                         monkeypatch):
    path = tmp_path / "cq.json"
    monkeypatch.setenv("CALL_QUEUE_EXPORT_PATH", str(path))
    path.write_text(json.dumps({"exportedUtc": "2026-11-04T00:00:00Z",
        "queues": [{"queueId": f"q{i}", "name": f"Q{i}",
                    "resourceAccounts": [], "agents": []} for i in range(5)]}))
    service = CollectorService(db, lambda version: FakeGraph())
    service.run(collector.QUEUES)
    service.run(collector.AGENTS)
    health = reports.load_health(db)
    assert health["rows"] == [] and "not exported" in health["explanation"]
    assert reports.load_queues(db)["rows"] == []


def test_queue_drilldown(collected):
    rows = reports.load_detail(collected, leader="q:q3")["rows"]
    assert len(rows) == 3


def test_period_is_export_date(collected):
    period = reports.load_health(collected)["period"]
    row = collected.query_one("SELECT export_utc FROM cq_queue LIMIT 1")
    assert period == row["export_utc"][:10]
