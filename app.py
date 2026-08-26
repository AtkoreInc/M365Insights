"""iVistaar entrypoint.

Exposes a module-level WSGI object named `app`, so the deployment entrypoint
is `app:app`. Importing this module must not bind a port or block - the
development server is guarded below and never runs under iVistaar.
"""
import os

from m365insights.app import create_app
from m365insights.config import Config

app = create_app(Config())

if __name__ == "__main__":
    # Development only. iVistaar runs the app under Waitress.
    #
    # debug must stay off by default: Flask's debugger exposes an interactive
    # console on the error page that executes arbitrary code on the server.
    # Set FLASK_DEBUG=true deliberately, and never where anyone else can
    # reach the port.
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=5000, debug=debug)
