"""The gateway: login pages, sessions, and a reverse proxy to the signed-in user's own jobwatch worker."""
import http.client
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from jobwatch.i18n import LANGUAGE_HEADER, _, language, pick_language, set_language
from jobwatch.env import add_log_file, log
from jobwatch.gateway import mailer, oauth, pages, settings
from jobwatch.gateway.store import Store
from jobwatch.gateway.workers import Workers, delete_user_data

COOKIE = "jw_session"
HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization", "proxy-authenticate"}
CALENDAR = re.compile(r"/u/([0-9a-f]{16})(/calendar/[A-Za-z0-9_-]{20,}\.ics)")

store = None
workers = Workers()
_hits = {}
_hits_lock = threading.Lock()


def limited(key, limit, window=3600):
    """True if the key has already been used `limit` times in the window (and counts this attempt)."""
    now = time.time()
    with _hits_lock:
        recent = [t for t in _hits.get(key, []) if t > now - window]
        recent.append(now)
        _hits[key] = recent
        if len(_hits) > 5000:
            for k in [k for k, v in _hits.items() if not v or v[-1] < now - window]:
                del _hits[k]
    return len(recent) > limit


class Reply:
    def __init__(self, status=200, body=b"", headers=None):
        self.status, self.body, self.headers = status, body, headers or []

    @classmethod
    def html(cls, text, status=200, cookies=()):
        return cls(status, text.encode("utf-8"), [("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")]
                   + [("Set-Cookie", c) for c in cookies])

    @classmethod
    def redirect(cls, to, cookies=()):
        return cls(303, b"", [("Location", to)] + [("Set-Cookie", c) for c in cookies])


def session_cookie(token, max_age=None):
    age = settings.SESSION_DAYS * 86400 if max_age is None else max_age
    return "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d%s" % (COOKIE, token, age, "; Secure" if settings.SECURE else "")


def cookie_value(header, name):
    for part in (header or "").split(";"):
        k, _sep, v = part.strip().partition("=")
        if k == name:
            return v
    return ""


def client_ip(headers, peer):
    fwd = headers.get("X-Forwarded-For", "")
    return fwd.split(",")[-1].strip() if fwd else peer


def origin_ok(headers):
    """A POST must come from this site (the Origin or Referer names our host), if the browser says where from."""
    src = headers.get("Origin") or headers.get("Referer")
    if not src:
        return True
    return urllib.parse.urlparse(src).netloc == urllib.parse.urlparse(settings.BASE_URL).netloc


def start_session(user):
    store.touch_login(user["id"])
    return Reply.redirect("/", [session_cookie(store.new_session(user["id"]))])


def challenge_reply(email, link="", name="", note=""):
    pid, code = store.challenge(email, link, name)
    if not mailer.send_code(email, code):
        return Reply.html(pages.login(_("Nem sikerült elküldeni az e-mailt. Próbáld újra később.")), 503)
    return Reply.html(pages.code_form(pid, email, note))


def login_email(form, ip):
    email = (form.get("email") or "").strip().lower()
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}", email) or len(email) > 254:
        return Reply.html(pages.login(_("Adj meg érvényes e-mail-címet.")), 400)
    if limited("ip:" + ip, 20) or limited("mail:" + email, 5):
        return Reply.html(pages.login(_("Túl sok próbálkozás. Próbáld újra egy óra múlva.")), 429)
    if not store.user_by_email(email) and store.count_users() >= settings.MAX_USERS:
        return Reply.html(pages.login(_("A regisztráció lezárt: a kiszolgáló megtelt.")), 403)
    return challenge_reply(email)


def login_verify(form, ip):
    if limited("verify:" + ip, 30):
        return Reply.html(pages.login(_("Túl sok próbálkozás. Próbáld újra egy óra múlva.")), 429)
    row = store.verify(form.get("pid", ""), form.get("code", ""))
    if not row:
        pid = form.get("pid", "")
        if store.challenge_exists(pid):
            return Reply.html(pages.code_form(pid, _("az e-mail-címedre"), _("Hibás kód. Ellenőrizd a levelet, és írd be újra.")), 400)
        return Reply.html(pages.login(_("A kód lejárt. Kérj újat.")), 400)
    user = store.user_by_email(row["email"])
    if not user:
        if store.count_users() >= settings.MAX_USERS:
            return Reply.html(pages.login(_("A regisztráció lezárt: a kiszolgáló megtelt.")), 403)
        user = store.create_user(row["email"], row["name"])
    if row["link"]:
        provider, _sep, subject = row["link"].partition(":")
        store.link(provider, subject, user["id"])
    return start_session(user)


def oauth_callback(name, query):
    if name not in settings.enabled_providers():
        return Reply.html(pages.login(_("Ez a belépési mód nem elérhető.")), 404)
    result = oauth.finish(name, query)
    if not result:
        return Reply.html(pages.login(_("A belépés nem sikerült. Próbáld újra.")), 400)
    subject, email, display, verified = result
    user = store.user_by_identity(name, subject)
    if user:
        return challenge_reply(user["email"]) if user["mfa"] else start_session(user)
    if not email:
        return Reply.html(pages.login(_("A szolgáltató nem adott át e-mail-címet. Lépj be e-mailes kóddal.")), 400)
    if limited("mail:" + email, 5):
        return Reply.html(pages.login(_("Túl sok próbálkozás. Próbáld újra egy óra múlva.")), 429)
    existing = store.user_by_email(email)
    if not existing and store.count_users() >= settings.MAX_USERS:
        return Reply.html(pages.login(_("A regisztráció lezárt: a kiszolgáló megtelt.")), 403)
    if verified:
        user = existing or store.create_user(email, display)
        store.link(name, subject, user["id"])
        return challenge_reply(user["email"]) if user["mfa"] else start_session(user)
    return challenge_reply(email, link="%s:%s" % (name, subject), name=display)   # e-mail not proven by the provider: prove it by code


