"""Development entry point.

ADR-0002: the Flask development server is not permitted in any non-development
environment. Use a production WSGI server behind a reverse proxy.
"""
from m365insights.app import create_app
from m365insights.config import Config

app = create_app(Config())

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
