"""One isolated jobwatch process per user: its own data folder (config, database, CVs, profile), its own port on
127.0.0.1 and its own scheduler. The gateway starts it on demand and proxies the user's requests to it."""
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from jobwatch.env import log
from jobwatch.gateway import settings

TEMPLATES = os.path.join(settings.ROOT, "templates")


def user_dir(uid):
    return os.path.join(settings.DATA, "users", uid)


def seed(uid):
    """First start of a user: the demo template as settings, a blank CV profile, a private ntfy topic."""
    d = user_dir(uid)
    cfg_path = os.path.join(d, "config.json")
    if os.path.exists(cfg_path):
        return d
    os.makedirs(os.path.join(d, "cv"), exist_ok=True)
    with open(os.path.join(TEMPLATES, "project-manager.json"), encoding="utf-8") as f:
        cfg = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
    cfg["public_url"] = "%s/u/%s/" % (settings.BASE_URL, uid)
    cfg["ntfy"] = {"enabled": True, "server": "https://ntfy.sh", "topic": "jobwatch-" + secrets.token_hex(6)}
    cfg["anthropic_api_key"] = ""
    cfg["email"] = {"enabled": False, "smtp_host": "smtp.gmail.com", "smtp_port": 587, "username": "", "password": "", "to": ""}
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(cfg_path, 0o600)
    except OSError:
        pass
    shutil.copy(os.path.join(TEMPLATES, "profile.example.json"), os.path.join(d, "profile.json"))
    return d


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Worker:
    def __init__(self, uid, proc, port):
        self.uid, self.proc, self.port, self.last_used = uid, proc, port, time.time()

    def alive(self):
        return self.proc.poll() is None


class Workers:
    def __init__(self):
        self._workers = {}
        self._lock = threading.Lock()

    def get(self, uid):
        """The user's running worker (started and waited for if needed), or None if it would not come up."""
        with self._lock:
            w = self._workers.get(uid)
            if w and w.alive():
                w.last_used = time.time()
                return w
            self._make_room()
            w = self._start(uid)
            if not w:
                return None
            self._workers[uid] = w
            return w

    def _start(self, uid):
        d = seed(uid)
        port = _free_port()
        env = dict(os.environ, JOBWATCH_DATA=d, JOBWATCH_DOCS=os.path.join(d, "docs"), JOBWATCH_PORT=str(port),
                   JOBWATCH_HOST="127.0.0.1", JOBWATCH_PASSWORD="", JOBWATCH_NO_SUBSCRIPTION="1")
        for k in list(env):
            if k.startswith(("BREVO_", "GOOGLE_", "FACEBOOK_", "CLAUDE_CODE_")):
                del env[k]   # a worker never sees the gateway's secrets
        logf = open(os.path.join(d, "worker.log"), "ab")
        proc = subprocess.Popen([sys.executable, os.path.join(settings.ROOT, "app.py")], env=env, stdout=logf, stderr=logf,
                                cwd=settings.ROOT)
        deadline = time.time() + 40
        while time.time() < deadline and proc.poll() is None:
            try:
                with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2):
                    log.info("worker for %s up on port %d", uid, port)
                    return Worker(uid, proc, port)
            except Exception:
                time.sleep(0.4)
        log.error("worker for %s did not start", uid)
        proc.kill()
        return None

    def _make_room(self):
        live = {u: w for u, w in self._workers.items() if w.alive()}
        self._workers = live
        while len(live) >= settings.MAX_WORKERS:
            oldest = min(live.values(), key=lambda w: w.last_used)
            self._stop(oldest)
            del live[oldest.uid]

    @staticmethod
    def _stop(w):
        w.proc.terminate()
        try:
            w.proc.wait(10)
        except subprocess.TimeoutExpired:
            w.proc.kill()

    def stop_user(self, uid):
        with self._lock:
            w = self._workers.pop(uid, None)
            if w:
                self._stop(w)

    def reap_idle(self):
        if not settings.IDLE_MINUTES:
            return
        cutoff = time.time() - settings.IDLE_MINUTES * 60
        with self._lock:
            for uid, w in list(self._workers.items()):
                if not w.alive() or w.last_used < cutoff:
                    self._stop(w)
                    del self._workers[uid]

    def stop_all(self):
        with self._lock:
            for w in self._workers.values():
                self._stop(w)
            self._workers.clear()


def delete_user_data(uid):
    shutil.rmtree(user_dir(uid), ignore_errors=True)