def account_action(user, path, form):
    if path == "/account/mfa":
        store.set_mfa(user["id"], form.get("mfa") == "1")
        return Reply.html(pages.account(store.user(user["id"]), "Saved."))
    if path == "/account/delete":
        workers.stop_user(user["id"])
        delete_user_data(user["id"])
        store.delete_user(user["id"])
        return Reply.redirect("/login", [session_cookie("", 0)])
    return None


def inject_bar(body, user):
    """The account menu item, where the app's navigation keeps a place for it."""
    return body.replace(b"<!--jw-account-->", (_(pages.NAV_ITEM) % pages.e(user["email"])).encode("utf-8"), 1)


def proxy(handler, user, path_query, body):
    w = workers.get(user["id"])
    if not w:
        return Reply.html(pages.page(_("Indulás"), _("<h1>Indulás…</h1><p>A munkaterület még nem áll készen. Töltsd újra pár másodperc múlva.</p>")), 503)
    headers = {k: v for k, v in handler.headers.items()
               if k.lower() not in HOP | {"host", "cookie", "accept-encoding", "content-length", "x-forwarded-for"}}
    headers["Content-Length"] = str(len(body))
    headers[LANGUAGE_HEADER] = language()   # the cookie is not passed on
    try:
        con = http.client.HTTPConnection("127.0.0.1", w.port, timeout=300)
        con.request(handler.command, path_query, body, headers)
        resp = con.getresponse()
        data = resp.read()
    except Exception as ex:
        log.warning("proxy to %s failed: %s", user["id"], ex)
        return Reply.html(pages.page(_("Nem elérhető"), _("<h1>Nem elérhető</h1><p>A munkaterület újraindul. Töltsd újra pár másodperc múlva.</p>")), 502)
    out = [(k, v) for k, v in resp.getheaders() if k.lower() not in HOP | {"content-length", "server", "date"}]
    if resp.getheader("Content-Type", "").startswith("text/html"):
        data = inject_bar(data, user)
    return Reply(resp.status, data, out)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        self._handle()

    do_POST = do_GET

    def _handle(self):
        set_language(pick_language(self.headers))
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        reply = self._route(body)
        self.send_response(reply.status)
        for k, v in reply.headers:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(reply.body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(reply.body)

    def _route(self, body):
        post = self.command == "POST"
        u = urllib.parse.urlparse(self.path)
        path = u.path
        query = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        ip = client_ip(self.headers, self.client_address[0])
        if post and not origin_ok(self.headers):
            return Reply.html(pages.login(_("Érvénytelen kérésforrás.")), 403)
        form = {k: v[-1] for k, v in urllib.parse.parse_qs(body.decode("utf-8", "replace")).items()} if post else {}

        m = CALENDAR.fullmatch(path)
        if m and not post and store.user(m.group(1)):   # the secret calendar feed: no session, the token is the secret
            return proxy(self, store.user(m.group(1)), m.group(2), b"")
        if path == "/login":
            return Reply.html(pages.login(query.get("e", "")))
        if path == "/login/email" and post:
            return login_email(form, ip)
        if path == "/login/verify" and post:
            return login_verify(form, ip)
        m = re.fullmatch(r"/auth/(google|facebook)", path)
        if m:
            if m.group(1) not in settings.enabled_providers():
                return Reply.html(pages.login(_("Ez a belépési mód nem elérhető.")), 404)
            return Reply.redirect(oauth.start(m.group(1)))
        m = re.fullmatch(r"/auth/(google|facebook)/callback", path)
        if m:
            return oauth_callback(m.group(1), query)
        if path == "/health":
            return Reply.html("ok")

        token = cookie_value(self.headers.get("Cookie"), COOKIE)
        user = store.session_user(token)
        if not user:
            return Reply.redirect("/login") if not post else Reply.html(pages.login(_("Jelentkezz be.")), 401)
        if path == "/logout" and post:
            store.end_session(token)
            return Reply.redirect("/login", [session_cookie("", 0)])
        if path == "/account" and not post:
            return Reply.html(pages.account(user))
        if post and path.startswith("/account/"):
            r = account_action(user, path, form)
            if r:
                return r
        return proxy(self, user, self.path, body)


def main():
    global store
    add_log_file(settings.DATA + "/logs/gateway.log")
    store = Store()
    if not settings.enabled_providers() and not (settings.SMTP_HOST or settings.BREVO_API_KEY or settings.DEV_MAIL):
        log.warning("No sign-in method works: set BREVO_API_KEY (+ JOBWATCH_MAIL_FROM) or a Google/Facebook client")

    def keep_workers():
        for u in store.users():   # every user's searches and notifications keep running, not only while they are signed in
            workers.get(u["id"])
        while True:
            time.sleep(60)
            workers.reap_idle()

    threading.Thread(target=keep_workers, daemon=True).start()
    log.info("gateway on %s:%d (%s), providers: %s", settings.HOST, settings.PORT, settings.BASE_URL, settings.enabled_providers() or "email only")
    server = ThreadingHTTPServer((settings.HOST, settings.PORT), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    finally:
        workers.stop_all()
