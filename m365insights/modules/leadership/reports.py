"""Copilot adoption rolled up by executive leadership.

ADR-0006: the module declares reports; the shared engine renders them.

**Design constraint, deliberate and load-bearing.** These reports are aggregate
only. They report how many people under a leader hold a licence and how many are
active - never who. A per-leader list of named individuals' activity is a
management surveillance tool rather than an adoption metric, and ADR-0004
already restricts per-user detail for that reason.

Two protections follow from that:

  * Groups smaller than MIN_GROUP_SIZE are suppressed. Without this, a leader
    with two reports discloses individual behaviour by arithmetic.
  * The reported population is the membership of the leadership groups. That
    is deliberate: it excludes service accounts, room mailboxes and people
    without a mailbox without needing any heuristics. It also means these
    totals are smaller than the tenant-wide adoption report, which counts every
    licensed user.
"""
from __future__ import annotations

import os
from typing import Any

from m365insights.platform.auth.roles import Role
from m365insights.platform.reporting.definitions import (Column, KpiTile,
                                                         ReportDefinition)
from m365insights.platform.storage.db import Database

MODULE = "leadership"

# Below this headcount a group's numbers are withheld. Individual behaviour
# becomes inferable in very small groups regardless of how the data is labelled.
MIN_GROUP_SIZE = int(os.environ.get("ORG_MIN_GROUP_SIZE", "5"))

SUPPRESSED = "—"


def _latest_period(db: Database, table: str) -> str | None:
    row = db.query_one(f"SELECT MAX(reporting_period) AS p FROM {table}")
    return row["p"] if row and row["p"] else None


def _load_members(db: Database, period: str) -> list[dict[str, Any]]:
    return [dict(r) for r in db.query(
        "SELECT leader_name, leader_key, leader_job_title, user_key,"
        " display_name, user_principal_name, department, job_title,"
        " leader_attribute"
        " FROM org_group_member"
        " WHERE reporting_period = ? AND account_enabled = 1",
        (period,),
    )]


def _load_usage(db: Database, period: str | None) -> dict[str, dict[str, Any]]:
    """Copilot licence and activity keyed by lowercased UPN.

    Uses the latest Copilot period rather than the directory period: the two
    datasets are collected on their own schedules and will not always share a
    reporting date.
    """
    target = period or _latest_period(db, "copilot_user_activity")
    if not target:
        return {}
    usage = {}
    for record in db.query(
        "SELECT user_key, is_licensed, is_active"
        " FROM copilot_user_activity WHERE reporting_period = ?", (target,)
    ):
        key = (record["user_key"] or "").lower()
        if key:
            usage[key] = {"licensed": record["is_licensed"] or 0,
                          "active": record["is_active"] or 0}
    return usage


