"""WSGI middleware for running behind a path-prefix reverse proxy.

iVistaar serves each app under /apps/<slug>/ rather than at the site root.
The gateway forwards the prefix in SCRIPT_NAME or X-Forwarded-Prefix; this
middleware normalises either form so Flask's url_for() generates correct
prefixed URLs instead of root-relative ones.
"""
from __future__ import annotations


class PrefixMiddleware:
    def __init__(self, wsgi_app, forced_prefix: str = "") -> None:
        self.wsgi_app = wsgi_app
        self.forced_prefix = forced_prefix.rstrip("/")

    def __call__(self, environ, start_response):
        prefix = (
            self.forced_prefix
            or environ.get("HTTP_X_FORWARDED_PREFIX", "")
            or environ.get("HTTP_X_SCRIPT_NAME", "")
            or environ.get("SCRIPT_NAME", "")
        ).rstrip("/")

        if prefix:
            environ["SCRIPT_NAME"] = prefix
            path = environ.get("PATH_INFO", "")
            if path.startswith(prefix):
                environ["PATH_INFO"] = path[len(prefix):] or "/"

        # Honour the proxy's scheme so redirects and secure cookies are correct.
        forwarded_proto = environ.get("HTTP_X_FORWARDED_PROTO")
        if forwarded_proto:
            environ["wsgi.url_scheme"] = forwarded_proto.split(",")[0].strip()

        forwarded_host = environ.get("HTTP_X_FORWARDED_HOST")
        if forwarded_host:
            environ["HTTP_HOST"] = forwarded_host.split(",")[0].strip()

        return self.wsgi_app(environ, start_response)
