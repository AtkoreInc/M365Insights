"""Copilot adoption by executive leader.

The hierarchy comes from the per-leader "Full Team Employees Only" dynamic
groups. Each group already contains exactly the people to report under that
leader, so the portal does no recursion of its own.
"""
from m365insights.modules.leadership import groups as group_source
from m365insights.modules.leadership import reports
from m365insights.platform.storage.repositories import (SnapshotRepository,
                                                        utcnow)

PERIOD = "2026-09-08"


def member(name, upn, **extra):
    record = {"id": upn, "displayName": name, "userPrincipalName": upn,
              "accountEnabled": True}
    record.update(extra)
    return record


def seed(db, payload):
    rows = group_source.parse(payload)
    with db.write() as conn:
        run_id = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('leadership','org_group_member','g','v1.0', ?, ?,"
            " 'success', ?)", (PERIOD, utcnow(), len(rows))).lastrowid
        copilot = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('copilot_adoption','copilot_user_activity','e','v1.0',"
            " ?, ?, 'success', 0)", (PERIOD, utcnow())).lastrowid
        seen = {}
        for row in rows:
            seen.setdefault(row["user_key"], row)
        conn.executemany(
            "INSERT INTO copilot_user_activity (reporting_period,"
            " collected_utc, run_id, user_key, display_name, is_licensed,"
            " is_active) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(PERIOD, utcnow(), copilot, key, value["display_name"],
              1, 1 if i % 2 == 0 else 0)
             for i, (key, value) in enumerate(seen.items())])
    for row in rows:
        row["reporting_period"] = PERIOD
        row["collected_utc"] = utcnow()
        row["run_id"] = run_id
    SnapshotRepository(db, group_source.TABLE).replace_period(
        PERIOD, rows, group_source.COLUMNS)
    return db


def one_team(size=10, leader="David Dulfer", leader_account="Dulfer, David"):
    staff = [member(f"P {i:02d}", f"p{i:02d}@atkore.com") for i in range(size)]
    return {"groups": [{
        "id": "g1", "displayName": f"{leader} - Full Team Employees Only",
        "leader": leader,
        # Leaders are NOT members of their own group.
        "members": staff,
    }, {
        "id": "g2", "displayName": "Other Leader - Full Team Employees Only",
        "leader": "Other Leader",
        "members": [member(leader_account, "ddulfer@atkore.com"),
                    member("Other, Person", "other@atkore.com")],
    }]}


def test_leader_name_is_parsed_from_the_group_name():
    assert group_source.leader_from_group_name(
        "David Dulfer - Full Team Employees Only") == "David Dulfer"
    assert group_source.leader_from_group_name(
        "Bill Waltz  -  Full Team Employees Only") == "Bill Waltz"
    assert group_source.leader_from_group_name("Some Other Group") is None


def test_immediate_leader_is_the_smallest_containing_team():
    rows = {r["display_name"]: r for r in group_source.parse(nested_orgs())}
    assert rows["IT 00"]["leader_name"] == "David Dulfer"
    assert rows["BU 00"]["leader_name"] == "John Stampfel"


def test_a_leader_reports_to_the_leader_above_them():
    """A leader is a member of their own team; their leader is the next one up."""
    rows = {r["display_name"]: r for r in group_source.parse(nested_orgs())}
    assert rows["David Dulfer"]["leader_name"] == "John Stampfel"
    assert rows["John Stampfel"]["leader_name"] == "John Pregenzer"
    assert rows["John Pregenzer"]["leader_name"] == "Bill Waltz"


def test_top_of_the_chain_has_no_leader():
    rows = {r["display_name"]: r for r in group_source.parse(nested_orgs())}
    assert rows["Bill Waltz"]["leader_name"] is None


def test_leader_resolves_to_a_upn_not_a_display_name():
    rows = {r["display_name"]: r for r in group_source.parse(nested_orgs())}
    assert rows["IT 00"]["leader_key"] == "ddulfer@atkore.com"
    assert rows["IT 00"]["leader_resolution"] == "ok"


def test_each_person_appears_once_despite_many_group_memberships(db):
    """Everyone is in their own leader's team and every team above it."""
    rows = group_source.parse(nested_orgs())
    keys = [r["user_key"] for r in rows]
    assert len(keys) == len(set(keys))
    assert len(rows) == 17


