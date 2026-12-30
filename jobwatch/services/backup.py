"""Daily copies of the database in <data>/backups, and the alert when the database turns out to be damaged."""
import os
import re
import sqlite3
import time
from datetime import date

from jobwatch.config import config_store
from jobwatch.db import database
from jobwatch.env import log
from jobwatch.services.notify import notifier
from jobwatch.tuning import tuning

NAME = re.compile(r"jobs-\d{4}-\d{2}-\d{2}\.db")


def backup_dir():
    return os.path.join(os.path.dirname(database.path), "backups")


def backups():
    """The daily copies, newest first."""
    try:
        names = os.listdir(backup_dir())
    except FileNotFoundError:
        return []
    return [os.path.join(backup_dir(), n) for n in sorted(names, reverse=True) if NAME.fullmatch(n)]


def make_backup(today=None):
    """Writes today's copy unless there is one, then drops the oldest ones. Returns the new file, or None.
    Raises sqlite3.DatabaseError if the database is damaged; the older copies are then left alone."""
    path = os.path.join(backup_dir(), "jobs-%s.db" % (today or date.today()).isoformat())
    if os.path.exists(path):
        return None
    os.makedirs(backup_dir(), exist_ok=True)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    try:
        src = database.connect()
        try:
            dst = sqlite3.connect(tmp)
            try:
                os.chmod(tmp, 0o600)
                src.backup(dst)
                dst.execute("PRAGMA journal_mode=DELETE")   # one self-contained file, no -wal next to it
                result = dst.execute("PRAGMA quick_check(1)").fetchone()[0]
                if result != "ok":
                    raise sqlite3.DatabaseError("database disk image is malformed: %s" % result)
            finally:
                dst.close()
        finally:
            src.close()
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    for old in backups()[tuning.backup_keep:]:
        os.remove(old)
    return path


def alert_damaged(error):
    """Tells the phone that the database is damaged. Never raises."""
    latest = backups()[:1]
    message = "%s\nLatest backup: %s" % (error, os.path.basename(latest[0]) if latest else "none")
    try:
        with config_store.lock:
            cfg = config_store.load()
        if cfg["ntfy"].get("enabled") and cfg["ntfy"].get("topic"):
            notifier.push(cfg, "jobwatch: the database is damaged", message, priority=5)
    except Exception as ex:
        log.error("Could not send the alert about the damaged database: %s", ex)


def backup_once():
    """One round of the loop. Never raises."""
    try:
        path = make_backup()
        if path:
            log.info("Database backup: %s", path)
    except sqlite3.OperationalError as ex:   # locked, disk full...: not damage, the next round tries again
        log.warning("Database backup failed: %s", ex)
    except sqlite3.DatabaseError as ex:
        log.error("Database backup failed, the database is damaged: %s", ex)
        return ex
    except OSError as ex:
        log.warning("Database backup failed: %s", ex)


def backup_loop():
    alerted = None
    while True:
        error = backup_once()
        if error and alerted != date.today():   # once a day, not every hour
            alert_damaged(error)
            alerted = date.today()
        time.sleep(3600)
