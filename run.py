"""Development entry point.

ADR-0002: the Flask development server is not permitted in any non-development
environment. Use a production WSGI server behind a reverse proxy.
"""
import os

from m365insights.app import create_app
from m365insights.config import Config

app = create_app(Config())

if __name__ == "__main__":
    # debug must stay off by default: Flask's debugger exposes an interactive
    # console on the error page that executes arbitrary code on the server.
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=5000, debug=debug)