def test_group_membership_survives_the_rollup(db):
    rows = group_source.parse(nested_orgs())
    with db.write() as conn:
        run_id = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('leadership','org_user','groups','v1.0', ?, ?,"
            " 'success', ?)", (PERIOD, utcnow(), len(rows))).lastrowid
    for row in rows:
        row["reporting_period"] = PERIOD
        row["collected_utc"] = utcnow()
        row["run_id"] = run_id
    SnapshotRepository(db, group_source.TABLE).replace_period(
        PERIOD, rows, group_source.COLUMNS)

    rollup = {r["leader"]: r for r in reports.load_leader_rollup(db)["rows"]}
    # Dulfer's downstream is the eight IT staff.
    assert rollup["David Dulfer"]["total_headcount"] == 8
    # Waltz's is everyone else.
    assert rollup["Bill Waltz"]["total_headcount"] == 16


def test_no_matching_groups_returns_nothing_rather_than_erroring():
    assert group_source.parse({"groups": []}) == []


def test_group_collector_declares_both_permissions():
    assert set(group_source.DEFINITION.permissions) == {
        "Group.Read.All", "User.Read.All"}


def test_advanced_query_header_is_sent_for_endswith():
    """endsWith is a Graph advanced query. Without ConsistencyLevel: eventual
    it fails with Request_UnsupportedQuery, which reads like a permission
    error but is not."""
    from m365insights.platform.graph.client import GraphClient

    captured = []

    class Response:
        status_code = 200

        def json(self):
            return {"value": []}

    class Session:
        def get(self, url, headers=None, timeout=None):
            captured.append(dict(headers or {}))
            return Response()

    client = GraphClient(lambda: "token")
    client._session = Session()

    list(client.get_paged("groups?$count=true", advanced=True))
    assert captured[-1].get("ConsistencyLevel") == "eventual"

    list(client.get_paged("users"))
    assert "ConsistencyLevel" not in captured[-1]


def test_group_discovery_falls_back_when_the_filter_is_rejected():
    """A tenant that refuses the advanced query must not block collection."""
    all_groups = [
        {"id": "1", "displayName": "David Dulfer - Full Team Employees Only"},
        {"id": "2", "displayName": "Some Unrelated Group"},
        {"id": "3", "displayName": "John Stampfel - Full Team Employees Only"},
    ]

    class RejectsAdvanced:
        def get_paged(self, endpoint, advanced=False):
            if advanced:
                raise RuntimeError("400 Request_UnsupportedQuery")
            return iter(all_groups)

    found = group_source._candidate_groups(RejectsAdvanced())
    assert [g["displayName"] for g in found] == [
        "David Dulfer - Full Team Employees Only",
        "John Stampfel - Full Team Employees Only",
    ]


# --- Reported population and presentation -------------------------------

def seed_rollup(db, payload):
    rows = group_source.parse(payload)
    with db.write() as conn:
        run_id = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('leadership','org_user','groups','v1.0', ?, ?,"
            " 'success', ?)", (PERIOD, utcnow(), len(rows))).lastrowid
        conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('copilot_adoption','copilot_user_activity','e','v1.0',"
            " ?, ?, 'success', 0)", (PERIOD, utcnow()))
        copilot_run = conn.execute(
            "SELECT MAX(id) AS id FROM collection_run").fetchone()["id"]
        conn.executemany(
            "INSERT INTO copilot_user_activity (reporting_period,"
            " collected_utc, run_id, user_key, display_name, is_licensed,"
            " is_active) VALUES (?, ?, ?, ?, ?, 1, ?)",
            [(PERIOD, utcnow(), copilot_run, r["user_key"], r["display_name"],
              1 if i % 2 == 0 else 0) for i, r in enumerate(rows)])
    for row in rows:
        row["reporting_period"] = PERIOD
        row["collected_utc"] = utcnow()
        row["run_id"] = run_id
    SnapshotRepository(db, group_source.TABLE).replace_period(
        PERIOD, rows, group_source.COLUMNS)
    return db


def test_rollup_has_no_unassigned_row(db):
    """The population is group membership, so everyone belongs to a team. The
    only person without a leader is the top of the chain, who already appears
    as a leader - listing them as 'unassigned' reads as a data gap."""
    seed_rollup(db, nested_orgs())
    rows = reports.load_leader_rollup(db)["rows"]
    assert all(r["leader"] != "Unassigned" for r in rows)