def load_leader_rollup(db: Database, period: str | None = None) -> dict[str, Any]:
    """Copilot adoption per executive leader.

    Reports each leader's group membership directly - no recursion. The groups
    are maintained so that each already contains exactly the people to count
    under that leader.

    **Adoption rate is active over HEADCOUNT, not over licensed.** Measuring
    against licence count flatters the figure: a team with two licences and two
    active users scores 100% while the other forty people have no access at all.
    Against headcount it answers the question leadership actually asks - how
    much of this organisation is getting value from Copilot.
    """
    target = period or _latest_period(db, "org_group_member")
    if not target:
        return {"period": None, "rows": [], "kpis": [], "chart": None}

    members = _load_members(db, target)
    if not members:
        return {"period": target, "rows": [], "kpis": [], "chart": None}

    usage = _load_usage(db, None)

    teams: dict[str, list[dict[str, Any]]] = {}
    titles: dict[str, str | None] = {}
    keys: dict[str, str | None] = {}
    for record in members:
        leader = record["leader_name"]
        teams.setdefault(leader, []).append(record)
        titles.setdefault(leader, record["leader_job_title"])
        keys.setdefault(leader, record["leader_key"])

    rows = []
    for leader, team in teams.items():
        headcount = len(team)
        licensed = sum(1 for r in team
                       if usage.get(r["user_key"], {}).get("licensed"))
        active = sum(1 for r in team
                     if usage.get(r["user_key"], {}).get("active"))
        suppressed = headcount < MIN_GROUP_SIZE
        rate = round(active / headcount, 4) if headcount else None

        rows.append({
            "leader": leader,
            "leader_key": keys.get(leader) or leader,
            "job_title": titles.get(leader),
            "direct_reports": headcount,
            "direct_licensed": SUPPRESSED if suppressed else licensed,
            "direct_active": SUPPRESSED if suppressed else active,
            "adoption_rate": None if suppressed else rate,
            "_sort": headcount,
            "_rate": None if suppressed else rate,
        })

    rows.sort(key=lambda r: -r["_sort"])
    charted = [r for r in rows if r["_rate"] is not None][:15]

    people = {r["user_key"] for r in members}
    licensed_total = sum(1 for k in people if usage.get(k, {}).get("licensed"))
    active_total = sum(1 for k in people if usage.get(k, {}).get("active"))

    kpis = [
        {"key": "leaders", "label": "Leaders", "value": len(teams),
         "delta": None},
        {"key": "people", "label": "People Reported", "value": len(people),
         "delta": None},
        {"key": "licensed", "label": "Licensed", "value": licensed_total,
         "delta": None},
        {"key": "adoption", "label": "Overall Adoption",
         "value": (f"{active_total / len(people) * 100:.1f}%"
                   if people else "—"),
         "delta": None},
    ]

    return {
        "period": target,
        "rows": rows,
        "kpis": kpis,
        "chart": {
            "labels": [r["leader"] for r in charted],
            "series": [{
                "label": "Adoption rate (%)",
                "data": [round((r["_rate"] or 0) * 100, 1) for r in charted],
            }],
        },
    }


def load_team_detail(db: Database, period: str | None = None,
                     leader: str | None = None) -> dict[str, Any]:
    """The people in one leader's group, with Copilot licence and activity.

    Shows licence and activity STATE only - not prompt volumes and not a
    ranking. Enough to see who could be helped to adopt Copilot; not a
    productivity comparison between named individuals.
    """
    target = period or _latest_period(db, "org_group_member")
    if not target or not leader:
        return {"period": target, "rows": [], "kpis": [], "chart": None}

    members = [r for r in _load_members(db, target)
               if (r["leader_key"] or "").lower() == leader.lower()
               or r["leader_name"] == leader]
    if not members:
        return {"period": target, "rows": [], "kpis": [], "chart": None}

    usage = _load_usage(db, None)
    rows = []
    for record in members:
        entry = usage.get(record["user_key"], {})
        rows.append({
            "display_name": record["display_name"],
            "user_principal_name": record["user_principal_name"],
            "job_title": record["job_title"],
            "department": record["department"],
            "licensed": "Yes" if entry.get("licensed") else "No",
            "active": "Yes" if entry.get("active")
                      else ("No" if entry.get("licensed") else "—"),
        })
    rows.sort(key=lambda r: (r["licensed"] != "Yes", r["active"] != "Yes",
                             r["display_name"] or ""))

    licensed = [r for r in rows if r["licensed"] == "Yes"]
    active = [r for r in rows if r["active"] == "Yes"]
    kpis = [
        {"key": "team", "label": f"{members[0]['leader_name']} — Direct Reports",
         "value": len(rows), "delta": None},
        {"key": "licensed", "label": "Licensed", "value": len(licensed),
         "delta": None},
        {"key": "adoption", "label": "Adoption Rate",
         "value": f"{len(active) / len(rows) * 100:.1f}%" if rows else "—",
         "delta": None},
    ]
    return {"period": target, "rows": rows, "kpis": kpis, "chart": None}


def _attribute_states(members: list[dict[str, Any]]) -> dict[str, list[dict]]:
    """Classify each person by the state of their executiveLeader attribute.

    Validation only - the hierarchy comes from group membership. This says
    which Active Directory records need correcting.

    A value is "unmatched" when it names somebody with no account among the
    collected population: a departed leader, or a name written differently from
    the account. Those are the records that need fixing at source.
    """
    people: dict[str, dict[str, Any]] = {}
    for record in members:
        people.setdefault(record["user_key"], record)

    # Every name that could legitimately be named as a leader.
    known = {(r["display_name"] or "").casefold() for r in people.values()}
    known |= {(r["leader_name"] or "").casefold() for r in members}
    known.discard("")

    states: dict[str, list[dict]] = {"missing": [], "unmatched": []}
    for record in people.values():
        value = record.get("leader_attribute")
        if not value:
            states["missing"].append(record)
        elif value.casefold() not in known:
            states["unmatched"].append(record)
    return states


