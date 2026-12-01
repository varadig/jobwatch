"""users.db: users, linked sign-in identities, e-mail code challenges and sessions. Codes and session tokens are
stored only as hashes."""
import hashlib
import hmac
import os
import secrets
import sqlite3
import time

from jobwatch.gateway import settings

CODE_TTL = 600
CODE_TRIES = 5


def _h(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class Store:
    def __init__(self, path=None):
        self.path = path or os.path.join(settings.DATA, "users.db")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with self.connect() as con:
            con.executescript("""
            CREATE TABLE IF NOT EXISTS users(
              id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT, created INTEGER, last_login INTEGER,
              mfa INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS identities(
              provider TEXT, subject TEXT, user_id TEXT NOT NULL, PRIMARY KEY(provider, subject));
            CREATE TABLE IF NOT EXISTS challenges(
              pid TEXT PRIMARY KEY, email TEXT NOT NULL, code_hash TEXT, expires INTEGER, tries INTEGER DEFAULT 0,
              link TEXT, name TEXT);
            CREATE TABLE IF NOT EXISTS sessions(
              token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, expires INTEGER);
            """)

    def connect(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        return con

    def user(self, uid):
        with self.connect() as con:
            return con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()

    def user_by_email(self, email):
        with self.connect() as con:
            return con.execute("SELECT * FROM users WHERE email=?", (email.lower(),)).fetchone()

    def user_by_identity(self, provider, subject):
        with self.connect() as con:
            return con.execute("SELECT u.* FROM users u JOIN identities i ON i.user_id=u.id WHERE i.provider=? AND i.subject=?",
                               (provider, subject)).fetchone()

    def users(self):
        with self.connect() as con:
            return con.execute("SELECT * FROM users").fetchall()

    def count_users(self):
        with self.connect() as con:
            return con.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def create_user(self, email, name=""):
        uid = secrets.token_hex(8)
        with self.connect() as con:
            con.execute("INSERT INTO users(id,email,name,created) VALUES(?,?,?,?)", (uid, email.lower(), name, int(time.time())))
        return self.user(uid)

    def link(self, provider, subject, uid):
        with self.connect() as con:
            con.execute("INSERT OR REPLACE INTO identities(provider,subject,user_id) VALUES(?,?,?)", (provider, subject, uid))

    def set_mfa(self, uid, on):
        with self.connect() as con:
            con.execute("UPDATE users SET mfa=? WHERE id=?", (1 if on else 0, uid))

    def touch_login(self, uid):
        with self.connect() as con:
            con.execute("UPDATE users SET last_login=? WHERE id=?", (int(time.time()), uid))

    def delete_user(self, uid):
        with self.connect() as con:
            for sql in ("DELETE FROM sessions WHERE user_id=?", "DELETE FROM identities WHERE user_id=?", "DELETE FROM users WHERE id=?"):
                con.execute(sql, (uid,))

    def challenge(self, email, link="", name=""):
        """A new 6-digit code for the e-mail address; returns (pid, code). The pid goes into the verify form."""
        pid, code = secrets.token_urlsafe(16), "%06d" % secrets.randbelow(1_000_000)
        with self.connect() as con:
            con.execute("DELETE FROM challenges WHERE expires<?", (int(time.time()),))
            con.execute("INSERT INTO challenges(pid,email,code_hash,expires,link,name) VALUES(?,?,?,?,?,?)",
                        (pid, email.lower(), _h(code), int(time.time()) + CODE_TTL, link, name))
        return pid, code

    def challenge_exists(self, pid):
        with self.connect() as con:
            return con.execute("SELECT 1 FROM challenges WHERE pid=? AND expires>?", (pid, int(time.time()))).fetchone() is not None

    def verify(self, pid, code):
        """The challenge row if the code is right (and uses it up), else None. Too many wrong tries burn it."""
        with self.connect() as con:
            row = con.execute("SELECT * FROM challenges WHERE pid=?", (pid,)).fetchone()
            if not row or row["expires"] < time.time() or row["tries"] >= CODE_TRIES:
                return None
            if not hmac.compare_digest(row["code_hash"], _h(code.strip())):
                con.execute("UPDATE challenges SET tries=tries+1 WHERE pid=?", (pid,))
                return None
            con.execute("DELETE FROM challenges WHERE pid=?", (pid,))
            return row

    def new_session(self, uid):
        token = secrets.token_urlsafe(32)
        with self.connect() as con:
            con.execute("DELETE FROM sessions WHERE expires<?", (int(time.time()),))
            con.execute("INSERT INTO sessions VALUES(?,?,?)", (_h(token), uid, int(time.time()) + settings.SESSION_DAYS * 86400))
        return token

    def session_user(self, token):
        if not token:
            return None
        with self.connect() as con:
            return con.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>?",
                               (_h(token), int(time.time()))).fetchone()

    def end_session(self, token):
        with self.connect() as con:
            con.execute("DELETE FROM sessions WHERE token_hash=?", (_h(token or ""),))