def test_rollup_kpis_describe_the_reported_population(db):
    seed_rollup(db, nested_orgs())
    kpis = {k["key"]: k["value"]
            for k in reports.load_leader_rollup(db)["kpis"]}
    assert kpis["leaders"] == 4
    assert kpis["people"] == 17
    assert "adoption" in kpis


def test_top_of_the_chain_is_not_flagged_as_a_problem(db):
    """Having nobody above you is correct, not a data quality fault."""
    seed_rollup(db, nested_orgs())
    payload = reports.load_hierarchy_health(db)
    states = {r["state"]: r["people"] for r in payload["rows"]}
    top = [s for s in states if "Top of the organisation" in s]
    assert top
    assert not any("PROBLEM" in s for s in states)
    kpis = {k["key"]: k["value"] for k in payload["kpis"]}
    assert kpis["broken"] == 0
    assert kpis["coverage"] == "100.0%"


def test_report_description_states_the_population():
    """Readers must not compare these totals to tenant-wide adoption without
    knowing the population differs."""
    rollup = [d for d in reports.DEFINITIONS if d.key == "leader_rollup"][0]
    assert "leadership groups" in rollup.description


# --- Drill-down ---------------------------------------------------------

def test_drill_down_lists_the_team_under_a_leader(db):
    seed_rollup(db, nested_orgs())
    payload = reports.load_team_detail(db, leader="ddulfer@atkore.com")
    assert len(payload["rows"]) == 8
    assert all(r["relationship"] == "Direct" for r in payload["rows"])


def test_drill_down_includes_indirect_reports(db):
    seed_rollup(db, nested_orgs())
    payload = reports.load_team_detail(db, leader="bwaltz@atkore.com")
    relationships = {r["relationship"] for r in payload["rows"]}
    assert relationships == {"Direct", "Indirect"}
    assert len(payload["rows"]) == 16


def test_drill_down_shows_state_not_volume():
    """Licence and activity status only - no prompt counts, no ranking. This
    is what keeps it an adoption view rather than a productivity comparison."""
    detail = [d for d in reports.DEFINITIONS if d.key == "team_detail"][0]
    keys = {c.key for c in detail.columns}
    assert "prompts_all_apps" not in keys
    assert "prompts" not in keys
    assert "rank" not in keys
    assert {"licensed", "active"} <= keys


def test_drill_down_without_a_leader_returns_nothing(db):
    seed_rollup(db, nested_orgs())
    assert reports.load_team_detail(db)["rows"] == []


def test_drill_down_for_an_unknown_leader_returns_nothing(db):
    seed_rollup(db, nested_orgs())
    assert reports.load_team_detail(db, leader="nobody@atkore.com")["rows"] == []


def test_rollup_carries_the_key_the_drill_down_needs(db):
    seed_rollup(db, nested_orgs())
    rows = reports.load_leader_rollup(db)["rows"]
    assert all(r["leader_key"] for r in rows)


# --- Leader name matching -----------------------------------------------

def test_short_first_name_matches_the_full_account_name():
    """The real case: a group named "Matt Kline - Full Team Employees Only"
    belongs to an account named "Kline, Matthew"."""
    assert group_source._is_same_person("Matt Kline", "Kline, Matthew")


def test_last_first_ordering_matches():
    assert group_source._is_same_person("David Dulfer", "Dulfer, David")


def test_a_different_surname_never_matches():
    assert not group_source._is_same_person("Matt Kline", "Klinesmith, Matthew")
    assert not group_source._is_same_person("John Smith", "Smith, Jane")


def test_leader_resolves_despite_the_name_format_difference():
    members = [
        member("Kline, Matthew", "mkline@atkore.com"),
        member("BU 01", "bu01@atkore.com"),
    ]
    payload = {"groups": [{
        "id": "g", "displayName": "Matt Kline - Full Team Employees Only",
        "leader": "Matt Kline", "members": members}]}
    rows = {r["display_name"]: r for r in group_source.parse(payload)}
    assert rows["BU 01"]["leader_key"] == "mkline@atkore.com"
    assert rows["BU 01"]["leader_resolution"] == "ok"


# --- Group discovery, exclusion and hidden panels ------------------------