def load_hierarchy_health(db: Database, period: str | None = None) -> dict[str, Any]:
    """Records that need correcting in Active Directory.

    Deliberately narrow. A small team and a person in two groups are both
    expected here, so neither is reported - listing them buries the records
    that genuinely need fixing.
    """
    target = period or _latest_period(db, "org_group_member")
    if not target:
        return {"period": None, "rows": [], "kpis": [], "chart": None}

    members = _load_members(db, target)
    if not members:
        return {"period": target, "rows": [], "kpis": [], "chart": None}

    issues = []

    # A group whose named leader has no directory account: the rollup labels
    # that row from the group name and shows no title.
    teams: dict[str, list[dict[str, Any]]] = {}
    for record in members:
        teams.setdefault(record["leader_name"], []).append(record)
    for name, team in sorted(teams.items(), key=lambda kv: -len(kv[1])):
        if not team[0]["leader_key"]:
            issues.append({
                "issue": f"No account matched for group leader '{name}'",
                "detail": "Rename the group to match the account, or map it "
                          "with ORG_LEADER_ALIASES.",
                "people": len(team),
                "state_code": name,
            })

    states = _attribute_states(members)

    # An attribute naming somebody with no account - a departed leader, or a
    # name written differently from the account. Grouped by the offending
    # value, because one bad value usually affects a whole team.
    by_value: dict[str, int] = {}
    for record in states["unmatched"]:
        value = record["leader_attribute"]
        by_value[value] = by_value.get(value, 0) + 1
    for value, count in sorted(by_value.items(), key=lambda kv: -kv[1]):
        issues.append({
            "issue": f"executiveLeader is '{value}' — no matching account",
            "detail": "Correct the value in Active Directory. Usually a "
                      "departed leader or a name that no longer matches.",
            "people": count,
            "state_code": f"__value__{value}",
        })

    if states["missing"]:
        issues.append({
            "issue": f"{len(states['missing'])} people have no executiveLeader "
                     f"value",
            "detail": "Populate executiveLeader in Active Directory for these "
                      "accounts.",
            "people": len(states["missing"]),
            "state_code": "__missing__",
        })

    if not issues:
        issues.append({
            "issue": "No issues found",
            "detail": "Every group resolves to a leader and every collected "
                      "person has a valid executiveLeader value.",
            "people": 0,
            "state_code": None,
        })

    affected = len(states["missing"]) + len(states["unmatched"])
    people = len({r["user_key"] for r in members})
    kpis = [
        {"key": "issues", "label": "Issues Found",
         "value": len([i for i in issues if i["state_code"]]), "delta": None},
        {"key": "affected", "label": "Records To Correct", "value": affected,
         "delta": None},
        {"key": "people", "label": "People Collected", "value": people,
         "delta": None},
    ]
    return {"period": target, "rows": issues, "kpis": kpis, "chart": None}


def load_quality_detail(db: Database, period: str | None = None,
                        leader: str | None = None) -> dict[str, Any]:
    """The individual records behind one issue, so they can be corrected."""
    target = period or _latest_period(db, "org_group_member")
    if not target or not leader:
        return {"period": target, "rows": [], "kpis": [], "chart": None}

    members = _load_members(db, target)
    states = _attribute_states(members)
    explanation = None

    if leader == "__missing__":
        selected = states["missing"]
        explanation = ("These accounts have no executiveLeader value in "
                       "Active Directory.")
    elif leader.startswith("__value__"):
        value = leader[len("__value__"):]
        selected = [r for r in states["unmatched"]
                    if r["leader_attribute"] == value]
        explanation = (f"These accounts name '{value}' as their "
                       "executiveLeader, but no account of that name was "
                       "found. Correct the value in Active Directory.")
    else:
        selected = [r for r in members if r["leader_name"] == leader]
        if selected and not selected[0]["leader_key"]:
            explanation = (
                f"No directory account was matched for '{leader}'. The group "
                "name and the account name may differ - rename the group, or "
                "map it with ORG_LEADER_ALIASES.")

    seen = set()
    rows = []
    for record in selected:
        if record["user_key"] in seen:
            continue
        seen.add(record["user_key"])
        rows.append({
            "display_name": record["display_name"],
            "user_principal_name": record["user_principal_name"],
            "job_title": record["job_title"],
            "department": record["department"],
            "leader_attribute": record.get("leader_attribute") or "(none)",
            "leader_name": record["leader_name"],
        })
    rows.sort(key=lambda r: (r["leader_name"] or "", r["display_name"] or ""))

    kpis = [{"key": "affected", "label": "Records", "value": len(rows),
             "delta": None}]
    return {"period": target, "rows": rows, "kpis": kpis, "chart": None,
            "explanation": explanation}


