"""M365 Insights Portal application factory.

Implements ADR-0001's modular framework: shared platform services are created
once here, and each report domain registers as a Blueprint against them.
"""
from __future__ import annotations

import logging

from flask import Flask

from .config import Config
from .platform.auth.identity import CollectionIdentity, PortalIdentity
from .platform.graph.client import GraphClient
from .platform.graph.collector import CollectorService
from .platform.modules.registry import discover
from .platform.reporting.engine import ReportEngine
from .platform.scheduler.scheduler import Scheduler
from .platform.storage.db import Database

log = logging.getLogger(__name__)


def create_app(config: Config | None = None) -> Flask:
    config = config or Config()
    app = Flask(__name__)
    app.secret_key = config.secret_key or "dev-only-not-for-production"
    app.config["APP_CONFIG"] = config

    # Session hardening (ADR-0004: short-lived, server-side session cookie).
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=not config.demo_mode,
        PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
    )

    # --- Shared platform services (ADR-0001 "Build Once, Reuse Often") ---
    db = Database(config.database_path)
    db.migrate()
    app.config["DATABASE"] = db

    app.config["REPORT_ENGINE"] = ReportEngine(db, relook_days=config.relook_days)

    if not config.demo_mode:
        app.config["PORTAL_IDENTITY"] = PortalIdentity(
            config.tenant_id, config.portal_client_id,
            config.portal_client_secret, config.redirect_uri,
        )
        collection_identity = _build_collection_identity(config)
        app.config["COLLECTION_IDENTITY"] = collection_identity
        app.config["COLLECTOR_SERVICE"] = CollectorService(
            db,
            lambda version: GraphClient(collection_identity.token, version=version),
        )
    else:
        log.warning("DEMO_MODE is on: authentication and Graph collection are disabled")
        app.config["COLLECTOR_SERVICE"] = None

    scheduler = Scheduler(db)
    app.config["SCHEDULER"] = scheduler

    # --- Core blueprints ---
    from .platform.auth.views import bp as auth_bp
    from .platform.reporting.views import bp as portal_bp

    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(portal_bp)

    # --- Report modules ---
    discover(app)

    if config.scheduler_enabled and not config.demo_mode:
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
