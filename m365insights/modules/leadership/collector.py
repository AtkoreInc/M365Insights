"""Executive leadership hierarchy collector.

ADR-0003: the module declares *what* to collect. The platform owns *how*.

The `executiveLeader` attribute is synced from Active Directory into Entra ID as
a directory extension, and read from Graph as:

    extension_{tenantSchemaExtensionAppId}_executiveLeader

Two things about the source are worth stating plainly, because they drive the
whole design:

  1. The value is a DISPLAY NAME, not a UPN or object id. It has to be resolved
     to a stable key before the hierarchy can be walked, and that resolution can
     legitimately fail - a renamed account, or two people with the same display
     name. Failures are recorded, never guessed at.

  2. Room and resource accounts carry the attribute too. They are excluded here
     rather than in the reports, so every consumer gets the same population.

Note on discovery: `getAvailableExtensionProperties` returns an empty list in
this tenant even though the property exists and is readable. The extension name
is therefore configured rather than discovered.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from m365insights.platform.graph.collector import CollectorDefinition

log = logging.getLogger(__name__)

TABLE = "org_user"

# The tenant's schema extension app id, with dashes removed. Override if the
# tenant schema extension app is ever re-provisioned.
LEADER_EXTENSION = os.environ.get(
    "ORG_LEADER_ATTRIBUTE",
    "extension_0d1a6d3b017f4e9e9a58fb6d758cd431_executiveLeader")

# Distinguishing people from service accounts, shared mailboxes, room and phone
# accounts. This rule comes from how the attribute is maintained: a PowerShell
# job walks the AD `manager` chain and writes executiveLeader for real people
# only. Non-people therefore never carry it.
#
# An account is treated as a person when ANY of these hold:
#
#   1. executiveLeader is populated - employees and contractors alike.
#   2. The account is named as someone else's leader - this is what keeps the
#      top of the chain, who by definition has no leader of their own.
#   3. employeeId is populated - a real employee whose attribute has not been
#      written yet, so a genuine gap is still reported rather than hidden.
#
# Anything failing all three - SAPServiceES1, kioskuser, Incident Management,
# conference rooms, reception phones - is excluded. Using any one signal alone
# would be wrong: employeeId by itself drops contractors, who have no employee
# number but do have a leader.

COLUMNS = (
    "reporting_period", "collected_utc", "run_id",
    "user_key", "object_id", "display_name", "user_principal_name",
    "department", "job_title", "account_enabled",
    "leader_name", "leader_key", "leader_resolution",
)


def _text(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    return text or None


# A small number of room and equipment mailboxes carry a stale executiveLeader
# value from before the population script was corrected. They are recognisable
# from their own department, which is set on the mailbox rather than inherited.
_RESOURCE_DEPARTMENTS = {"conference room", "room account", "equipment"}


def is_internal_account(record: dict[str, Any]) -> bool:
    """Reject guests outright. They are not part of the internal hierarchy."""
    upn = (_text(record.get("userPrincipalName")) or "").lower()
    return bool(upn) and "#ext#" not in upn


def is_resource_mailbox(record: dict[str, Any]) -> bool:
    """A room or equipment mailbox, even one carrying a stale leader value."""
    department = (_text(record.get("department")) or "").casefold()
    return department in _RESOURCE_DEPARTMENTS


def select_people(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the accounts that represent actual people. See the rule above.

    Requires the whole population, not one record at a time: signal 2 depends
    on knowing who is referenced as a leader anywhere in the directory.
    """
    internal = [r for r in records
                if is_internal_account(r) and not is_resource_mailbox(r)]

    referenced_leaders = {
        name.casefold()
        for name in (_text(r.get(LEADER_EXTENSION)) for r in internal)
        if name
    }

    people = []
    for record in internal:
        display_name = (_text(record.get("displayName")) or "").casefold()
        if (_text(record.get(LEADER_EXTENSION))
                or (display_name and display_name in referenced_leaders)
                or _text(record.get("employeeId"))):
            people.append(record)

    log.info("Directory: %s internal accounts, %s identified as people",
             len(internal), len(people))
    return people