DEFINITIONS = (
    ReportDefinition(
        module=MODULE,
        key="leader_rollup",
        title="Copilot Adoption by Executive Leader",
        description=(
            "Direct reports under each executive leader, how many hold a "
            "Copilot licence, and how many are active. Adoption rate is active "
            "users as a share of DIRECT REPORTS, not of licences held. Covers "
            "members of the leadership groups, so service accounts and room "
            f"mailboxes are out of scope. Teams below {MIN_GROUP_SIZE} people "
            "are suppressed."),
        visualization="bar",
        loader=load_leader_rollup,
        columns=(
            Column("leader", "Executive Leader",
                   drill_to="team_detail", drill_key="leader_key"),
            Column("job_title", "Title"),
            Column("direct_reports", "Direct Reports", "number"),
            Column("direct_licensed", "Direct Reports Licensed"),
            Column("direct_active", "Direct Reports Active"),
            Column("adoption_rate", "Adoption Rate", "percent"),
        ),
        kpis=(
            KpiTile("leaders", "Leaders"),
            KpiTile("people", "People Reported"),
            KpiTile("licensed", "Licensed"),
            KpiTile("adoption", "Overall Adoption", kind="percent"),
        ),
        minimum_role=Role.VIEWER,
    ),
    ReportDefinition(
        module=MODULE,
        key="team_detail",
        title="Team Detail",
        description="The direct reports of one leader, with Copilot licence "
                    "and activity status. Reached by selecting a leader on the "
                    "adoption rollup.",
        visualization="table",
        loader=load_team_detail,
        columns=(
            Column("display_name", "Name"),
            Column("user_principal_name", "User"),
            Column("job_title", "Title"),
            Column("department", "Department"),
            Column("licensed", "Licensed"),
            Column("active", "Active"),
        ),
        # Viewer, by decision: the portal link is shared with a known audience
        # and the org structure is public information internally. Note this is
        # licence and activity STATE only - no prompt volumes, no ranking, and
        # no productivity comparison between named people.
        minimum_role=Role.VIEWER,
        # Not listed as a panel: it is empty until a leader is selected on the
        # rollup, which reads as a broken report rather than a drill-down.
        hidden=True,
    ),
    ReportDefinition(
        module=MODULE,
        key="quality_detail",
        title="Data Quality Detail",
        description="The individual people behind one data quality state, so "
                    "the underlying records can be corrected.",
        visualization="table",
        loader=load_quality_detail,
        columns=(
            Column("display_name", "Name"),
            Column("user_principal_name", "User"),
            Column("job_title", "Title"),
            Column("department", "Department"),
            Column("leader_attribute", "executiveLeader Value"),
            Column("leader_name", "Group Leader"),
        ),
        minimum_role=Role.VIEWER,
        hidden=True,
    ),
    ReportDefinition(
        module=MODULE,
        key="hierarchy_health",
        title="Leadership Data Quality",
        description="Active Directory records that need correcting: accounts "
                    "with no executiveLeader value, values naming somebody "
                    "with no account, and groups whose leader could not be "
                    "matched. Select an issue to see the records.",
        visualization="table",
        loader=load_hierarchy_health,
        columns=(
            Column("issue", "Issue",
                   drill_to="quality_detail", drill_key="state_code"),
            Column("detail", "What To Do"),
            Column("people", "People", "number"),
        ),
        kpis=(
            KpiTile("issues", "Issues Found", higher_is_better=False),
            KpiTile("affected", "Records To Correct", higher_is_better=False),
            KpiTile("people", "People Collected"),
        ),
        minimum_role=Role.ANALYST,
    ),
)
