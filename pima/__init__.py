from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask

from .db import close_db, init_db
from .routes import bp


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        instance_relative_config=True,
        template_folder=str(Path(__file__).parent.parent / "templates"),
        static_folder=str(Path(__file__).parent.parent / "static"),
    )
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("PIM_SECRET_KEY"),
        DATABASE=os.environ.get("PIM_DATABASE") or str(Path(app.instance_path) / "pim.db"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("PIM_HTTPS", "0") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        PUBLIC_URL=os.environ.get("PIM_PUBLIC_URL", "http://localhost:8000"),
    )
    if test_config:
        app.config.update(test_config)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    if not app.config["SECRET_KEY"]:
        secret_path = Path(app.config["DATABASE"]).parent / "session.key"
        secret_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with secret_path.open("x", encoding="ascii") as handle:
                handle.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        app.config["SECRET_KEY"] = secret_path.read_text(encoding="ascii").strip()
    app.teardown_appcontext(close_db)
    from .auth import auth, protect, context
    from .integrations import integration_bp
    app.register_blueprint(auth)
    app.register_blueprint(integration_bp)
    app.before_request(protect)
    app.context_processor(context)
    app.register_blueprint(bp)

    with app.app_context():
        init_db()
        from .jobs import recover_interrupted
        recover_interrupted()

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        if not __import__('flask').request.path.startswith('/products/') or not __import__('flask').request.path.endswith('/description'):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'"
            )
        if app.config['SESSION_COOKIE_SECURE']:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000; includeSubDomains'
        if not response.headers.get("Cache-Control") or not __import__('flask').request.path.startswith('/static/'):
            response.headers["Cache-Control"] = "no-store"
        return response

    return app
