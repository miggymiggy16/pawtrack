import os
import secrets
from datetime import timedelta
from flask import Flask
from .config import BASE_DIR
app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
)
_secret = os.getenv("SECRET_KEY", "")
if not _secret or _secret == "change_this_secret_key":
    _secret = secrets.token_hex(32)
    print("[PawTrack] WARNING: SECRET_KEY is not set in .env - using a temporary key.")
app.config.update(
    SECRET_KEY=_secret,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    MAX_CONTENT_LENGTH=100 * 1024 * 1024,
)