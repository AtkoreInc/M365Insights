"""SMTP delivery.

ADR-0006: server-side rendering and delivery, so that scheduled distribution
runs unattended. This is the only component in the platform that sends mail.
"""
from __future__ import annotations

import logging
import re
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

log = logging.getLogger(__name__)

# Deliberately permissive but structural: rejects the malformed input that
# causes silent delivery failures, without trying to fully validate RFC 5322.
_EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")

MAX_RECIPIENTS = 50


class DeliveryError(RuntimeError):
    pass


def parse_recipients(raw: str) -> list[str]:
    """Split and normalize a comma/semicolon/newline separated address list."""
    parts = [p.strip() for p in re.split(r"[,;\n]+", raw or "") if p.strip()]
    seen, out = set(), []
    for part in parts:
        addr = part.lower()
        if addr not in seen:
            seen.add(addr)
            out.append(addr)
    return out


def validate_recipients(addresses: list[str], allowed_domains: list[str]) -> list[str]:
    """Returns a list of problems. Empty means the list is safe to send to.

    Domain restriction is the guardrail that replaces ADR-0006's Entra ID
    group resolution when free-text addresses are permitted: reporting data
    describes named employees, so it must not leave approved domains.
    """
    problems: list[str] = []
    if not addresses:
        problems.append("No recipients provided")
    if len(addresses) > MAX_RECIPIENTS:
        problems.append(
            f"{len(addresses)} recipients exceeds the limit of {MAX_RECIPIENTS}")
    for addr in addresses:
        if not _EMAIL_RE.match(addr):
            problems.append(f"Not a valid email address: {addr}")
            continue
        if allowed_domains:
            domain = addr.rsplit("@", 1)[1]
            if not any(domain == d or domain.endswith("." + d)
                       for d in allowed_domains):
                problems.append(
                    f"{addr} is outside the approved domains "
                    f"({', '.join(allowed_domains)})")
    return problems


@dataclass
class Attachment:
    content: bytes
    filename: str
    mimetype: str


class Mailer:
    """Sends via an SMTP relay.

    The relay is expected to accept unauthenticated mail from the application
    host on the internal network. STARTTLS is attempted when offered and can be
    required by configuration.
    """

    def __init__(self, host: str, port: int = 25, from_address: str = "",
                 from_display_name: str = "M365 Insights Portal",
                 use_tls: bool = False, require_tls: bool = False,
                 username: str = "", password: str = "",
                 timeout: int = 60, max_attachment_mb: int = 10) -> None:
        self.host = host
        self.port = port
        self.from_address = from_address
        self.from_display_name = from_display_name
        self.use_tls = use_tls
        self.require_tls = require_tls
        self.username = username
        self._password = password
        self.timeout = timeout
        self.max_attachment_bytes = max_attachment_mb * 1024 * 1024

    def build_message(self, to: list[str], subject: str, html_body: str,
                      text_body: str,
                      attachment: Attachment | None = None) -> EmailMessage:
        message = EmailMessage()
        message["From"] = f"{self.from_display_name} <{self.from_address}>"
        message["To"] = ", ".join(to)
        message["Subject"] = subject
        message["Date"] = formatdate(localtime=True)
        message["Message-ID"] = make_msgid()
        # Scheduled mail should not trigger out-of-office storms.
        message["Auto-Submitted"] = "auto-generated"
        message["X-Auto-Response-Suppress"] = "All"

        message.set_content(text_body)
        message.add_alternative(html_body, subtype="html")

        if attachment:
            if len(attachment.content) > self.max_attachment_bytes:
                raise DeliveryError(
                    f"Attachment is {len(attachment.content) // 1024 // 1024} MB, "
                    f"over the {self.max_attachment_bytes // 1024 // 1024} MB limit. "
                    f"Send as a portal link instead."
                )
            maintype, _, subtype = attachment.mimetype.partition("/")
            message.add_attachment(attachment.content, maintype=maintype,
                                   subtype=subtype, filename=attachment.filename)
        return message

    def send(self, message: EmailMessage) -> None:
        try:
            with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as smtp:
                smtp.ehlo()
                if self.use_tls or self.require_tls:
                    if smtp.has_extn("starttls"):
                        smtp.starttls()
                        smtp.ehlo()
                    elif self.require_tls:
                        raise DeliveryError(
                            "SMTP_REQUIRE_TLS is set but the relay does not offer STARTTLS")
                if self.username:
                    smtp.login(self.username, self._password)
                smtp.send_message(message)
        except DeliveryError:
            raise
        except smtplib.SMTPException as exc:
            raise DeliveryError(f"SMTP delivery failed: {exc}") from exc
        except OSError as exc:
            raise DeliveryError(
                f"Could not reach the mail server {self.host}:{self.port} - {exc}"
            ) from exc

    def verify(self) -> tuple[bool, str]:
        """Connectivity check for the Health page."""
        try:
            with smtplib.SMTP(self.host, self.port, timeout=15) as smtp:
                smtp.ehlo()
                tls = "STARTTLS offered" if smtp.has_extn("starttls") else "no STARTTLS"
            return True, f"Connected to {self.host}:{self.port} ({tls})"
        except Exception as exc:
            return False, f"{self.host}:{self.port} unreachable - {exc}"
