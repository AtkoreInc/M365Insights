"""Directory lookups shared by the Teams Voice collectors (ADR-0009).

Call records and PSTN logs identify people by object id only. Reports group
by office location ("site") and department, so the collectors need every
user's directory attributes. Reading the whole directory once - a handful of
999-row pages - is far cheaper than one lookup per caller, and the same read
also carries each user's assigned service plans for the licence report.

The read is cached in memory for a few hours, so one collection run (which
touches several collectors and many days) reads the directory once.
"""
from __future__ import annotations

import logging
import time
from typing import Any

log = logging.getLogger(__name__)

_SELECT = ("id,displayName,userPrincipalName,accountEnabled,department,"
           "officeLocation,usageLocation,assignedPlans")

CACHE_SECONDS = 4 * 3600

# Service plan ids used only when subscribedSkus cannot be read. The names are
# read from the tenant first so a new calling-plan SKU is picked up without a
# code change.
_FALLBACK_PLANS = {
    "4828c8ec-dc2e-4779-b502-87ac9ce28ab7": "MCOEV",
    "4ed3ff63-69d7-4fb7-b984-5aec7f605ca8": "MCOPSTN1",
    "5a10155d-f5c1-411a-a8ec-e99aae125390": "MCOPSTN2",
    "505e180f-f7e0-4b65-91d4-00d670bbd18c": "MCOPSTNC",
}

# Friendly names for the plans people recognise. Anything else starting
# MCOPSTN is still a calling plan and shows its raw name.
_PLAN_LABELS = {
    "MCOPSTN1": "Domestic",
    "MCOPSTN2": "Domestic and International",
    "MCOPSTN5": "Domestic (120 min)",
    "MCOPSTN8": "Domestic (120 min)",
    "MCOPSTN_5": "Domestic (120 min)",
    "MCOPSTNEAU2": "Domestic (Australia)",
}

_cache: dict[str, Any] = {"at": 0.0, "users": None, "plans": None}


def reset_cache() -> None:
    _cache.update(at=0.0, users=None, plans=None)


def _plan_names(client: Any) -> dict[str, str]:
    names = dict(_FALLBACK_PLANS)
    try:
        for sku in client.get_paged("subscribedSkus"):
            for plan in sku.get("servicePlans") or []:
                plan_id = str(plan.get("servicePlanId") or "").lower()
                if plan_id and plan.get("servicePlanName"):
                    names[plan_id] = plan["servicePlanName"]
    except Exception as exc:  # noqa: BLE001 - fall back to the known ids
        log.warning("Could not read subscribed SKUs (%s); using known Teams "
                    "Phone plan ids only", exc)
    return names


def classify(user: dict[str, Any], plan_names: dict[str, str]) -> dict[str, Any]:
    """Teams Phone, calling plan and Communications Credits from a user's
    enabled service plans.

    MCOEV_VIRTUALUSER is the free resource account licence, not Teams Phone.
    """
    teams_phone = False
    credits = False
    plans: list[str] = []
    for assigned in user.get("assignedPlans") or []:
        if str(assigned.get("capabilityStatus") or "").lower() != "enabled":
            continue
        name = plan_names.get(str(assigned.get("servicePlanId") or "").lower(), "")
        if name.startswith("MCOEV") and name != "MCOEV_VIRTUALUSER":
            teams_phone = True
        elif name == "MCOPSTNC":
            credits = True
        elif name.startswith("MCOPSTN"):
            label = _PLAN_LABELS.get(name, name)
            if label not in plans:
                plans.append(label)
    return {"teams_phone": teams_phone, "calling_plan": ", ".join(plans) or None,
            "comms_credits": credits}


def load(client: Any) -> dict[str, Any]:
    """Every user keyed by lowercased object id, plus the plan name map."""
    if _cache["users"] is not None and time.time() - _cache["at"] < CACHE_SECONDS:
        return {"users": _cache["users"], "plans": _cache["plans"]}
    users: dict[str, dict[str, Any]] = {}
    for user in client.get_paged(f"users?$select={_SELECT}&$top=999"):
        if user.get("id"):
            users[str(user["id"]).lower()] = user
    plans = _plan_names(client)
    log.info("Read %s directory user(s) for Teams Voice", len(users))
    _cache.update(at=time.time(), users=users, plans=plans)
    return {"users": users, "plans": plans}


def lookup(directory: dict[str, Any] | None, user_id: Any) -> dict[str, Any]:
    if not directory or not user_id:
        return {}
    return directory["users"].get(str(user_id).lower(), {})
