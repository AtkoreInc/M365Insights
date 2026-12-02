"""Teams Voice: PSTN usage, licences, numbers, queue volume, quality (ADR-0009)."""
import json
from datetime import date, timedelta

import pytest

from m365insights.modules.teams_voice import (calls, collector, directory,
                                              voice_reports)
from m365insights.platform.graph.client import GraphError
from m365insights.platform.graph.collector import CollectorService

TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()

PHONE = "4828c8ec-dc2e-4779-b502-87ac9ce28ab7"
PLAN = "plan-dom"
VIRTUAL = "plan-virtual"


def plans(*ids):
    return [{"servicePlanId": i, "capabilityStatus": "Enabled"} for i in ids]


USERS = [
    {"id": "U1", "displayName": "Ann", "userPrincipalName": "ann@x",
     "accountEnabled": True, "officeLocation": "Mokena",
     "department": "IT", "assignedPlans": plans(PHONE, PLAN)},
    {"id": "U2", "displayName": "Bob", "userPrincipalName": "bob@x",
     "accountEnabled": True, "officeLocation": "Harvey",
     "assignedPlans": plans(PHONE)},
    {"id": "U3", "displayName": "Cat", "userPrincipalName": "cat@x",
     "accountEnabled": False, "officeLocation": "Harvey",
     "assignedPlans": plans(PHONE)},
    {"id": "U4", "displayName": "Dan", "userPrincipalName": "dan@x",
     "accountEnabled": True, "officeLocation": None, "assignedPlans": []},
    {"id": "RA1", "displayName": "Helpdesk RA", "userPrincipalName": "hd@x",
     "accountEnabled": False, "assignedPlans": plans(VIRTUAL)},
]
SKUS = [{"servicePlans": [
    {"servicePlanId": PHONE, "servicePlanName": "MCOEV"},
    {"servicePlanId": PLAN, "servicePlanName": "MCOPSTN1"},
    {"servicePlanId": VIRTUAL, "servicePlanName": "MCOEV_VIRTUALUSER"}]}]

ACTIVITY = ("Report Refresh Date,User Id,User Principal Name,Last Activity Date,"
            "Call Count\n"
            f"{TODAY},u2,bob@x,{TODAY},0\n{TODAY},u1,ann@x,{TODAY},12\n")


def endpoint(user=None, phone=None, app=None, platform="windows"):
    identity = {}
    if user:
        identity["user"] = {"id": user, "displayName": user}
    if phone:
        identity["phone"] = {"id": phone}
    if app:
        identity["applicationInstance"] = {"id": app}
    return {"identity": identity, "userAgent": {"platform": platform,
                                                "productFamily": "teams"}}


def audio(heard_by_caller, heard_by_callee, caller_net="wired",
          callee_net="wifi", device="Headset Microphone (Jabra Evolve2 65)"):
    return [{
        "label": "main-audio",
        "callerNetwork": {"connectionType": caller_net, "subnet": "10.1.0.0"},
        "calleeNetwork": {"connectionType": callee_net},
        "callerDevice": {"captureDeviceName": device},
        "calleeDevice": {"captureDeviceName": "Microphone (Realtek(R) Audio)"},
        "streams": [
            {"streamDirection": "calleeToCaller", **heard_by_caller},
            {"streamDirection": "callerToCallee", **heard_by_callee}],
    }]


GOOD = {"averageJitter": "PT0.005S", "averagePacketLossRate": 0.001,
        "averageRoundTripTime": "PT0.04S"}
BAD = {"averageJitter": "PT0.045S", "averagePacketLossRate": 0.12,
       "averageRoundTripTime": "PT0.04S"}


def session(caller, callee, start, end, media=None, failed=False):
    return {"caller": caller, "callee": callee, "startDateTime": start,
            "endDateTime": end,
            "failureInfo": {"reason": "x"} if failed else None,
            "segments": [{"id": f"seg-{start}-{id(caller)}", "caller": caller,
                          "callee": callee, "startDateTime": start,
                          "endDateTime": end, "media": media or []}]}