def test_groups_are_matched_on_containing_the_phrase():
    """Groups may be added, removed or renamed, so discovery must not depend
    on an exact name."""
    all_groups = [
        {"id": "1", "displayName": "Matthew Kline - Full Team Employees Only"},
        {"id": "2", "displayName": "Unrelated Security Group"},
        {"id": "3", "displayName": "Jane Doe - Full Team Employees Only (EMEA)"},
    ]

    class NoServerFilter:
        def get_paged(self, endpoint, advanced=False):
            if advanced:
                raise RuntimeError("400")
            return iter(all_groups)

    found = group_source._candidate_groups(NoServerFilter())
    assert {g["id"] for g in found} == {"1", "3"}


def test_leader_is_taken_from_immediately_before_the_marker():
    """A group renamed with a prefix must still yield the right leader."""
    assert group_source.leader_from_group_name(
        "EMEA - Bob Smith - Full Team Employees Only") == "Bob Smith"
    assert group_source.leader_from_group_name(
        "Jane Doe - Full Team Employees Only (EMEA)") == "Jane Doe"


def test_excluded_person_is_removed_everywhere(monkeypatch):
    """The top of the organisation is omitted entirely: their team is the whole
    company, so their row adds nothing to a per-leader comparison."""
    monkeypatch.setattr(group_source, "EXCLUDED", ["bill waltz"])
    payload = {"groups": [
        {"id": "g1", "displayName": "David Dulfer - Full Team Employees Only",
         "leader": "David Dulfer",
         "members": [member("Dulfer, David", "ddulfer@atkore.com"),
                     member("IT 01", "it01@atkore.com")]},
        {"id": "g2", "displayName": "Bill Waltz - Full Team Employees Only",
         "leader": "Bill Waltz",
         "members": [member("Waltz, Bill", "bwaltz@atkore.com"),
                     member("Dulfer, David", "ddulfer@atkore.com")]},
    ]}
    rows = group_source.parse(payload)
    names = {r["display_name"] for r in rows}
    assert "Waltz, Bill" not in names
    assert all(r["leader_name"] != "Bill Waltz" for r in rows)


def test_exclusion_matches_a_reversed_name(monkeypatch):
    """Configured as "Bill Waltz", the account is named "Waltz, Bill"."""
    monkeypatch.setattr(group_source, "EXCLUDED", ["bill waltz"])
    assert group_source._is_excluded(
        {"displayName": "Waltz, Bill", "userPrincipalName": "b@atkore.com"})


def test_drill_down_targets_are_not_listed_as_panels():
    """They are empty until something is selected, which reads as broken."""
    from m365insights.platform.reporting.definitions import ReportRegistry

    registry = ReportRegistry()
    for definition in reports.DEFINITIONS:
        registry.register(definition)

    listed = {d.key for d in registry.for_module("leadership")}
    assert listed == {"leader_rollup", "hierarchy_health"}
    assert "team_detail" not in listed
    assert "quality_detail" not in listed


def test_hidden_reports_are_still_reachable_by_role_check():
    hidden = [d for d in reports.DEFINITIONS if d.hidden]
    assert {d.key for d in hidden} == {"team_detail", "quality_detail"}


# --- Data quality drill-down --------------------------------------------

def test_quality_rows_carry_a_state_code_for_the_drill_down(db):
    seed_rollup(db, nested_orgs())
    rows = reports.load_hierarchy_health(db)["rows"]
    assert all(r.get("state_code") for r in rows)


def test_quality_drill_down_names_the_affected_people(db):
    seed_rollup(db, nested_orgs())
    payload = reports.load_quality_detail(db, leader="no_value")
    assert payload["rows"]
    assert all(r["display_name"] for r in payload["rows"])
    assert payload["explanation"]


def test_quality_drill_down_without_a_state_returns_nothing(db):
    seed_rollup(db, nested_orgs())
    assert reports.load_quality_detail(db)["rows"] == []


# --- Direct reports, no recursion ---------------------------------------

def test_direct_reports_is_the_whole_group(db):
    """The groups already contain exactly who to count, so the portal must not
    derive reporting lines of its own."""
    seed(db, one_team(size=10))
    rows = {r["leader"]: r for r in reports.load_leader_rollup(db)["rows"]}
    assert rows["Dulfer, David"]["direct_reports"] == 10


def test_leader_is_found_though_absent_from_their_own_group(db):
    """Executives are not members of their own group. Requiring that made the
    leader unresolvable and hid their whole team."""
    seed(db, one_team())
    rows = {r["leader"]: r for r in reports.load_leader_rollup(db)["rows"]}
    assert "Dulfer, David" in rows
    assert rows["Dulfer, David"]["leader_key"] == "ddulfer@atkore.com"