def _endpoint() -> str:
    select = ",".join((
        "id", "displayName", "userPrincipalName", "department", "jobTitle",
        "accountEnabled", "userType", "employeeId", LEADER_EXTENSION,
    ))
    # userType filtering happens server side; the resource-account heuristics
    # cannot, so they run in looks_like_a_person above.
    return (f"users?$select={select}&$filter=userType eq 'Member'"
            f"&$top=999")


def fetch(client) -> list[dict[str, Any]]:
    """Page the whole directory. A partial read is a failed run (ADR-0003)."""
    return list(client.get_paged(_endpoint()))


def parse(raw: Any) -> list[dict]:
    """Shape directory records and resolve each leader name to a UPN.

    Resolution is a two-pass operation - build the display-name index from the
    full population first, then resolve - so it does not depend on the order
    Graph happens to return users in.
    """
    records = raw if isinstance(raw, list) else (raw or {}).get("value", [])
    people = select_people(records)

    # Display name -> set of candidate UPNs. A set, because display names are
    # not unique: this tenant has both "Dulfer, David" and "Dulfer, Dave".
    by_display_name: dict[str, set[str]] = {}
    for record in people:
        name = _text(record.get("displayName"))
        upn = _text(record.get("userPrincipalName"))
        if not name or not upn:
            continue
        # Only enabled accounts are candidates to BE a leader. A disabled
        # duplicate of a real person would otherwise make every reference to
        # that name ambiguous.
        if record.get("accountEnabled") is False:
            continue
        by_display_name.setdefault(name.casefold(), set()).add(upn.lower())

    rows: list[dict] = []
    for record in people:
        upn = _text(record.get("userPrincipalName"))
        if not upn:
            continue

        leader_name = _text(record.get(LEADER_EXTENSION))
        leader_key = None
        if not leader_name:
            resolution = "no_value"
        else:
            candidates = by_display_name.get(leader_name.casefold(), set())
            # A leader who names themselves would create a self-loop and hang
            # any recursive walk. Treated as no leader.
            candidates = {c for c in candidates if c != upn.lower()}
            if len(candidates) == 1:
                leader_key = next(iter(candidates))
                resolution = "ok"
            elif not candidates:
                resolution = "not_found"
            else:
                resolution = "ambiguous"

        row = {column: None for column in COLUMNS}
        row.update({
            "user_key": upn.lower(),
            "object_id": _text(record.get("id")),
            "display_name": _text(record.get("displayName")),
            "user_principal_name": upn,
            "department": _text(record.get("department")),
            "job_title": _text(record.get("jobTitle")),
            "account_enabled": 1 if record.get("accountEnabled") else 0,
            "leader_name": leader_name,
            "leader_key": leader_key,
            "leader_resolution": resolution,
        })
        rows.append(row)

    unresolved = sum(1 for r in rows if r["leader_resolution"] in
                     ("not_found", "ambiguous"))
    if unresolved:
        log.warning(
            "%s of %s directory records name a leader that could not be "
            "resolved to a single account", unresolved, len(rows))
    return rows


DEFINITION = CollectorDefinition(
    module="leadership",
    dataset="org_user",
    graph_endpoint=_endpoint(),
    graph_version="v1.0",
    # Directory read for the hierarchy. New application permission beyond
    # Reports.Read.All, admin-consented (ADR-0004).
    permissions=("User.Read.All",),
    period="current",
    schedule="daily",
    key_fields=("reporting_period", "user_key"),
    retention="directory",
    table=TABLE,
    columns=COLUMNS,
    parser=parse,
    fetcher=fetch,
    # Current directory state, not a restated usage measurement.
    relook_days=0,
)
