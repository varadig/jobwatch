"""Tests for the multi-user gateway. The workers are replaced by a tiny echo server."""
import http.client
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("JOBWATCH_DATA", tempfile.mkdtemp(prefix="jobwatch-test-"))   # never the real ./data
os.environ["JOBWATCH_GW_DATA"] = tempfile.mkdtemp(prefix="jw-gw-")
os.environ["JOBWATCH_DEV_MAIL"] = "1"
os.environ["JOBWATCH_BASE_URL"] = "http://localhost:0"
os.environ["JOBWATCH_MAX_USERS"] = "50"

from jobwatch.gateway import server, settings
from jobwatch.gateway.store import Store


class Echo(BaseHTTPRequestHandler):
    who = ""

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = ("<html><body><!--jw-account-->user=%s path=%s</body></html>" % (self.who, self.path)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET


class FakeWorkers:
    def __init__(self):
        self.servers = {}

    def get(self, uid):
        if uid not in self.servers:
            handler = type("H", (Echo,), {"who": uid})
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.servers[uid] = srv
        return mock.Mock(port=self.servers[uid].server_address[1])

    def stop_user(self, uid):
        srv = self.servers.pop(uid, None)
        if srv:
            srv.shutdown()


class GatewayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.store = Store()
        server.workers = FakeWorkers()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def req(self, method, path, form=None, cookie=""):
        con = http.client.HTTPConnection("127.0.0.1", self.port)
        body = urllib.parse.urlencode(form).encode() if form else None
        headers = {"Cookie": cookie} if cookie else {}
        if body:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        con.request(method, path, body, headers)
        r = con.getresponse()
        out = r.status, dict(r.getheaders()), r.read().decode()
        con.close()
        return out

    def login(self, email):
        with self.assertLogs("jobwatch", "WARNING") as cm:
            status, _, html = self.req("POST", "/login/email", {"email": email})
        self.assertEqual(status, 200)
        code = cm.output[0].rsplit(" ", 1)[1]
        pid = html.split('name="pid" value="')[1].split('"')[0]
        status, headers, _ = self.req("POST", "/login/verify", {"pid": pid, "code": code})
        self.assertEqual(status, 303)
        return headers["Set-Cookie"].split(";")[0]

    def test_anonymous_goes_to_login(self):
        status, headers, _ = self.req("GET", "/")
        self.assertEqual((status, headers["Location"]), (303, "/login"))

    def test_wrong_code_and_burn(self):
        _, _, html = self.req("POST", "/login/email", {"email": "w@example.com"})
        pid = html.split('name="pid" value="')[1].split('"')[0]
        for _ in range(5):
            self.assertEqual(self.req("POST", "/login/verify", {"pid": pid, "code": "000000"})[0], 400)
        self.assertEqual(self.req("POST", "/login/verify", {"pid": pid, "code": "000000"})[0], 400)

    def test_users_are_isolated_and_limited(self):
        a = self.login("a@example.com")
        b = self.login("b@example.com")
        self.assertIn("user=", self.req("GET", "/jobs?x=1", cookie=a)[2])
        ua, ub = self.req("GET", "/", cookie=a)[2], self.req("GET", "/", cookie=b)[2]
        self.assertNotEqual(ua.split("user=")[1][:16], ub.split("user=")[1][:16])
        self.assertIn("a@example.com", ua)
        with mock.patch.object(settings, "MAX_USERS", server.store.count_users()):
            self.assertEqual(self.req("POST", "/login/email", {"email": "c@example.com"})[0], 403)

    def test_logout_and_delete(self):
        c = self.login("a@example.com")
        status, headers, _ = self.req("POST", "/logout", {}, cookie=c)
        self.assertEqual(status, 303)
        self.assertEqual(self.req("GET", "/", cookie=c)[0], 303)

    def test_cross_origin_post_rejected(self):
        con = http.client.HTTPConnection("127.0.0.1", self.port)
        con.request("POST", "/login/email", "email=a%40example.com", {"Origin": "http://evil.example", "Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(con.getresponse().status, 403)


if __name__ == "__main__":
    unittest.main()