def test_adoption_is_active_over_headcount_not_over_licences(db):
    """Measuring against licences flatters the figure: two licences both active
    would read 100% while the rest of the team has no access."""
    staff = [member(f"P {i:02d}", f"p{i:02d}@atkore.com") for i in range(10)]
    payload = {"groups": [{
        "id": "g", "displayName": "A Leader - Full Team Employees Only",
        "leader": "A Leader", "members": staff}]}
    rows = group_source.parse(payload)
    with db.write() as conn:
        run_id = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('leadership','org_group_member','g','v1.0', ?, ?,"
            " 'success', ?)", (PERIOD, utcnow(), len(rows))).lastrowid
        copilot = conn.execute(
            "INSERT INTO collection_run (module, dataset, graph_endpoint,"
            " graph_version, period, started_utc, outcome, row_count)"
            " VALUES ('copilot_adoption','copilot_user_activity','e','v1.0',"
            " ?, ?, 'success', 0)", (PERIOD, utcnow())).lastrowid
        # Only 2 of 10 licensed, and both active.
        conn.executemany(
            "INSERT INTO copilot_user_activity (reporting_period,"
            " collected_utc, run_id, user_key, display_name, is_licensed,"
            " is_active) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(PERIOD, utcnow(), copilot, f"p{i:02d}@atkore.com", f"P {i:02d}",
              1 if i < 2 else 0, 1 if i < 2 else 0) for i in range(10)])
    for row in rows:
        row["reporting_period"] = PERIOD
        row["collected_utc"] = utcnow()
        row["run_id"] = run_id
    SnapshotRepository(db, group_source.TABLE).replace_period(
        PERIOD, rows, group_source.COLUMNS)

    row = reports.load_leader_rollup(db)["rows"][0]
    assert row["direct_licensed"] == 2
    assert row["direct_active"] == 2
    # 2 active of 10 people, not 2 of 2 licences.
    assert row["adoption_rate"] == 0.2


def test_excluded_leader_and_their_group_are_absent(db, monkeypatch):
    monkeypatch.setattr(group_source, "EXCLUDED", ["bill waltz"])
    payload = {"groups": [
        {"id": "g1", "displayName": "Bill Waltz - Full Team Employees Only",
         "leader": "Bill Waltz",
         "members": [member("Someone", "s@atkore.com")]},
        {"id": "g2", "displayName": "David Dulfer - Full Team Employees Only",
         "leader": "David Dulfer",
         "members": [member("Waltz, Bill", "bwaltz@atkore.com"),
                     member("IT 01", "it01@atkore.com")]},
    ]}
    rows = group_source.parse(payload)
    assert all(r["leader_name"] != "Bill Waltz" for r in rows)
    assert all(r["display_name"] != "Waltz, Bill" for r in rows)


def test_rollup_columns_are_the_agreed_set():
    rollup = [d for d in reports.DEFINITIONS if d.key == "leader_rollup"][0]
    assert [c.label for c in rollup.columns] == [
        "Executive Leader", "Title", "Direct Reports",
        "Direct Reports Licensed", "Direct Reports Active", "Adoption Rate"]


def test_small_teams_are_still_suppressed(db):
    seed(db, one_team(size=2))
    rows = {r["leader"]: r for r in reports.load_leader_rollup(db)["rows"]}
    assert rows["Dulfer, David"]["direct_licensed"] == reports.SUPPRESSED
    assert rows["Dulfer, David"]["adoption_rate"] is None


def test_drill_down_lists_the_group_members(db):
    seed(db, one_team(size=10))
    payload = reports.load_team_detail(db, leader="ddulfer@atkore.com")
    assert len(payload["rows"]) == 10


def test_collector_is_discoverable_by_the_collection_script():
    """collect_now scans every submodule rather than assuming collector.py.
    This module declares its collector in groups.py, and assuming the filename
    silently skipped it - the collection ran and wrote nothing."""
    import importlib
    import pkgutil

    from m365insights import modules as modules_package
    from m365insights.platform.graph.collector import CollectorDefinition

    package = importlib.import_module("m365insights.modules.leadership")
    found = []
    for sub in pkgutil.iter_modules(package.__path__):
        submodule = importlib.import_module(
            f"m365insights.modules.leadership.{sub.name}")
        found += [v for v in vars(submodule).values()
                  if isinstance(v, CollectorDefinition)]
    assert found, "no CollectorDefinition found in the leadership package"
    assert found[0].table == "org_group_member"