def records(day):
    t = lambda hms: f"{day}T{hms}Z"
    answered = {
        "id": "call-answered", "type": "groupCall",
        "startDateTime": t("10:00:00"), "endDateTime": t("10:05:00"),
        "sessions": [
            session(endpoint(phone="+15551234"), endpoint(app="RA1"),
                    t("10:00:00"), t("10:00:30"), audio(GOOD, GOOD)),
            session(endpoint(phone="+15551234"), endpoint(user="U2"),
                    t("10:00:30"), t("10:05:00"), audio(GOOD, BAD)),
        ]}
    missed = {
        "id": "call-missed", "type": "groupCall",
        "startDateTime": t("11:00:00"), "endDateTime": t("11:02:00"),
        "sessions": [
            session(endpoint(phone="+15559999"), endpoint(app="RA1"),
                    t("11:00:00"), t("11:02:00"), audio(GOOD, GOOD)),
            # Agent rang but never connected.
            session(endpoint(phone="+15559999"), endpoint(user="U1"),
                    t("11:00:05"), t("11:00:20"), failed=True),
        ]}
    p2p = {
        "id": "call-p2p", "type": "peerToPeer",
        "startDateTime": t("12:00:00"), "endDateTime": t("12:10:00"),
        "sessions": [session(endpoint(user="U1"), endpoint(user="U2"),
                             t("12:00:00"), t("12:10:00"),
                             audio(BAD, GOOD, caller_net="tunnel"))]}
    return [answered, missed, p2p]


PSTN = [
    {"id": "p1", "userId": "U1", "userPrincipalName": "ann@x",
     "userDisplayName": "Ann", "startDateTime": f"{TODAY}T09:00:00Z",
     "duration": 600, "callType": "user_out", "destinationContext":
     "International", "charge": 1.5, "currency": "USD"},
    {"id": "p2", "userId": "U1", "startDateTime": f"{TODAY}T09:30:00Z",
     "duration": 120, "callType": "user_in", "destinationContext": "Domestic"},
    # Belongs to tomorrow (toDateTime is inclusive) - must be dropped.
    {"id": "p3", "userId": "U1", "startDateTime": "2999-01-01T00:00:00Z",
     "duration": 60, "callType": "user_out"},
]
DIRECT = [{"id": "d1", "userId": "U2", "startDateTime": f"{TODAY}T08:00:00Z",
           "duration": 300, "callType": "ByotIn", "successfulCall": True,
           "finalSipCode": 0}]


class FakeGraph:
    def __init__(self, forbid_calls=False):
        self.forbid = forbid_calls
        self.session_reads = 0

    def get_paged(self, endpoint, advanced=False):
        if endpoint.startswith("users?"):
            return iter(USERS)
        if endpoint == "subscribedSkus":
            return iter(SKUS)
        if endpoint.startswith("communications"):
            if self.forbid:
                raise GraphError("Graph request failed: 403 Forbidden")
            if "getPstnCalls" in endpoint:
                return iter(PSTN)
            if "getDirectRoutingCalls" in endpoint:
                return iter(DIRECT)
            if endpoint.endswith("?$expand=segments"):
                self.session_reads += 1
                call_id = endpoint.split("/")[2]
                found = [r for r in records(self.day) if r["id"] == call_id]
                return iter(json.loads(json.dumps(found[0]["sessions"])))
            if "callRecords?$filter" in endpoint:
                self.day = endpoint.split("ge ")[1][:10]
                return iter([{k: v for k, v in r.items() if k != "sessions"}
                             for r in records(self.day)])
        raise AssertionError(endpoint)

    def get_report_csv(self, endpoint):
        return ACTIVITY

    def get_json(self, endpoint, advanced=False):
        object_id = endpoint.split("/")[-1].split("?")[0]
        if endpoint.startswith("users/"):
            for user in USERS:
                if user["id"] == object_id:
                    return user
            raise GraphError("Graph request failed: 404 Request_ResourceNotFound")
        raise GraphError("Graph request failed: 404 gone")


