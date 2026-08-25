"""Report distribution.

ADR-0006: distribution renders a report through the shared reporting and
export engines and delivers it. It never re-implements either.

DEVIATION FROM ADR-0006, RECORDED DELIBERATELY
----------------------------------------------
ADR-0006 specifies recipients as Entra ID users or groups resolved at send
time, so that authorization applies to delivery. This implementation also
permits free-text addresses, which cannot be role-resolved. Three guardrails
substitute for that control:

  1. Recipient domains are restricted by configuration.
  2. A subscription's send_as_role can never exceed the owner's role at
     creation time, so scheduling cannot escalate access.
  3. Reports above VIEWER (per-user detail) are blocked from free-text
     delivery unless explicitly allowed by configuration.

This should be ratified or overturned in a superseding ADR.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from ..auth.roles import Role
from ..export.engine import export
from ..reporting.definitions import registry as report_registry
from ..reporting.engine import ReportEngine
from ..storage.db import Database
from ..storage.repositories import utcnow
from .mailer import Attachment, DeliveryError, Mailer, parse_recipients, validate_recipients

log = logging.getLogger(__name__)

CADENCES = ("daily", "weekly", "monthly")
DELIVERY_MODES = ("attachment", "link")

_SUBSCRIPTION_COLUMNS = (
    "report_name", "recipients", "export_format", "delivery_mode", "cadence",
    "hour_local", "day_of_week", "day_of_month", "owner_email", "owner_name",
    "send_as_role", "enabled", "created_utc",
)


@dataclass
class SendResult:
    ok: bool
    detail: str
    recipients: list[str]


class SubscriptionRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, **fields) -> int:
        fields.setdefault("created_utc", utcnow())
        cols = [c for c in _SUBSCRIPTION_COLUMNS if c in fields]
        with self.db.write() as conn:
            cur = conn.execute(
                f"INSERT INTO report_subscription ({', '.join(cols)})"
                f" VALUES ({', '.join('?' for _ in cols)})",
                tuple(fields[c] for c in cols),
            )
            return int(cur.lastrowid)

    def all(self) -> list[dict]:
        return self.db.query(
            "SELECT * FROM report_subscription ORDER BY report_name, id")

    def enabled(self) -> list[dict]:
        return self.db.query(
            "SELECT * FROM report_subscription WHERE enabled = 1 ORDER BY id")

    def get(self, subscription_id: int) -> dict | None:
        return self.db.query_one(
            "SELECT * FROM report_subscription WHERE id = ?", (subscription_id,))

    def set_enabled(self, subscription_id: int, enabled: bool) -> None:
        with self.db.write() as conn:
            conn.execute("UPDATE report_subscription SET enabled = ? WHERE id = ?",
                         (1 if enabled else 0, subscription_id))

    def delete(self, subscription_id: int) -> None:
        with self.db.write() as conn:
            conn.execute("DELETE FROM report_subscription WHERE id = ?",
                         (subscription_id,))

    def record_send(self, subscription_id: int, outcome: str) -> None:
        with self.db.write() as conn:
            conn.execute(
                "UPDATE report_subscription SET last_sent_utc = ?, last_outcome = ?"
                " WHERE id = ?", (utcnow(), outcome, subscription_id))


class DeliveryLogRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def record(self, **fields) -> None:
        fields.setdefault("sent_utc", utcnow())
        cols = list(fields)
        with self.db.write() as conn:
            conn.execute(
                f"INSERT INTO delivery_log ({', '.join(cols)})"
                f" VALUES ({', '.join('?' for _ in cols)})",
                tuple(fields[c] for c in cols),
            )

    def recent(self, limit: int = 50) -> list[dict]:
        return self.db.query(
            "SELECT * FROM delivery_log ORDER BY id DESC LIMIT ?", (limit,))


def is_due(subscription: dict, now: datetime, last_sent: datetime | None) -> bool:
    """Cadence check evaluated in the configured business time zone."""
    if now.hour < subscription["hour_local"]:
        return False
    if last_sent and last_sent.date() == now.date():
        return False

    cadence = subscription["cadence"]
    if cadence == "daily":
        return True
    if cadence == "weekly":
        return now.weekday() == (subscription["day_of_week"] or 0)
    if cadence == "monthly":
        return now.day == (subscription["day_of_month"] or 1)
    return False


class DistributionService:
    def __init__(self, db: Database, engine: ReportEngine, mailer: Mailer,
                 *, portal_base_url: str = "",
                 allowed_domains: list[str] | None = None,
                 allow_detail_to_free_text: bool = False,
                 timezone_name: str = "America/Chicago") -> None:
        self.db = db
        self.engine = engine
        self.mailer = mailer
        self.portal_base_url = portal_base_url.rstrip("/")
        self.allowed_domains = allowed_domains or []
        self.allow_detail_to_free_text = allow_detail_to_free_text
        self.timezone_name = timezone_name
        self.subscriptions = SubscriptionRepository(db)
        self.log = DeliveryLogRepository(db)

    # --- authorization -------------------------------------------------

    def check_permitted(self, definition, send_as: Role,
                        actor_role: Role) -> list[str]:
        """Guardrails standing in for ADR-0006 recipient role resolution."""
        problems = []
        if actor_role < definition.minimum_role:
            problems.append(
                f"Your role ({actor_role.name}) cannot access {definition.title}")
        if send_as > actor_role:
            problems.append(
                "A subscription cannot send at a higher role than its owner")
        if definition.minimum_role > Role.VIEWER and not self.allow_detail_to_free_text:
            problems.append(
                f"{definition.title} contains per-user detail and cannot be "
                f"emailed to free-text addresses. Enable "
                f"ALLOW_DETAIL_EMAIL only with Security and Compliance approval."
            )
        return problems

    # --- sending -------------------------------------------------------

    def send_report(self, report_name: str, recipients_raw: str, fmt: str,
                    *, actor_role: Role, actor_email: str | None = None,
                    period: str | None = None, subscription_id: int | None = None,
                    trigger_type: str = "on_demand",
                    delivery_mode: str = "attachment",
                    note: str = "") -> SendResult:
        try:
            definition = report_registry.get(report_name)
        except KeyError:
            return SendResult(False, f"Unknown report: {report_name}", [])

        recipients = parse_recipients(recipients_raw)
        problems = validate_recipients(recipients, self.allowed_domains)
        problems += self.check_permitted(definition, actor_role, actor_role)
        if problems:
            self._record(subscription_id, definition, None, fmt, recipients,
                         trigger_type, actor_email, "rejected", "; ".join(problems))
            return SendResult(False, "; ".join(problems), recipients)

        try:
            payload = self.engine.render(definition, actor_role, period)
            freshness = payload["freshness"]
            content, filename, mimetype = export(payload, fmt)

            attachment = None
            if delivery_mode == "attachment":
                attachment = Attachment(content, filename, mimetype)

            subject = self._subject(definition, freshness)
            html, text = self._body(definition, payload, delivery_mode, note)
            message = self.mailer.build_message(recipients, subject, html, text,
                                                attachment)
            self.mailer.send(message)

            detail = f"Sent {fmt.upper()} to {len(recipients)} recipient(s)"
            self._record(subscription_id, definition,
                         freshness.reporting_period, fmt, recipients,
                         trigger_type, actor_email, "success", detail)
            if subscription_id:
                self.subscriptions.record_send(subscription_id, "success")
            log.info("Delivered %s to %s recipient(s)", report_name, len(recipients))
            return SendResult(True, detail, recipients)

        except (DeliveryError, PermissionError, Exception) as exc:
            detail = str(exc)
            self._record(subscription_id, definition, period, fmt, recipients,
                         trigger_type, actor_email, "failed", detail)
            if subscription_id:
                self.subscriptions.record_send(subscription_id, "failed")
            log.exception("Delivery failed for %s", report_name)
            return SendResult(False, detail, recipients)

    def _record(self, subscription_id, definition, period, fmt, recipients,
                trigger_type, actor_email, outcome, detail) -> None:
        self.log.record(
            subscription_id=subscription_id,
            report_name=definition.name,
            reporting_period=period,
            export_format=fmt,
            recipients=", ".join(recipients)[:2000],
            recipient_count=len(recipients),
            trigger_type=trigger_type,
            actor_email=actor_email,
            outcome=outcome,
            detail=(detail or "")[:2000],
        )

    def _subject(self, definition, freshness) -> str:
        period = getattr(freshness, "reporting_period", None) or "latest"
        return f"{definition.title} - {period}"

    def _body(self, definition, payload, delivery_mode: str,
              note: str) -> tuple[str, str]:
        freshness = payload["freshness"]
        kpis = payload.get("kpis") or []
        link = (f"{self.portal_base_url}/reports/"
                f"{definition.module}/{definition.key}") if self.portal_base_url else ""

        flags = []
        if getattr(freshness, "provisional", False):
            flags.append("This period is provisional - Microsoft restates recent "
                         "reporting periods, so these figures may change.")
        if getattr(freshness, "stale", False):
            flags.append("Collection has not run recently; this data may be stale.")
        if getattr(freshness, "pseudonymized", False):
            flags.append("User identifiers are concealed by tenant privacy settings.")

        kpi_html = "".join(
            f'<td style="padding:0 24px 0 0;">'
            f'<div style="font:12px Segoe UI,Arial;color:#666;'
            f'text-transform:uppercase;">{k["label"]}</div>'
            f'<div style="font:600 26px Segoe UI,Arial;color:#1F3864;">'
            f'{k["value"]}</div></td>'
            for k in kpis
        )
        flags_html = "".join(
            f'<p style="font:13px Segoe UI,Arial;color:#8a6d3b;'
            f'background:#fcf8e3;padding:8px 12px;border-radius:4px;">{f}</p>'
            for f in flags
        )
        note_html = (f'<p style="font:14px Segoe UI,Arial;color:#333;">'
                     f'{note}</p>') if note else ""
        link_html = (f'<p style="font:14px Segoe UI,Arial;">'
                     f'<a href="{link}" style="color:#2E75B6;">View in the '
                     f'M365 Insights Portal</a></p>') if link else ""
        attach_html = (
            '<p style="font:14px Segoe UI,Arial;color:#333;">'
            'The full report is attached.</p>'
            if delivery_mode == "attachment" else
            '<p style="font:14px Segoe UI,Arial;color:#333;">'
            'Open the portal to view the full report.</p>'
        )

        html = f"""<html><body style="margin:0;padding:24px;background:#f5f5f5;">
