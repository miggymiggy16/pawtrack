import base64
import os
import secrets
from datetime import date
from functools import wraps

from flask import (Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)

from .storage import get_settings, load

ROLE_LABELS = {"admin": "Administrator", "staff": "Veterinary Staff", "cashier": "Cashier"}
_Both = {"admin", "staff"}
_ADMIN = {"admin"}

PASSWORD_RULE = "at least 8 characters, with a letter, a number, and a symbol"


# Security / Login
# password_errors
def password_errors(password):
    password = password or ""
    problems = []
    if len(password) < 8:
        problems.append("Password must be at least 8 characters.")
    if not any(c.isalpha() for c in password):
        problems.append("Password must include at least one letter.")
    if not any(c.isdigit() for c in password):
        problems.append("Password must include at least one number.")
    if not any(not c.isalnum() and not c.isspace() for c in password):
        problems.append("Password must include at least one symbol.")
    return problems


PERMISSIONS = {
    "animals.view": _Both, "animals.create": _Both, "animals.edit": _Both, "animals.delete": _ADMIN,
    "vaccinations.view": _Both, "vaccinations.create": _Both, "vaccinations.edit": _Both, "vaccinations.delete": _ADMIN,
    "qr.use": _Both,
    "notifications.view": _Both, "notifications.run": _ADMIN,
    "inventory.view": _Both,
    "inventory.manage": _ADMIN,
    "inventory.history": _ADMIN,
    "analytics.view": _ADMIN, "reports.view": _ADMIN,
    "users.manage": _ADMIN, "settings.manage": _ADMIN, "activity.view": _ADMIN,
    "pos.use": {"cashier"},
    "pos.data": _ADMIN,
    "pos.manage": _ADMIN,
}


# current_user
def current_user():
    if "user" in g:
        return g.user
    g.user = None
    uid = session.get("user_id")
    if uid:
        for u in load("users"):
            if u["user_id"] == uid and u.get("active", True) and u.get("role") in ROLE_LABELS:
                g.user = u
                break
    return g.user


# can
def can(permission):
    u = current_user()
    return bool(u) and u.get("role") in PERMISSIONS.get(permission, ())


# role_home
def role_home(user=None):
    user = user or current_user()
    role = (user or {}).get("role")
    if role == "admin":
        return url_for("admin_dashboard")
    if role == "staff":
        return url_for("staff_dashboard")
    if role == "cashier":
        return url_for("pos_screen")
    return url_for("login")


# safe_next
def safe_next(target, default=None):
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return default or role_home()


# login_required
def login_required(view):
    @wraps(view)
# wrapper
    def wrapper(*args, **kwargs):
        if not current_user():
            session.clear()
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


# admin_required
def admin_required(view):
    @wraps(view)
    @login_required
# wrapper
    def wrapper(*args, **kwargs):
        if current_user()["role"] != "admin":
            abort(403)
        return view(*args, **kwargs)
    return wrapper


# permission_required
def permission_required(permission):
# deco
    def deco(view):
        @wraps(view)
        @login_required
# wrapper
        def wrapper(*args, **kwargs):
            if not can(permission):
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return deco


# csrf_token
def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


# init_access_gate
def init_access_gate(app):
    user = os.getenv("PAWTRACK_GATE_USER", "").strip()
    password = os.getenv("PAWTRACK_GATE_PASSWORD", "")
    if not user or not password:
        return
    expected = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    open_paths = ("/animal/", "/static/css/", "/static/js/", "/static/img/", "/static/fonts/")

    @app.before_request
    def access_gate():
        if request.path.startswith(open_paths):
            return None
        # If user is already logged in via session, skip Basic Auth
        if current_user():
            return None
        header = request.headers.get("Authorization", "")
        if header.startswith("Basic "):
            provided = header[6:].strip().encode("utf-8", "ignore")
            if secrets.compare_digest(provided, expected.encode("ascii")):
                return None
        return Response(
            "PawTrack is private. Enter the access username and password.",
            401,
            {"WWW-Authenticate": 'Basic realm="PawTrack", charset="UTF-8"',
             "Cache-Control": "no-store"},
        )


# init_security
def init_security(app):
    app.jinja_env.globals["can"] = can
    app.jinja_env.globals["role_home"] = lambda: role_home()
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
# check_csrf
    def check_csrf():
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
                abort(400, "Your form expired. Please go back, refresh the page, and try again.")

    @app.context_processor
# inject_globals
    def inject_globals():
        s = get_settings()
        u = current_user()
        return {"user": u, "clinic": s["clinic"], "role_label": ROLE_LABELS.get((u or {}).get("role"), ""),
                "today": date.today().isoformat(), "app_name": "PawTrack"}

    @app.after_request
# security_headers
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "same-origin"
        if resp.mimetype == "text/html":
            resp.headers["Cache-Control"] = "no-store, must-revalidate"
        return resp

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
# http_error
    def http_error(err):
        messages = {400: "Bad request", 403: "You do not have permission to open this page.",
                    404: "We couldn't find that page.",
                    413: "That file is too large. Please upload another picture (max 100 MB)."}
        detail = err.description if err.code == 400 else messages[err.code]
        return render_template("error.html", code=err.code, message=detail), err.code