EXPORT = {
    "schemaVersion": 3, "exportedUtc": f"{TODAY}T06:00:00Z",
    "queues": [
        {"queueId": "q1", "name": "Helpdesk",
         "resourceAccounts": [{"objectId": "RA1", "userPrincipalName": "hd@x",
                               "phoneNumber": "+18005550000"}],
         "agents": [{"objectId": "U1", "kind": "User", "assignedVia": "Direct",
                     "optIn": True},
                    {"objectId": "U2", "kind": "User", "assignedVia": "Direct",
                     "optIn": True}]},
        {"queueId": "q2", "name": "Quiet", "resourceAccounts": [],
         "agents": []}],
    "phoneNumbers": [
        {"number": "+18005550000", "numberType": "CallingPlan",
         "assignmentStatus": "VoiceApplicationAssigned", "assignedTo": "RA1"},
        {"number": "+18005550001", "numberType": "CallingPlan",
         "assignmentStatus": "UserAssigned", "assignedTo": "U1"},
        {"number": "+18005550002", "numberType": "CallingPlan",
         "assignmentStatus": "UserAssigned", "assignedTo": "U3"},
        {"number": "+18005550003", "numberType": "CallingPlan",
         "assignmentStatus": "UserAssigned", "assignedTo": "GONE"},
        {"number": "+18005550004", "numberType": "DirectRouting",
         "assignmentStatus": "Unassigned", "assignedTo": None},
        {"number": "+18005550005", "numberType": "CallingPlan",
         "assignmentStatus": "UserAssigned", "assignedTo": "U2"},
    ],
}


@pytest.fixture()
def voice(db, tmp_path, monkeypatch):
    path = tmp_path / "call_queues.json"
    path.write_text(json.dumps(EXPORT), encoding="utf-8-sig")
    monkeypatch.setenv("CALL_QUEUE_EXPORT_PATH", str(path))
    directory.reset_cache()
    calls.reset_cache()
    graph = FakeGraph()
    service = CollectorService(db, lambda version: graph)
    for definition in collector.DEFINITIONS:
        service.run(definition)
    service.run(calls.USERS, period=TODAY)
    for definition in (calls.PSTN, calls.QUEUE_CALLS, calls.LEGS):
        service.run(definition, period=TODAY)
    db.graph = graph
    return db


def test_duration_parsing():
    assert calls.duration_ms("PT0.015S") == 15.0
    assert calls.duration_ms("PT1M2S") == 62000.0
    assert calls.duration_ms(None) is None


def test_device_names_are_normalised():
    assert voice_reports.device_name(
        "Headset Microphone (Jabra Evolve2 65)") == "Jabra Evolve2 65"
    assert voice_reports.device_name(
        "Microphone (Realtek(R) Audio)") == "Realtek(R) Audio"
    assert voice_reports.device_name("") == "(Unknown device)"


def test_phone_users_classified(voice):
    users = {r["user_id"]: r for r in voice.query("SELECT * FROM vc_user")}
    assert set(users) == {"u1", "u2", "u3"}  # not Dan, not the resource account
    assert users["u1"]["calling_plan"] == "Domestic"
    assert users["u1"]["teams_call_count"] == 12
    assert users["u3"]["account_enabled"] == 0


def test_pstn_parsed_and_next_day_dropped(voice):
    rows = {r["call_id"]: r for r in voice.query("SELECT * FROM vc_pstn_call")}
    assert set(rows) == {"p1", "p2", "d1"}
    assert rows["p1"]["direction"] == "Outbound" and rows["p1"]["international"] == 1
    assert rows["p2"]["direction"] == "Inbound"
    assert rows["d1"]["direction"] == "Inbound"
    assert rows["d1"]["source"] == "Direct Routing"
    assert rows["p1"]["office_location"] == "Mokena"


def test_pstn_by_site_and_user(voice):
    site = voice_reports.load_pstn_by_site(voice)
    by = {r["site"]: r for r in site["rows"]}
    assert by["Mokena"]["minutes"] == 12.0 and by["Mokena"]["cost"] == 1.5
    assert by["Mokena"]["intl_minutes"] == 10.0
    users = voice_reports.load_pstn_by_user(voice, leader="site:Harvey")["rows"]
    assert len(users) == 1 and users[0]["user"] == "Bob"
    assert users[0]["minutes"] == 5.0


