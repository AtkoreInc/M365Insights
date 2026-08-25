"""Prefix middleware: the app is served under /apps/<slug>/, never at the root."""
from m365insights.platform.wsgi import PrefixMiddleware


def run(environ, forced=""):
    captured = {}

    def inner(env, start_response):
        captured.update(env)
        return []

    PrefixMiddleware(inner, forced)(environ, lambda *a: None)
    return captured


def test_forwarded_prefix_is_stripped_from_path():
    env = run({"PATH_INFO": "/apps/m365insights/reports/x/y",
               "HTTP_X_FORWARDED_PREFIX": "/apps/m365insights"})
    assert env["PATH_INFO"] == "/reports/x/y"
    assert env["SCRIPT_NAME"] == "/apps/m365insights"


def test_app_root_under_prefix_maps_to_slash():
    env = run({"PATH_INFO": "/apps/m365insights",
               "HTTP_X_FORWARDED_PREFIX": "/apps/m365insights"})
    assert env["PATH_INFO"] == "/"


def test_standard_script_name_is_preserved():
    env = run({"PATH_INFO": "/reports/x", "SCRIPT_NAME": "/apps/slug"})
    assert env["SCRIPT_NAME"] == "/apps/slug"
    assert env["PATH_INFO"] == "/reports/x"


def test_no_prefix_leaves_request_untouched():
    env = run({"PATH_INFO": "/reports/x"})
    assert env["PATH_INFO"] == "/reports/x"
    assert env.get("SCRIPT_NAME", "") == ""


def test_explicit_prefix_override():
    env = run({"PATH_INFO": "/apps/slug/health"}, forced="/apps/slug")
    assert env["PATH_INFO"] == "/health"


def test_trailing_slash_on_prefix_normalised():
    env = run({"PATH_INFO": "/apps/slug/x", "HTTP_X_FORWARDED_PREFIX": "/apps/slug/"})
    assert env["PATH_INFO"] == "/x"


def test_forwarded_scheme_and_host_honoured():
    env = run({"PATH_INFO": "/", "wsgi.url_scheme": "http",
               "HTTP_X_FORWARDED_PROTO": "https",
               "HTTP_X_FORWARDED_HOST": "portal.atkore.com"})
    assert env["wsgi.url_scheme"] == "https"
    assert env["HTTP_HOST"] == "portal.atkore.com"
