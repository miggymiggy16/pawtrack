"""
PawTrack - automatic vaccination reminder scheduler
===================================================
Runs the SAME reminder engine as the admin's "Run reminder check" button,
but on a daily timer, so reminder emails go out without anyone clicking.

Start it once from app.py. It is a daemon thread, so it never blocks the
server from shutting down. Every run happens inside a Flask app context
because the vaccination status cache lives in Flask's ``g``.

Optional .env settings (all have working defaults):
  PAWTRACK_REMINDERS_ENABLED=0      turn the scheduler off (default: on)
  PAWTRACK_REMINDER_HOUR=8          hour of the daily check, 0-23 (default: 8)
  PAWTRACK_REMINDER_MINUTE=0        minute of the daily check (default: 0)
  PAWTRACK_REMINDERS_IMMEDIATE=1    also run once right at startup (default: off)

Duplicate emails are impossible: run_notification_check() records a
reminder key for each (vaccination, type, due date) and skips keys already
sent, so running every day only sends NEW reminders.
"""
import os
import threading
from datetime import datetime, timedelta

_STOP = threading.Event()
_STARTED = False
_LOCK = threading.Lock()


def _flag(name, default=False):
    """Read a boolean environment setting."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _number(name, default, low, high):
    try:
        return max(low, min(high, int(os.getenv(name, default))))
    except (TypeError, ValueError):
        return default


def seconds_until_next_run(now=None):
    """Seconds from ``now`` until the next scheduled daily hour/minute."""
    now = now or datetime.now()
    target = now.replace(hour=_number("PAWTRACK_REMINDER_HOUR", 8, 0, 23),
                         minute=_number("PAWTRACK_REMINDER_MINUTE", 0, 0, 59),
                         second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def run_once(app, by="scheduler"):
    """Run one reminder check. Returns its summary dict, or None if skipped."""
    from ..storage import get_settings
    from .email import mail_config, run_notification_check

    with app.app_context():
        if not get_settings()["email_enabled"]:
            print("[PawTrack][Reminders] Skipped: email reminders are disabled in Settings.")
            return None
        if not mail_config()["configured"]:
            print("[PawTrack][Reminders] Skipped: SMTP is not configured (MAIL_* in .env).")
            return None
        summary = run_notification_check(by)

    print(f"[PawTrack][Reminders] Checked {summary['checked']} vaccination(s): "
          f"{summary['sent']} sent, {summary['failed']} failed, "
          f"{summary['duplicate']} already sent, {summary['no_email']} no owner email.")
    return summary


def _loop(app):
    if _flag("PAWTRACK_REMINDERS_IMMEDIATE"):
        try:
            run_once(app)
        except Exception as exc:
            print(f"[PawTrack][Reminders] Startup check failed: {type(exc).__name__}: {exc}")

    while not _STOP.is_set():
        delay = seconds_until_next_run()
        when = datetime.now() + timedelta(seconds=delay)
        print(f"[PawTrack][Reminders] Next automatic check: {when:%Y-%m-%d %H:%M}")
        if _STOP.wait(delay):
            break
        try:
            run_once(app)
        except Exception as exc:
            print(f"[PawTrack][Reminders] Check failed: {type(exc).__name__}: {exc}")


def start_reminder_scheduler(app):
    """Start the background thread once. Safe to call more than once."""
    global _STARTED
    with _LOCK:
        if _STARTED:
            return None
        if not _flag("PAWTRACK_REMINDERS_ENABLED", True):
            print("[PawTrack][Reminders] Disabled (PAWTRACK_REMINDERS_ENABLED=0).")
            return None
        _STARTED = True

    thread = threading.Thread(target=_loop, args=(app,),
                              name="pawtrack-reminders", daemon=True)
    thread.start()
    hour = _number("PAWTRACK_REMINDER_HOUR", 8, 0, 23)
    minute = _number("PAWTRACK_REMINDER_MINUTE", 0, 0, 59)
    print(f"[PawTrack][Reminders] Automatic reminder check enabled (daily at {hour:02d}:{minute:02d}).")
    return thread


def stop_reminder_scheduler():
    """Signal the thread to stop (mainly useful for tests/shutdown)."""
    _STOP.set()