def test_unused_licences(voice):
    result = voice_reports.load_unused_licences(voice)
    findings = {r["upn"]: r["finding"] for r in result["rows"]}
    assert "ann@x" not in findings  # made PSTN calls
    assert "bob@x" not in findings  # Direct Routing call counts
    assert findings["cat@x"].startswith("Account disabled")
    # History starts today, so the 90-day finding is flagged as provisional.
    assert "provisional" in result["explanation"]


def test_numbers(voice):
    rows = {r["number"]: r for r in voice_reports.load_numbers(voice)["rows"]}
    assert rows["+18005550004"]["finding"].startswith("Unassigned")
    assert rows["+18005550002"]["finding"].startswith("Holder has left")
    assert rows["+18005550003"]["finding"].startswith("Holder has left")
    assert rows["+18005550001"]["finding"] == "OK"
    # Resource accounts are disabled by design and must not read as leavers.
    assert rows["+18005550000"]["finding"] == "OK"
    assert "queue: Helpdesk" in rows["+18005550000"]["assigned_to"]


def test_queue_volume(voice):
    calls_ = {r["call_id"]: r for r in voice.query("SELECT * FROM vc_queue_call")}
    assert set(calls_) == {"call-answered", "call-missed"}
    assert calls_["call-answered"]["answered"] == 1
    assert calls_["call-answered"]["answered_by"] == "bob@x"
    assert calls_["call-answered"]["wait_seconds"] == 30
    assert calls_["call-missed"]["answered"] == 0
    assert calls_["call-missed"]["caller"] == "+15559999"
    result = voice_reports.load_queue_volume(voice)
    rows = {r["queue"]: r for r in result["rows"]}
    assert rows["Helpdesk"]["offered"] == 2 and rows["Helpdesk"]["missed"] == 1
    assert rows["Quiet"]["offered"] == 0  # queues with no calls still listed
    detail = voice_reports.load_queue_calls(voice, leader="q:q1")["rows"]
    assert {d["outcome"] for d in detail} == {"Answered", "Not answered"}


def test_call_records_read_once_per_day(voice):
    # Two sessions reads per call x 3 calls would be 6; one read each is 3.
    assert voice.graph.session_reads == 3


def test_quality(voice):
    legs = voice.query("SELECT * FROM vc_leg")
    poor = [l for l in legs if l["poor"]]
    # Bob heard bad audio on the queue call; Ann heard bad audio on VPN.
    assert {l["user_principal_name"] for l in poor} == {"bob@x", "ann@x"}
    assert all("Packet loss" in l["poor_reasons"] for l in poor)
    net = {r["name"]: r for r in voice_reports._quality_loader("net")(voice)["rows"]}
    assert net["VPN"]["poor"] == 1
    site = voice_reports._quality_loader("site")(voice)
    assert site["kpis"][2]["value"].endswith("%")
    detail = voice_reports.load_quality_detail(voice, leader="net:VPN")["rows"]
    assert len(detail) == 1 and detail[0]["user"] == "Ann"


def test_missing_permission_is_explained(db, tmp_path, monkeypatch):
    from m365insights.modules.teams_voice import module

    monkeypatch.setenv("CALL_QUEUE_EXPORT_PATH", str(tmp_path / "none.json"))
    directory.reset_cache()
    calls.reset_cache()
    service = CollectorService(db, lambda version: FakeGraph(forbid_calls=True))
    with pytest.raises(RuntimeError) as err:
        module.collect_all(service, db)
    assert "CallRecords.Read.All" in str(err.value)
    # The licence part still collected.
    assert db.query_one("SELECT COUNT(*) AS c FROM vc_user")["c"] == 3


def test_no_data_explains(db):
    assert "CallRecords.Read.All" in voice_reports.load_pstn_by_site(db)["explanation"]
    assert voice_reports.load_numbers(db)["rows"] == []


def test_prune(voice):
    from m365insights.modules.teams_voice import module

    voice.query("SELECT 1")
    with voice.write() as conn:
        conn.execute("UPDATE vc_leg SET reporting_period = '2000-01-01'")
    assert module.prune(voice) > 0
    assert voice.query_one("SELECT COUNT(*) AS c FROM vc_leg")["c"] == 0