<div style="max-width:680px;margin:auto;background:#fff;padding:28px;
            border-radius:6px;border:1px solid #e6e6e6;">
  <h1 style="font:600 20px Segoe UI,Arial;color:#1F3864;margin:0 0 4px;">
    {definition.title}</h1>
  <p style="font:13px Segoe UI,Arial;color:#666;margin:0 0 20px;">
    Period {getattr(freshness, 'reporting_period', None) or 'n/a'}
    &middot; collected {getattr(freshness, 'collected_utc', None) or 'never'}</p>
  {note_html}
  {f'<table><tr>{kpi_html}</tr></table>' if kpi_html else ''}
  {attach_html}
  {link_html}
  {flags_html}
  <hr style="border:none;border-top:1px solid #eee;margin:24px 0 12px;">
  <p style="font:12px Segoe UI,Arial;color:#999;margin:0;">
    Atkore International &middot; Infrastructure Operations &middot;
    M365 Insights Portal</p>
</div></body></html>"""

        text_lines = [
            definition.title,
            f"Period {getattr(freshness, 'reporting_period', None) or 'n/a'}"
            f" - collected {getattr(freshness, 'collected_utc', None) or 'never'}",
            "",
        ]
        if note:
            text_lines += [note, ""]
        text_lines += [f"{k['label']}: {k['value']}" for k in kpis]
        if kpis:
            text_lines.append("")
        text_lines.append("The full report is attached."
                          if delivery_mode == "attachment"
                          else "Open the portal to view the full report.")
        if link:
            text_lines += ["", link]
        if flags:
            text_lines += [""] + flags
        text_lines += ["", "Atkore International - Infrastructure Operations",
                       "M365 Insights Portal"]

        return html, "\n".join(text_lines)

    # --- scheduled run -------------------------------------------------

    def run_due_subscriptions(self) -> str:
        """Scheduler entry point for the ADR-0006 distribution job type."""
        try:
            from zoneinfo import ZoneInfo
            now = datetime.now(ZoneInfo(self.timezone_name))
        except Exception:
            now = datetime.now()

        sent = skipped = failed = 0
        for subscription in self.subscriptions.enabled():
            last_sent = None
            if subscription["last_sent_utc"]:
                try:
                    last_sent = datetime.strptime(
                        subscription["last_sent_utc"], "%Y-%m-%dT%H:%M:%SZ")
                except ValueError:
                    last_sent = None

            if not is_due(subscription, now, last_sent):
                skipped += 1
                continue

            result = self.send_report(
                subscription["report_name"], subscription["recipients"],
                subscription["export_format"],
                actor_role=Role.parse(subscription["send_as_role"]),
                actor_email=subscription["owner_email"],
                subscription_id=subscription["id"],
                trigger_type="scheduled",
                delivery_mode=subscription["delivery_mode"],
            )
            if result.ok:
                sent += 1
            else:
                failed += 1
                self._notify_owner_of_failure(subscription, result.detail)

        return f"{sent} sent, {failed} failed, {skipped} not due"

    def _notify_owner_of_failure(self, subscription: dict, detail: str) -> None:
        """ADR-0006: failures notify the subscription owner, not only the log."""
        try:
            message = self.mailer.build_message(
                [subscription["owner_email"]],
                f"Report delivery failed - {subscription['report_name']}",
                f"<p style='font:14px Segoe UI,Arial;'>A scheduled report you own "
                f"failed to send.</p><p style='font:13px Segoe UI,Arial;"
                f"color:#a94442;'>{detail}</p>",
                f"A scheduled report you own failed to send.\n\n{detail}",
            )
            self.mailer.send(message)
        except Exception:
            log.exception("Could not notify owner of delivery failure")
