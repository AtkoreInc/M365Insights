"""iVistaar entrypoint.

Exposes a module-level WSGI object named `app`, so the deployment entrypoint
is `app:app`. Importing this module must not bind a port or block - the
development server is guarded below and never runs under iVistaar.
"""
from m365insights.app import create_app
from m365insights.config import Config

app = create_app(Config())

if __name__ == "__main__":
    # Development only. iVistaar runs the app under Waitress.
    app.run(host="127.0.0.1", port=5000, debug=True)
