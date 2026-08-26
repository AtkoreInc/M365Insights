"""Configuration.

ADR-0004: secrets and certificates are never committed to source control and
never written to configuration files in the repository. They are supplied to
the runtime through a secret store or protected environment configuration.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # Load .env for local development. Optional in deployed environments,
    from dotenv import load_dotenv  # where configuration comes from the host.
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:  # pragma: no cover
    pass


def _list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [v.strip() for v in raw.split(",") if v.strip()]


VENDOR_ASSETS = ("bootstrap.min.css", "bootstrap.bundle.min.js",
                 "chart.umd.min.js")


def missing_vendor_assets() -> list[str]:
    """The deployment server has no internet access, so these are served
    locally. Absent files mean unstyled pages and no charts."""
    vendor_dir = Path(__file__).resolve().parent / "static" / "vendor"
    return [name for name in VENDOR_ASSETS if not (vendor_dir / name).is_file()]


@dataclass
class Config:
    secret_key: str = field(default_factory=lambda: os.environ.get("SECRET_KEY", ""))
    database_path: str = field(
        default_factory=lambda: os.environ.get("DATABASE_PATH", "data/m365insights.db")
    )
    # Served under a path prefix by the deployment gateway. Usually detected
    # from the proxy headers; set explicitly only if the gateway sends none.
    url_prefix: str = field(default_factory=lambda: os.environ.get("URL_PREFIX", ""))
    # False for plain-http intranet deployments, or the browser withholds the
    # session cookie and sign-in loops.
    session_cookie_secure: bool = field(
        default_factory=lambda: os.environ.get(
            "SESSION_COOKIE_SECURE", "false").lower() == "true")

    tenant_id: str = field(default_factory=lambda: os.environ.get("TENANT_ID", ""))

    # Identity 1 - portal sign-in (delegated)
    portal_client_id: str = field(
        default_factory=lambda: os.environ.get("PORTAL_CLIENT_ID", ""))
    portal_client_secret: str = field(
        default_factory=lambda: os.environ.get("PORTAL_CLIENT_SECRET", ""))
    redirect_uri: str = field(
        default_factory=lambda: os.environ.get(
            "REDIRECT_URI", "http://localhost:5000/auth/callback"))

    # Identity 2 - data collection (application)
    collection_client_id: str = field(
        default_factory=lambda: os.environ.get("COLLECTION_CLIENT_ID", ""))
    collection_client_secret: str = field(
        default_factory=lambda: os.environ.get("COLLECTION_CLIENT_SECRET", ""))
    collection_cert_path: str = field(
        default_factory=lambda: os.environ.get("COLLECTION_CERT_PATH", ""))
    collection_cert_thumbprint: str = field(
        default_factory=lambda: os.environ.get("COLLECTION_CERT_THUMBPRINT", ""))

    # Role groups (Entra ID object IDs)
    viewer_groups: list[str] = field(default_factory=lambda: _list("VIEWER_GROUPS"))
    analyst_groups: list[str] = field(default_factory=lambda: _list("ANALYST_GROUPS"))
    admin_groups: list[str] = field(default_factory=lambda: _list("ADMIN_GROUPS"))

    # --- Email distribution (ADR-0006) ---
    smtp_host: str = field(default_factory=lambda: os.environ.get("SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: int(os.environ.get("SMTP_PORT", "25")))
    smtp_from: str = field(default_factory=lambda: os.environ.get("SMTP_FROM", ""))
    smtp_from_name: str = field(
        default_factory=lambda: os.environ.get("SMTP_FROM_NAME", "M365 Insights Portal"))
    smtp_use_tls: bool = field(
        default_factory=lambda: os.environ.get("SMTP_USE_TLS", "false").lower() == "true")
    smtp_require_tls: bool = field(
        default_factory=lambda: os.environ.get("SMTP_REQUIRE_TLS", "false").lower() == "true")
    smtp_username: str = field(default_factory=lambda: os.environ.get("SMTP_USERNAME", ""))
    smtp_password: str = field(default_factory=lambda: os.environ.get("SMTP_PASSWORD", ""))
    max_attachment_mb: int = field(
        default_factory=lambda: int(os.environ.get("MAX_ATTACHMENT_MB", "10")))
    portal_base_url: str = field(
        default_factory=lambda: os.environ.get("PORTAL_BASE_URL", ""))
    # Reporting data names employees, so it must not leave approved domains.
    allowed_recipient_domains: list[str] = field(
        default_factory=lambda: _list("ALLOWED_RECIPIENT_DOMAINS") or ["atkore.com"])
    # Per-user detail reports are blocked from free-text email unless this is
    # explicitly enabled with Security and Compliance approval (ADR-0004).
    allow_detail_email: bool = field(
        default_factory=lambda: os.environ.get("ALLOW_DETAIL_EMAIL", "false").lower() == "true")

    # Platform behaviour
    schedule_timezone: str = field(
        default_factory=lambda: os.environ.get("SCHEDULE_TIMEZONE", "America/Chicago"))
    relook_days: int = field(
        default_factory=lambda: int(os.environ.get("RELOOK_DAYS", "7")))
    scheduler_enabled: bool = field(
        default_factory=lambda: os.environ.get("SCHEDULER_ENABLED", "true").lower() == "true")
    demo_mode: bool = field(
        default_factory=lambda: os.environ.get("DEMO_MODE", "false").lower() == "true")

    @property
    def collection_configured(self) -> bool:
        """Collection is independent of portal sign-in: the unattended
        identity works before the sign-in app registration exists."""
        return bool(
            self.tenant_id
            and self.collection_client_id
            and (self.collection_cert_path or self.collection_client_secret)
        )

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def resolved_database_path(self) -> str:
        """Relative paths resolve against the app folder, never the process
        working directory, so data is always written inside the app."""
        path = Path(self.database_path)
        if path.is_absolute():
            return str(path)
        return str((Path(__file__).resolve().parents[1] / path).resolve())

    def validate(self) -> list[str]:
        """Returns a list of configuration problems. Empty means ready."""
        problems: list[str] = []
        if not self.secret_key:
            problems.append("SECRET_KEY is not set")
        if not self.smtp_host:
            problems.append("SMTP_HOST is not set; email delivery is disabled")
        if self.smtp_host and not self.smtp_from:
            problems.append("SMTP_FROM is not set; email delivery is disabled")
        missing = missing_vendor_assets()
        if missing:
            problems.append(
                "Front-end assets are missing from static/vendor ("
                + ", ".join(missing)
                + "). Run: python scripts/fetch_vendor.py from a machine with "
                  "internet access, or pages will render unstyled.")
        if self.email_configured and not self.portal_base_url:
            problems.append(
                "PORTAL_BASE_URL is not set; emailed reports will not include "
                "a link back to the portal")
        if not self.collection_configured:
            problems.append(
                "Graph collection is not configured (TENANT_ID, "
                "COLLECTION_CLIENT_ID and a credential are required)")
        if self.demo_mode:
            return problems
        if not self.tenant_id:
            problems.append("TENANT_ID is not set")
        if not self.portal_client_id:
            problems.append("PORTAL_CLIENT_ID is not set")
        if not self.collection_client_id:
            problems.append("COLLECTION_CLIENT_ID is not set")
        if not (self.collection_cert_path or self.collection_client_secret):
            problems.append(
                "No collection credential configured "
                "(COLLECTION_CERT_PATH preferred, or COLLECTION_CLIENT_SECRET)")
        if not any([self.viewer_groups, self.analyst_groups, self.admin_groups]):
            problems.append("No role groups configured; no user will have access")
        return problems
