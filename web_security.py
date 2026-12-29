"""Small shared security helpers for the Flask portals."""
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from flask import abort, request, session

_LOGIN_ATTEMPTS = defaultdict(deque)
_LOGIN_LOCK = threading.Lock()


def init_csrf(app):
    @app.context_processor
    def inject_csrf_token():
        def csrf_token_value():
            token = session.get("_csrf_token")
            if not token:
                token = secrets.token_urlsafe(32)
                session["_csrf_token"] = token
            return token

        return {"csrf_token_value": csrf_token_value}

    @app.before_request
    def protect_state_changing_requests():
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return
        if request.endpoint == "academic_features.apply_admission":
            # This public route already validates a dedicated one-use token.
            return
        # JSON requests cannot be submitted by a cross-site HTML form. Keep API
        # clients usable without weakening browser form protection.
        if request.is_json:
            return
        expected = session.get("_csrf_token", "")
        supplied = request.form.get("csrf_token", "") or request.headers.get("X-CSRF-Token", "")
        if not expected or not supplied or not hmac.compare_digest(expected, supplied):
            abort(400, description="The form token is missing or expired. Reload the page and try again.")


def init_login_rate_limit(app, max_attempts=8, window_seconds=300):
    @app.before_request
    def limit_login_attempts():
        endpoint = request.endpoint or ""
        if request.method != "POST" or endpoint.rsplit(".", 1)[-1] not in {"login", "login_page"}:
            return
        key = (app.name, endpoint, request.remote_addr or "unknown")
        now = time.monotonic()
        with _LOGIN_LOCK:
            attempts = _LOGIN_ATTEMPTS[key]
            while attempts and now - attempts[0] >= window_seconds:
                attempts.popleft()
            if len(attempts) >= max_attempts:
                abort(429, description="Too many login attempts. Wait five minutes and try again.")
            attempts.append(now)

    @app.after_request
    def clear_successful_login_limit(response):
        endpoint = request.endpoint or ""
        if request.method == "POST" and endpoint.rsplit(".", 1)[-1] in {"login", "login_page"} and response.status_code in {302, 303}:
            key = (app.name, endpoint, request.remote_addr or "unknown")
            with _LOGIN_LOCK:
                _LOGIN_ATTEMPTS.pop(key, None)
        return response
