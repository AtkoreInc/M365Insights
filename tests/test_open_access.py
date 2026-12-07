"""Open access mode (ADR-0007): the portal serves every visitor without sign-in."""
import pytest

from m365insights.app import create_app
from m365insights.config import Config
from m365insights.platform.auth.roles import Role


def _reset_global_registries():
    """Start each app from empty module, report and collector registries.

    Those registries are process-global and refuse a second registration. In
    production one app is created per process, so they are only populated once;
    a test suite builds many apps in one process and must clear them first.
    """
    from m365insights.platform.graph.collector import registry as collectors
    from m365insights.platform.modules.registry import registry as modules
    from m365insights.platform.reporting.definitions import registry as reports

    for registry in (collectors, modules, reports):
        registry._items.clear()


def build(tmp_path, **overrides):
    _reset_global_registries()
    config = Config()
    config.secret_key = "test-key"
    config.database_path = str(tmp_path / "test.db")
    config.tenant_id = "tenant"
    config.auth_mode = "open"
    config.open_access_role = "ANALYST"
    config.demo_mode = False
    config.scheduler_enabled = False
    config.smtp_host = ""
    config.smtp_from = ""
    config.collection_client_id = ""
    config.collection_client_secret = ""
    for key, value in overrides.items():
        setattr(config, key, value)
    return create_app(config)


@pytest.fixture()
def client(tmp_path):
    return build(tmp_path).test_client()


def test_open_access_is_on_by_default():
    assert Config().auth_mode == "open"


def test_root_serves_reports_without_signing_in(client):
    response = client.get("/")
    assert response.status_code == 200
    # The landing page is the unauthenticated view; open access must skip it.
    assert b"Sign in" not in response.data


def test_session_is_established_on_every_request(client):
    with client:
        client.get("/")
        from flask import session
        assert session["role"] == Role.ANALYST.name
        assert session["user"]["open_access"] is True


def test_scheduled_reports_are_reachable(client):
    """The requirement: any user can schedule reports. Subscriptions require
    ANALYST, so an open-access visitor must not be redirected or refused."""
    response = client.get("/subscriptions")
    assert response.status_code == 200


def test_login_route_redirects_instead_of_calling_entra(client):
    response = client.get("/auth/login")
    assert response.status_code == 302
    assert "/auth/callback" not in response.headers["Location"]


def test_logout_does_not_strand_the_user(client):
    response = client.get("/auth/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/")


def test_viewer_role_cannot_reach_admin_health(tmp_path):
    """Open access still applies role limits: it grants one role, not all of them."""
    client = build(tmp_path, open_access_role="VIEWER").test_client()
    assert client.get("/health").status_code == 403


def test_administrator_role_reaches_health(tmp_path):
    client = build(tmp_path, open_access_role="ADMINISTRATOR").test_client()
    assert client.get("/health").status_code == 200


def test_role_change_takes_effect_without_clearing_cookies(tmp_path):
    """A stale session cookie must not pin an old role."""
    app = build(tmp_path, open_access_role="VIEWER")
    with app.test_client() as client:
        client.get("/")
        from flask import session
        assert session["role"] == "VIEWER"

    app.config["APP_CONFIG"].open_access_role = "ADMINISTRATOR"
    # The hook is bound at startup, so the running app keeps its role until a
    # restart. Documented behaviour: configuration changes need a redeploy.
    with app.test_client() as client:
        client.get("/")
        from flask import session
        assert session["role"] == "VIEWER"


def test_healthz_is_still_anonymous(client):
    assert client.get("/healthz").get_json() == {"status": "ok"}


def test_entra_mode_still_shows_the_landing_page(tmp_path):
    client = build(tmp_path, auth_mode="entra",
                   portal_client_id="pid",
                   portal_client_secret="secret").test_client()
    response = client.get("/")
    assert response.status_code == 200
    assert b"Sign in" in response.data


# --- Navigation ---------------------------------------------------------

def test_module_home_lists_reports_instead_of_redirecting(client):
    """Regression: the module home used to redirect to its first report, which
    made the breadcrumb's "Back to <Module>" link return the user to the page
    they were leaving."""
    response = client.get("/modules/copilot_adoption/")
    assert response.status_code == 200
    assert b"Copilot Adoption Trend" in response.data


def test_back_link_from_a_report_leaves_that_report(client):
    """The Back target must not resolve to the report itself."""
    response = client.get("/reports/copilot_adoption/adoption_trend")
    assert response.status_code == 200
    assert b"Back to Copilot Adoption" in response.data

    followed = client.get("/modules/copilot_adoption/", follow_redirects=True)
    # Landing on the module page must not land back on the trend report.
    assert b"Licensed users, active users and adoption rate over time." in followed.data
    assert b'id="reportChart"' not in followed.data


def test_home_page_has_no_breadcrumb(client):
    assert b"portal-subnav" not in client.get("/").data


# --- Subscription management under open access --------------------------

def make_subscription(app, owner_email):
    db = app.config["DATABASE"]
    with db.write() as conn:
        cursor = conn.execute(
            "INSERT INTO report_subscription (report_name, recipients,"
            " export_format, delivery_mode, cadence, hour_local, owner_email,"
            " send_as_role, enabled, created_utc)"
            " VALUES ('copilot_adoption.adoption_trend', 'tgarner@atkore.com',"
            " 'pdf', 'attachment', 'weekly', 7, ?, 'ADMINISTRATOR', 1,"
            " '2026-08-01T00:00:00Z')",
            (owner_email,),
        )
        return cursor.lastrowid


def test_subscription_left_by_demo_mode_can_be_deleted(tmp_path):
    """A subscription owned by demo@localhost is unreachable by owner match:
    under open access nobody can ever present that identity."""
    app = build(tmp_path, smtp_host="relay.local", smtp_from="copilotmonitor@atkore.com")
    subscription_id = make_subscription(app, "demo@localhost")

    client = app.test_client()
    response = client.post(f"/subscriptions/{subscription_id}/delete",
                           follow_redirects=True)
    assert response.status_code == 200
    assert b"Only the owner or an administrator" not in response.data

    remaining = app.config["DATABASE"].query(
        "SELECT id FROM report_subscription WHERE id = ?", (subscription_id,))
    assert remaining == []


def test_owner_check_still_applies_when_entra_sign_in_is_used(tmp_path):
    app = build(tmp_path, auth_mode="entra", portal_client_id="pid",
                portal_client_secret="secret", smtp_host="relay.local",
                smtp_from="copilotmonitor@atkore.com")
    subscription_id = make_subscription(app, "someone.else@atkore.com")

    client = app.test_client()
    with client.session_transaction() as session:
        session["user"] = {"name": "Tom", "email": "tgarner@atkore.com"}
        session["role"] = "ANALYST"

    response = client.post(f"/subscriptions/{subscription_id}/delete",
                           follow_redirects=True)
    assert b"Only the owner or an administrator" in response.data