# --- Data quality reports actionable issues only -------------------------

def test_quality_reports_nothing_when_there_is_nothing_to_fix(db):
    """A list of every group and its size is inventory, not data quality."""
    seed(db, one_team(size=10))
    rows = reports.load_hierarchy_health(db)["rows"]
    issues = [r for r in rows if r["state_code"]]
    # The only finding should relate to licences, never a per-group listing.
    assert all("has fewer than" not in r["issue"] for r in issues)
    assert all(not r["issue"].startswith("David Dulfer —") for r in rows)


def test_unmatched_group_leader_is_reported(db):
    payload = {"groups": [{
        "id": "g", "displayName": "Ghost Leader - Full Team Employees Only",
        "leader": "Ghost Leader",
        "members": [member(f"P {i}", f"p{i}@atkore.com") for i in range(7)]}]}
    seed(db, payload)
    issues = [r["issue"] for r in reports.load_hierarchy_health(db)["rows"]]
    assert any("No account matched" in i for i in issues)


def test_small_team_is_explained_not_left_blank(db):
    seed(db, one_team(size=2))
    rows = reports.load_hierarchy_health(db)["rows"]
    assert any("fewer than" in r["issue"] for r in rows)


def test_people_in_two_groups_are_flagged(db):
    shared = member("Shared Person", "shared@atkore.com")
    payload = {"groups": [
        {"id": "g1", "displayName": "A Leader - Full Team Employees Only",
         "leader": "A Leader",
         "members": [member(f"A{i}", f"a{i}@atkore.com") for i in range(6)]
                    + [shared]},
        {"id": "g2", "displayName": "B Leader - Full Team Employees Only",
         "leader": "B Leader",
         "members": [member(f"B{i}", f"b{i}@atkore.com") for i in range(6)]
                    + [shared]},
    ]}
    seed(db, payload)
    issues = [r["issue"] for r in reports.load_hierarchy_health(db)["rows"]]
    assert any("more than one leadership group" in i for i in issues)

    detail = reports.load_quality_detail(db, leader="__duplicated__")
    assert [r["display_name"] for r in detail["rows"]] == ["Shared Person"]


def test_every_issue_carries_an_action(db):
    seed(db, one_team(size=2))
    rows = reports.load_hierarchy_health(db)["rows"]
    assert all(r["detail"] for r in rows)


def test_leader_title_comes_from_the_directory_lookup():
    """Leaders are not members of their own group, and most appear in no group
    at all, so their account must be looked up rather than searched for among
    members. Without this every leader showed a blank title."""
    payload = {
        "groups": [{
            "id": "g", "displayName": "David Dulfer - Full Team Employees Only",
            "leader": "David Dulfer",
            "members": [member(f"P {i}", f"p{i}@atkore.com") for i in range(6)],
        }],
        "leaders": [member("Dulfer, David", "ddulfer@atkore.com",
                           jobTitle="VP Information Technology")],
    }
    rows = group_source.parse(payload)
    assert rows[0]["leader_name"] == "Dulfer, David"
    assert rows[0]["leader_job_title"] == "VP Information Technology"
    assert rows[0]["leader_key"] == "ddulfer@atkore.com"


# --- Leader lookup regardless of name length -----------------------------

def test_leader_is_found_when_the_surname_is_the_shorter_name():
    """Searching on the longest name part found 'David Dulfer' but missed
    'Angel Lowe' and 'Steven Reid', whose given names are longer than their
    surnames. Every part must be tried."""
    directory = {
        "Lowe, Angel": member("Lowe, Angel", "alowe@atkore.com",
                              jobTitle="Chief HR Officer"),
        "Reid, Steven": member("Reid, Steven", "sreid@atkore.com",
                               jobTitle="President - BU"),
    }

    class Client:
        def get_paged(self, endpoint, advanced=False):
            if endpoint.startswith("groups?"):
                return iter([
                    {"id": "g1", "displayName":
                     "Angel Lowe - Full Team Employees Only"},
                    {"id": "g2", "displayName":
                     "Steven Reid - Full Team Employees Only"},
                ])
            if "/transitiveMembers" in endpoint:
                return iter([member("P 1", "p1@atkore.com")])
            if endpoint.startswith("users?"):
                import re
                query = re.search(r"startswith\(displayName,'([^']+)'\)",
                                  endpoint).group(1).lower()
                return iter([r for r in directory.values()
                             if r["displayName"].lower().startswith(query)])
            return iter([])

    payload = group_source.fetch(Client())
    found = {r["displayName"] for r in payload["leaders"]}
    assert found == {"Lowe, Angel", "Reid, Steven"}


