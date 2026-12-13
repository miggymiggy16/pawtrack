import os
import threading
from datetime import datetime, timedelta

_STOP = threading.Event()
_STARTED = False
_LOCK = threading.Lock()


# _flag
def _flag(name, default=False):
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


# _number
def _number(name, default, low, high):
    try:
        return max(low, min(high, int(os.getenv(name, default))))
    except (TypeError, ValueError):
        return default


# seconds_until_next_run
def seconds_until_next_run(now=None):
    now = now or datetime.now()
    target = now.replace(hour=_number("PAWTRACK_REMINDER_HOUR", 8, 0, 23),
                         minute=_number("PAWTRACK_REMINDER_MINUTE", 0, 0, 59),
                         second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


# run_once
def run_once(app, by="scheduler"):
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


# _loop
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


# start_reminder_scheduler
def start_reminder_scheduler(app):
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


# stop_reminder_scheduler
def stop_reminder_scheduler():
    _STOP.set()
