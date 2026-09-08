"""Leadership hierarchy derived from Entra ID group membership.

ADR-0003: the module declares *what* to collect. The platform owns *how*.

Atkore maintains a dynamic group per executive leader, named:

    <Leader Name> - Full Team Employees Only

These are a far better source than the `executiveLeader` directory attribute:

  * Membership is authoritative - object ids, not display names matched as
    strings. No ambiguity between "Dulfer, David" and "Dulfer, Dave".
  * The rules are dynamic, so the collected hierarchy tracks joiners, leavers
    and moves without anything else being updated.
  * The group defines the population, which removes the service-account and
    room-mailbox problem entirely: those are simply not members.

**The hierarchy is derived from set containment, not from a leader attribute.**
Each group holds a leader's *entire* downstream organisation, so if Dulfer's
team is a strict subset of Stampfel's, Stampfel is above Dulfer. A leader's
immediate parent is the smallest team that properly contains theirs. This is
self-correcting: it cannot disagree with the membership it is derived from.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any

from m365insights.platform.graph.collector import CollectorDefinition

log = logging.getLogger(__name__)

TABLE = "org_group_member"

# Matches "David Dulfer - Full Team Employees Only" and captures the leader.
# Configurable because the convention is an Atkore one, not a Microsoft one.
GROUP_PATTERN = os.environ.get(
    "ORG_GROUP_PATTERN", r"^(?P<leader>.+?)\s*-\s*Full Team Employees Only\b")

# The marker phrase. Groups are matched on CONTAINING it rather than ending
# with it, so a group that is renamed, added or removed is picked up without a
# code change - which is the point of discovering them dynamically.
GROUP_MARKER = os.environ.get("ORG_GROUP_MARKER", "Full Team Employees Only")

# The executiveLeader directory extension, collected for VALIDATION ONLY. The
# hierarchy comes from group membership and never from this attribute; it is
# read so the Data Quality report can name the records that need correcting in
# Active Directory - people with no value, or a value naming somebody who no
# longer has an account.
LEADER_ATTRIBUTE = os.environ.get(
    "ORG_LEADER_ATTRIBUTE",
    "extension_0d1a6d3b017f4e9e9a58fb6d758cd431_executiveLeader")

# People to omit entirely - by name or UPN, comma separated. Intended for the
# top of the organisation, whose "team" is the whole company and whose row adds
# nothing to a per-leader comparison.
EXCLUDED = [e.strip().casefold()
            for e in os.environ.get("ORG_EXCLUDE_PEOPLE", "").split(",")
            if e.strip()]

COLUMNS = (
    "reporting_period", "collected_utc", "run_id",
    "leader_name", "leader_key", "leader_job_title",
    "user_key", "object_id", "display_name", "user_principal_name",
    "department", "job_title", "account_enabled", "leader_attribute",
)


def _text(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    return text or None


def leader_from_group_name(name: str) -> str | None:
    """Extract the leader from a group name.

    Takes the text immediately before the marker phrase, and only the part
    after the LAST separator preceding it. A group renamed with a prefix -
    "EMEA - Jane Doe - Full Team Employees Only" - still yields "Jane Doe"
    rather than the whole prefix.
    """
    match = re.match(GROUP_PATTERN, name or "", re.IGNORECASE)
    if not match:
        return None
    leader = _text(match.group("leader"))
    if leader and " - " in leader:
        leader = _text(leader.rsplit(" - ", 1)[-1])
    return leader


def _candidate_groups(client):
    """Groups whose name ends with the configured suffix.

    Tries the server-side filter first. `endsWith` is a Graph *advanced query*,
    served only with ConsistencyLevel: eventual and $count=true - without them
    it fails with Request_UnsupportedQuery, which reads like a permission error
    but is not.

    Falls back to listing groups and filtering here if the tenant rejects the
    advanced query anyway. That costs a few more requests but cannot be blocked
    by a query-shape restriction.
    """
    select = "id,displayName,membershipRule"
    marker = GROUP_MARKER.casefold()

    filtered = (f"groups?$select={select}"
                f"&$filter=endswith(displayName,'{GROUP_MARKER}')"
                f"&$count=true&$top=999")
    try:
        found = list(client.get_paged(filtered, advanced=True))
        if found:
            return found
        log.warning("No groups END with %r; listing all groups and matching "
                    "on the phrase anywhere in the name", GROUP_MARKER)
    except Exception as exc:  # noqa: BLE001 - any query failure falls back
        log.warning("Server-side group filter failed (%s); listing groups "
                    "and filtering locally instead", exc)

    # Local match on "contains", which also catches a group whose name has been
    # extended around the marker phrase.
    return [group for group in client.get_paged(f"groups?$select={select}&$top=999")
            if marker in (group.get("displayName") or "").casefold()]


def fetch(client) -> dict[str, Any]:
    """Read every leadership group and its transitive membership.

    `transitiveMembers` is used rather than `members` so nested groups are
    resolved by Graph. A partial read raises rather than yielding a short
    result (ADR-0003).
    """
    groups = [
        {
            "id": group.get("id"),
            "displayName": group.get("displayName"),
            "leader": leader_from_group_name(group.get("displayName") or ""),
            "isDynamic": bool(group.get("membershipRule")),
        }
        for group in _candidate_groups(client)
    ]
    groups = [g for g in groups if g["leader"]]

    log.info("Found %s leadership group(s)", len(groups))

    for group in groups:
        members = list(client.get_paged(
            f"groups/{group['id']}/transitiveMembers/microsoft.graph.user"
            f"?$select=id,displayName,userPrincipalName,department,jobTitle,"
            f"accountEnabled,{LEADER_ATTRIBUTE}&$top=999"))
        group["members"] = members
        log.info("  %s: %s member(s)", group["displayName"], len(members))

    # Leaders are not members of their own group, and most do not appear in any
    # other leader's group either - so their account has to be looked up in the
    # directory. Without this a leader's title is blank and their name falls
    # back to the group-name form.
    return {"groups": groups, "leaders": _lookup_leaders(client, groups)}


def _lookup_leaders(client, groups) -> list[dict[str, Any]]:
    """Directory records for the named leaders of each group.

    Searched by display name. Graph's $search on displayName covers both
    "Matthew Kline" and "Kline, Matthew" orderings, so one query per leader is
    enough; the strict name comparison in _is_same_person then confirms it.
    """
    records: list[dict[str, Any]] = []
    select = ("id,displayName,userPrincipalName,department,jobTitle,"
              f"accountEnabled,{LEADER_ATTRIBUTE}")
    for group in groups:
        leader = group.get("leader")
        if not leader:
            continue
        # Try EVERY name part, not just the longest: a directory that writes
        # "Reid, Steven" is only found by searching "Reid", and picking the
        # longest token searches "Steven" instead. That silently lost any
        # leader whose given name is longer than their surname.
        matched = None
        for query in sorted(_name_parts(leader), key=len, reverse=True):
            try:
                found = list(client.get_paged(
                    f"users?$select={select}"
                    f"&$filter=startswith(displayName,'{query}')"
                    f"&$count=true&$top=100", advanced=True))
            except Exception as exc:  # noqa: BLE001 - a failed lookup is not fatal
                log.info("Leader lookup for %r failed: %s", leader, exc)
                continue
            for record in found:
                if _is_same_person(leader, record.get("displayName") or ""):
                    matched = record
                    break
            if matched:
                break
        if matched:
            records.append(matched)
        else:
            log.warning("No directory account found for group leader %r", leader)
    log.info("Resolved %s of %s group leaders from the directory",
             len(records), len(groups))
    return records


def _name_parts(name: str) -> set[str]:
    """Comparable name tokens, order and punctuation independent.

    "Kline, Matthew" and "Matt Kline" share {kline}; the given names differ, so
    a prefix rule is applied separately.
    """
    return {part for part in re.split(r"[^A-Za-z]+", (name or "").casefold())
            if len(part) > 1}


def _is_same_person(group_name: str, account_name: str) -> bool:
    """Whether a group's leader name refers to this account.

    Requires every token of one name to be accounted for in the other, with a
    shortened given name (Matt / Matthew) allowed as a prefix match. Being
    strict here matters: a wrong match would attribute a whole organisation to
    the wrong person.
    """
    group_parts = _name_parts(group_name)
    account_parts = _name_parts(account_name)
    if not group_parts or not account_parts:
        return False
    if group_parts == account_parts:
        return True

    # Every group token must match an account token exactly, or be a prefix of
    # one (and vice versa for the shorter set).
    def covered(source: set[str], target: set[str]) -> bool:
        for token in source:
            if any(token == other or other.startswith(token)
                   or token.startswith(other) for other in target):
                continue
            return False
        return True

    # A surname must match exactly somewhere, so "Matt Kline" cannot match
    # "Matthew Klinesmith" on prefixes alone.
    shared_exactly = group_parts & account_parts
    if not shared_exactly:
        return False

    return covered(group_parts, account_parts) and covered(account_parts,
                                                           group_parts)


def _aliases() -> dict[str, str]:
    """Explicit group-name to UPN overrides, for names no rule can bridge.

    Prefix matching handles Matt/Matthew, but not Bill/William or Bob/Robert.
    Rather than guess at a nickname table - which risks attributing an entire
    organisation to the wrong person - unmatched leaders are reported, and this
    provides a precise override.

        ORG_LEADER_ALIASES=Bill Waltz=wwaltz@atkore.com,Bob Smith=rsmith@atkore.com
    """
    raw = os.environ.get("ORG_LEADER_ALIASES", "")
    mapping = {}
    for entry in raw.split(","):
        if "=" in entry:
            name, _, upn = entry.partition("=")
            if name.strip() and upn.strip():
                mapping[name.strip().casefold()] = upn.strip().lower()
    return mapping


def _match_leader_account(leader: str, people: dict[str, dict[str, Any]],
                          team: set[str]) -> str | None:
    """Find the account for a group's named leader.

    Searches that leader's own team first: a leader is a member of their own
    group, so this both narrows the search and prevents matching a same-named
    person elsewhere in the company.
    """
    override = _aliases().get(leader.casefold())
    if override:
        if override in people:
            return override
        log.warning("ORG_LEADER_ALIASES maps %r to %s, which is not a member "
                    "of any leadership group", leader, override)
        return None

    for scope in (team, set(people)):
        matches = [key for key in scope
                   if _is_same_person(leader,
                                      _text(people[key].get("displayName")) or "")]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            log.warning("Group leader %r matches %s accounts; not resolved",
                        leader, len(matches))
            return None
    log.warning("Group leader %r has no matching account", leader)
    return None


def _is_excluded(record: dict[str, Any]) -> bool:
    """Whether this person is omitted from leadership reporting entirely."""
    if not EXCLUDED:
        return False
    name = (_text(record.get("displayName")) or "").casefold()
    upn = (_text(record.get("userPrincipalName")) or "").casefold()
    for entry in EXCLUDED:
        if entry in (name, upn):
            return True
        # Also match a name written the other way round, so "Bill Waltz" in
        # configuration finds an account named "Waltz, Bill".
        if name and _name_parts(entry) == _name_parts(name):
            return True
    return False


def _derive_parents(teams: dict[str, set[str]]) -> dict[str, str | None]:
    """Immediate parent of each team, from strict set containment.

    A team's parent is the *smallest* team that strictly contains it. Teams of
    identical membership cannot be ordered and are treated as siblings rather
    than guessing at a direction.
    """
    parents: dict[str, str | None] = {}
    for leader, members in teams.items():
        candidates = [
            (len(other_members), other_leader)
            for other_leader, other_members in teams.items()
            if other_leader != leader
            and members < other_members  # strict superset
        ]
        parents[leader] = min(candidates)[1] if candidates else None
    return parents


def parse(raw: Any) -> list[dict]:
    """One row per person per leadership group.

    No hierarchy is derived here. The groups are maintained upstream so that
    each already contains exactly the people to report under that leader, so
    the portal reads membership directly rather than inferring reporting lines
    from set containment. A person in several groups appears once per group,
    which is what makes "how many people under this leader" answerable without
    any recursion.
    """
    payload = raw if isinstance(raw, dict) else {"groups": []}
    groups = payload.get("groups", [])
    if not groups:
        log.warning("No leadership groups matched %r", GROUP_MARKER)
        return []

    # Every member of every group, so a leader's own account can be found even
    # though leaders are not members of their own group.
    everyone: dict[str, dict[str, Any]] = {}
    # Directory lookups first: a leader's own record is authoritative for their
    # display name and title, and most leaders appear in no group at all.
    for record in payload.get("leaders", []):
        upn = _text(record.get("userPrincipalName"))
        if upn and not _is_excluded(record):
            everyone.setdefault(upn.lower(), record)
    for group in groups:
        for member in group.get("members", []):
            upn = _text(member.get("userPrincipalName"))
            if upn and not _is_excluded(member):
                everyone.setdefault(upn.lower(), member)

    rows: list[dict] = []
    for group in groups:
        leader = group["leader"]
        if any(entry in (leader.casefold(),)
               or _name_parts(entry) == _name_parts(leader)
               for entry in EXCLUDED):
            log.info("Excluding leadership group for %r", leader)
            continue

        leader_record = None
        leader_key = _match_leader_account(leader, everyone, set(everyone))
        if leader_key:
            leader_record = everyone.get(leader_key)

        for member in group.get("members", []):
            upn = _text(member.get("userPrincipalName"))
            if not upn or _is_excluded(member):
                continue
            key = upn.lower()
            # A leader who does appear in their own group is not one of their
            # own direct reports.
            if leader_key and key == leader_key:
                continue

            row = {column: None for column in COLUMNS}
            row.update({
                "leader_name": (_text(leader_record.get("displayName"))
                                if leader_record else leader),
                "leader_key": leader_key,
                "leader_job_title": (_text(leader_record.get("jobTitle"))
                                     if leader_record else None),
                "user_key": key,
                "object_id": _text(member.get("id")),
                "display_name": _text(member.get("displayName")),
                "user_principal_name": upn,
                "department": _text(member.get("department")),
                "job_title": _text(member.get("jobTitle")),
                "account_enabled": 1 if member.get("accountEnabled", True) else 0,
                "leader_attribute": _text(member.get(LEADER_ATTRIBUTE)),
            })
            rows.append(row)

    leaders = {r["leader_name"] for r in rows}
    log.info("Group source: %s leader(s), %s membership row(s), %s distinct "
             "people", len(leaders), len(rows), len({r["user_key"] for r in rows}))
    return rows


DEFINITION = CollectorDefinition(
    module="leadership",
    dataset="org_group_member",
    graph_endpoint="groups (Full Team Employees Only) + transitiveMembers",
    graph_version="v1.0",
    # Group.Read.All for the groups and their membership; User.Read.All for the
    # member properties. Both application permissions, admin-consented
    # (ADR-0004).
    permissions=("Group.Read.All", "User.Read.All"),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "leader_name", "user_key"),
    retention="directory",
    table=TABLE,
    columns=COLUMNS,
    parser=parse,
    fetcher=fetch,
    relook_days=0,
)