# --- Data quality reports attribute problems only ------------------------

def with_attribute(name, upn, value=None):
    record = member(name, upn)
    if value:
        record[group_source.LEADER_ATTRIBUTE] = value
    return record


def test_quality_reports_a_departed_leader_named_in_the_attribute(db):
    """The Paree, Lee case: a value naming somebody with no account."""
    payload = {"groups": [{
        "id": "g", "displayName": "Angel Lowe - Full Team Employees Only",
        "leader": "Angel Lowe",
        "members": [with_attribute(f"P {i}", f"p{i}@atkore.com", "Paree, Lee")
                    for i in range(3)]}],
        "leaders": [member("Lowe, Angel", "alowe@atkore.com")]}
    seed(db, payload)
    issues = [r["issue"] for r in reports.load_hierarchy_health(db)["rows"]]
    assert any("Paree, Lee" in i for i in issues)

    detail = reports.load_quality_detail(db, leader="__value__Paree, Lee")
    assert len(detail["rows"]) == 3


def test_quality_reports_accounts_with_no_attribute_value(db):
    payload = {"groups": [{
        "id": "g", "displayName": "Angel Lowe - Full Team Employees Only",
        "leader": "Angel Lowe",
        "members": [member(f"P {i}", f"p{i}@atkore.com") for i in range(4)]}],
        "leaders": [member("Lowe, Angel", "alowe@atkore.com")]}
    seed(db, payload)
    issues = [r["issue"] for r in reports.load_hierarchy_health(db)["rows"]]
    assert any("no executiveLeader value" in i for i in issues)


def test_quality_does_not_report_small_teams_or_shared_people(db):
    """Both are expected here and would bury the records that need fixing."""
    shared = with_attribute("Shared", "shared@atkore.com", "Lowe, Angel")
    payload = {"groups": [
        {"id": "g1", "displayName": "Angel Lowe - Full Team Employees Only",
         "leader": "Angel Lowe",
         "members": [with_attribute("P 1", "p1@atkore.com", "Lowe, Angel"),
                     shared]},
        {"id": "g2", "displayName": "David Dulfer - Full Team Employees Only",
         "leader": "David Dulfer", "members": [shared]},
    ], "leaders": [member("Lowe, Angel", "alowe@atkore.com"),
                   member("Dulfer, David", "ddulfer@atkore.com")]}
    seed(db, payload)
    issues = [r["issue"] for r in reports.load_hierarchy_health(db)["rows"]]
    assert not any("fewer than" in i for i in issues)
    assert not any("more than one leadership group" in i for i in issues)


def test_a_valid_attribute_value_is_not_reported(db):
    payload = {"groups": [{
        "id": "g", "displayName": "Angel Lowe - Full Team Employees Only",
        "leader": "Angel Lowe",
        "members": [with_attribute(f"P {i}", f"p{i}@atkore.com", "Lowe, Angel")
                    for i in range(5)]}],
        "leaders": [member("Lowe, Angel", "alowe@atkore.com")]}
    seed(db, payload)
    rows = reports.load_hierarchy_health(db)["rows"]
    assert rows[0]["issue"] == "No issues found"


# --- Period badge --------------------------------------------------------

def test_period_badge_states_the_window_not_the_date():
    """"Period: 2026-09-18" says when data was gathered, not what it covers."""
    from m365insights.platform.reporting.engine import describe_window

    assert describe_window("D28") == "28 days"
    assert describe_window("D180") == "180 days"
    assert describe_window("D1") == "1 day"
    assert describe_window("ALL") == "All time"
    # A point-in-time snapshot is not a window.
    assert describe_window("current") == "Current"
    assert describe_window(None) is None


def test_window_is_read_from_the_collector():
    """Read from the registry rather than stored, so the badge cannot drift
    out of step with what was actually requested from Graph."""
    from m365insights.platform.graph.collector import registry
    from m365insights.platform.reporting.engine import (collection_window,
                                                        describe_window)

    registry.register(group_source.DEFINITION) if (
        group_source.DEFINITION.name not in
        {d.name for d in registry.all()}) else None
    assert describe_window(collection_window("leadership")) == "Current"
