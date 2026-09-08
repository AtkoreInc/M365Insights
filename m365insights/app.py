"""M365 Insights Portal application factory.

Implements ADR-0001's modular framework: shared platform services are created
once here, and each report domain registers as a Blueprint against them.
"""
from __future__ import annotations

import logging
import sys
import threading

from flask import Flask

from .config import Config
from .platform.auth.access import install_open_access
from .platform.auth.identity import CollectionIdentity, PortalIdentity
from .platform.distribution.mailer import Mailer
from .platform.distribution.service import DistributionService
from .platform.graph.client import GraphClient
from .platform.graph.collector import CollectorService
from .platform.modules.registry import discover
from .platform.reporting.engine import ReportEngine
from .platform.scheduler.scheduler import Scheduler
from .platform.storage.db import Database
from .platform.wsgi import PrefixMiddleware

log = logging.getLogger(__name__)


def _configure_logging() -> None:
    """Log to stdout/stderr only. A fixed log file would keep a handle open
    and cause file-lock errors when the app is redeployed."""
    if logging.getLogger().handlers:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)


def _fetch_vendor_assets(config: Config) -> None:
    """Download the front-end libraries if they are absent.

    They cannot be committed, so every fresh deployment folder starts without
    them and charts vanish with an on-page warning. Fetching them here means a
    redeploy does not need a manual follow-up step.

    Runs in a background thread and never raises: a host without outbound
    internet must still start normally, and the existing Health page warning
    already covers the case where the files stay missing.
    """
    from .config import missing_vendor_assets

    missing = missing_vendor_assets()
    if not missing or not config.vendor_auto_fetch:
        return

    def _run() -> None:
        try:
            import sys
            from pathlib import Path

            scripts = Path(__file__).resolve().parents[1] / "scripts"
            sys.path.insert(0, str(scripts))
            import fetch_vendor

            log.info("Front-end assets missing (%s); downloading",
                     ", ".join(missing))
            failures = fetch_vendor.download(missing, timeout=30, quiet=True)
            if failures:
                log.warning("Could not download front-end assets: %s",
                            "; ".join(f.strip() for f in failures))
            else:
                log.info("Front-end assets downloaded")
        except Exception:  # noqa: BLE001 - never block startup
            log.warning("Front-end asset download failed", exc_info=True)

    threading.Thread(target=_run, name="vendor-fetch", daemon=True).start()


def create_app(config: Config | None = None) -> Flask:
    _configure_logging()
    config = config or Config()
    app = Flask(__name__)
    app.secret_key = config.secret_key or "dev-only-not-for-production"
    app.config["APP_CONFIG"] = config

    # Session hardening (ADR-0004: short-lived, server-side session cookie).
    # SESSION_COOKIE_SECURE must be false when the portal is reached over
    # plain http (an intranet deployment without TLS), otherwise the browser
    # withholds the session cookie and sign-in silently loops.
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config.session_cookie_secure,
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
    )

    # Served under /apps/<slug>/ by the deployment gateway, not at the root.
    app.wsgi_app = PrefixMiddleware(app.wsgi_app, config.url_prefix)

    _fetch_vendor_assets(config)

    # --- Shared platform services (ADR-0001 "Build Once, Reuse Often") ---
    db = Database(config.resolved_database_path)
    db.migrate()
    app.config["DATABASE"] = db

    report_engine = ReportEngine(db, relook_days=config.relook_days)
    app.config["REPORT_ENGINE"] = report_engine

    # Distribution (ADR-0006). Absent SMTP configuration the portal runs
    # normally with email disabled rather than failing to start.
    if config.email_configured:
        mailer = Mailer(
            host=config.smtp_host, port=config.smtp_port,
            from_address=config.smtp_from,
            from_display_name=config.smtp_from_name,
            use_tls=config.smtp_use_tls, require_tls=config.smtp_require_tls,
            username=config.smtp_username, password=config.smtp_password,
            max_attachment_mb=config.max_attachment_mb,
        )
        app.config["MAILER"] = mailer
        app.config["DISTRIBUTION_SERVICE"] = DistributionService(
            db, report_engine, mailer,
            portal_base_url=config.portal_base_url,
            allowed_domains=config.allowed_recipient_domains,
            allow_detail_to_free_text=config.allow_detail_email,
            timezone_name=config.schedule_timezone,
        )
    else:
        log.warning("SMTP is not configured; email delivery is disabled")
        app.config["MAILER"] = None
        app.config["DISTRIBUTION_SERVICE"] = None

    # Portal sign-in and Graph collection are configured independently: the
    # collection identity is unattended and works before the sign-in app
    # exists, so real data can be collected while DEMO_MODE bypasses login.
    if config.demo_mode:
        log.warning("DEMO_MODE is on: portal sign-in is bypassed")
    elif config.open_access:
        # ADR-0007: no sign-in. Registered before the blueprints so every route,
        # including the module blueprints, sees an authorized session.
        install_open_access(
            app, config.open_access_role, config.open_access_label,
            owner_email=config.smtp_from,
        )
    else:
        app.config["PORTAL_IDENTITY"] = PortalIdentity(
            config.tenant_id, config.portal_client_id,
            config.portal_client_secret, config.redirect_uri,
        )

    if config.collection_configured:
        collection_identity = _build_collection_identity(config)
        app.config["COLLECTION_IDENTITY"] = collection_identity
        app.config["COLLECTOR_SERVICE"] = CollectorService(
            db,
            lambda version: GraphClient(collection_identity.token, version=version),
        )
    else:
        log.warning("Graph collection is not configured; no data will be collected")
        app.config["COLLECTION_IDENTITY"] = None
        app.config["COLLECTOR_SERVICE"] = None

    scheduler = Scheduler(db)
    app.config["SCHEDULER"] = scheduler

    # --- Core blueprints ---
    from .platform.auth.views import bp as auth_bp
    from .platform.distribution.views import bp as distribution_bp
    from .platform.reporting.views import bp as portal_bp

    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(portal_bp)
    app.register_blueprint(distribution_bp)

    # --- Report modules ---
    discover(app)

    # The distribution job runs hourly and sends only what is due, so each
    # subscription's configured hour is honoured without a per-subscription job.
    distribution = app.config.get("DISTRIBUTION_SERVICE")
    if distribution:
        from .platform.scheduler.scheduler import JobDefinition

        scheduler.register(JobDefinition(
            name="platform.distribution",
            job_type="distribution",
            func=distribution.run_due_subscriptions,
            interval_minutes=60,
        ))

    if config.scheduler_enabled:
        scheduler.start()

    return app


def _build_collection_identity(config: Config) -> CollectionIdentity:
    certificate = None
    if config.collection_cert_path:
        with open(config.collection_cert_path, "r", encoding="utf-8") as fh:
            certificate = {
                "private_key": fh.read(),
                "thumbprint": config.collection_cert_thumbprint,
            }
    return CollectionIdentity(
        config.tenant_id, config.collection_client_id,
        certificate=certificate,
        client_secret=config.collection_client_secret or None,
    )
