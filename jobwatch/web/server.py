"""The HTTP server: the routes of every controller, the password check, and the adapter to the standard library's
HTTP server. Run it with main()."""
import base64
import os
import secrets
import sqlite3
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from jobwatch.i18n import _, language, pick_language, set_language
from jobwatch import llm
from jobwatch.config import config_store
from jobwatch.db import database
from jobwatch.env import HOST, PORT, add_log_file, log
from jobwatch.repositories.events import EventRepository
from jobwatch.services.activity import model_call, record
from jobwatch.services.backup import alert_damaged, backup_dir, backup_loop, backups
from jobwatch.services.documents import backfill_docs, restore_cv_jobs
from jobwatch.services.interviews.loop import interview_loop
from jobwatch.services.refresh import scheduler
from jobwatch.util.text import e
from jobwatch.web.components import REQ, page
from jobwatch.web.controllers import CONTROLLERS
from jobwatch.web.http import Request, Response
from jobwatch.web.router import Router

AUTH_PASSWORD = os.environ.get("JOBWATCH_PASSWORD", "")   # empty: no password (a trusted network)


def auth_ok(header, password):
    """True if no password is set, or the Basic auth header carries it (the user name is ignored)."""
    if not password:
        return True
    if not header or not header.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(header[len("Basic "):]).decode("utf-8")
    except Exception:
        return False
    return secrets.compare_digest(decoded.partition(":")[2].encode("utf-8"), password.encode("utf-8"))


def build_router():
    router = Router()
    for controller in CONTROLLERS:
        controller().register(router)
    return router


ROUTER = build_router()


def dispatch(req, router=ROUTER):
    """The response to a request: the route's action, or 404; an error in an action is a 500 page (and logged)."""
    route, params = router.match(req.method, req.path)
    if not route:
        return Response.html(page("Not found", "<p>404</p>"), 404)
    req.params = params
    try:
        resp = route.action(req)
    except Exception as ex:
        log.exception("%s %s failed", req.method, req.path)
        record("error", "%s %s failed: %s" % (req.method, req.path, ex), level="error", method=req.method, path=req.path,
               error=str(ex), traceback=traceback.format_exc()[-3000:])
        return Response.html(page("Error", "<p class=err>%s</p>" % e(ex)), 500)
    if req.method == "POST":   # what was changed from the pages (the path only, never what was typed)
        record("post", "POST %s → %d" % (urllib.parse.unquote(req.path), resp.status), method="POST", path=req.path, status=resp.status,
               fields=req.form_fields())
    return resp


class Handler(BaseHTTPRequestHandler):
    """Turns an HTTP request into a Request, checks the password, and writes the Response back."""

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def _handle(self, method):
        set_language(pick_language(self.headers))
        req = Request(method, self.path, self.headers, self.rfile.read)
        REQ.path = req.path   # the active tab in the page header
        if not (ROUTER.is_public(method, req.path) or auth_ok(self.headers.get("Authorization"), AUTH_PASSWORD)):
            resp = Response(401, b"Login required.", [("Content-Type", "text/plain; charset=utf-8"),
                                                      ("WWW-Authenticate", 'Basic realm="jobwatch", charset="UTF-8"')])
        else:
            resp = dispatch(req)
        self.send_response(resp.status)
        for name, value in resp.headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(resp.body)))
        self.end_headers()
        self.wfile.write(resp.body)


def damaged_page(error):
    copies = "".join("<li><code>%s</code></li>" % e(os.path.basename(p)) for p in backups()) or _("<li>nincs</li>")
    return (_("<!doctype html><html lang=%s><meta charset=utf-8><title>jobwatch: sérült adatbázis</title>"
            "<h1>Sérült az adatbázis</h1><p>A jobwatch nem dolgozik vele tovább: <code>%s</code></p>"
            "<p>Adatbázis: <code>%s</code></p><p>Mentések itt: <code>%s</code>:</p><ul>%s</ul>"
            "<p>Visszaállítás: állítsd le a jobwatch-ot, tedd félre a <code>jobs.db</code>, <code>jobs.db-wal</code> és <code>jobs.db-shm</code> "
            "fájlt, másold egy mentést <code>jobs.db</code> néven, majd indítsd újra.</p>")
            % (language(), e(str(error)), e(database.path), e(backup_dir()), copies))


class DamagedHandler(Handler):
    """Every request gets the same page: what is wrong and how to restore."""
    error = None

    def _handle(self, method):
        set_language(pick_language(self.headers))
        if auth_ok(self.headers.get("Authorization"), AUTH_PASSWORD):
            status, body = 503, damaged_page(self.error).encode("utf-8")
        else:
            status, body = 401, b"Login required."
        self.send_response(status)
        if status == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="jobwatch", charset="UTF-8"')
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def open_database():
    """Prepares the database; returns the error if it is damaged. Other errors (locked, disk full) are raised."""
    try:
        database.check()
        database.init()
        database.migrate()
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError as ex:
        return ex


def main():
    add_log_file()
    error = open_database()
    if error:
        # exiting would only make the service manager restart us forever
        log.error("The database is damaged, not starting: %s", error)
        DamagedHandler.error = error
        alert_damaged(error)
        ThreadingHTTPServer((HOST, PORT), DamagedHandler).serve_forever()
        return
    restore_cv_jobs()
    threading.Thread(target=backfill_docs, daemon=True).start()
    llm.observer = model_call   # every call to a language model goes to the activity log
    with database.connect() as con:
        pruned = EventRepository(con).prune()
        if pruned:
            log.info("Activity log: %d old event(s) deleted", pruned)
    with config_store.lock:
        cfg = config_store.load()
    log.info("jobwatch starting: port %d, ntfy topic: %s", PORT, cfg["ntfy"]["topic"])
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=interview_loop, daemon=True).start()
    threading.Thread(target=backup_loop, daemon=True).start()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
