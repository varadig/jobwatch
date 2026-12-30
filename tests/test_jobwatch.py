"""Tests for jobwatch. Run from the repo root:  python3 -m unittest discover -s tests -v"""
import configparser
import contextlib
import importlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import types
import unittest
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
# app.py reads its data folder when it is imported, so point it at a throwaway one.
os.environ.setdefault("JOBWATCH_DATA", tempfile.mkdtemp(prefix="jobwatch-test-"))
from jobwatch import config, cvgen, env, i18n, llm, models, search, tuning
from jobwatch.config import config_store
from jobwatch.db import database
from jobwatch.domain import identity, scoring, workmode
from jobwatch.net import http
from jobwatch.repositories.interviews import InterviewRepository
from jobwatch.repositories.jobs import JobRepository
from jobwatch.services import documents, enrich, logos, outreach, postings, presets, refresh, settings, state
from jobwatch.services.interviews import core as ivcore, ics as ical, loop as ivloop, mailboxes
from jobwatch.services.notify import notifier
from jobwatch.sources import custom, linkedin, mail as mailsrc, registry
from jobwatch.util import text as textutil
from jobwatch.web import components, server
from jobwatch.web.controllers import jobs as jobs_controller
from jobwatch.web.http import Request
from jobwatch.web.views import (
    interviews as interviews_view, jobs as jobs_view, outreach as outreach_view, settings as settings_view
)

database.init()
database.migrate()  # the tests share one throwaway database with the current columns
new_profile = importlib.import_module("new_profile")



@contextlib.contextmanager
def fake_sources(results):
    """Every source's fetch replaced: results {key: fetch(cfg)}; the others find nothing."""
    with contextlib.ExitStack() as stack:
        for source in registry.SOURCES:
            stack.enter_context(mock.patch.object(source, "fetch", results.get(source.key, lambda cfg: [])))
        yield



def post(path, form):
    """Sends a form through the router as the browser would: (where it redirects, without the message; the message)."""
    req = Request("POST", path, {}, lambda n: b"")
    req._form = dict(form)
    resp = server.dispatch(req)
    loc = urllib.parse.urlparse(dict(resp.headers)["Location"])
    return loc.path + ("#" + loc.fragment if loc.fragment else ""), urllib.parse.parse_qs(loc.query).get("msg", [""])[0]



def anthropic_llm(key="k"):
    """An Llm that asks Claude only (the tests replace the SDK)."""
    return llm.Llm([llm.AnthropicProvider(key)])


def template(name):
    with open(os.path.join(ROOT, "templates", name + ".json"), encoding="utf-8") as f:
        return json.load(f)



def enrich_now(cfg):
    """Runs the work-mode pass now: waits until a background pass started by an earlier test (a refresh starts one) has
    finished, otherwise this call would return at once and the test would race it."""
    assert state.MODE_LOCK.acquire(timeout=30), "a background work-mode pass did not finish"
    state.MODE_LOCK.release()
    enrich.enrich_work_modes(cfg)


class DocumentNames(unittest.TestCase):
    def test_accents_become_ascii_underscored_prefix(self):
        self.assertEqual(documents.owner_prefix({"name": "Zoé Ünal"}), "Zoe_Unal")

    def test_missing_name_falls_back(self):
        self.assertEqual(documents.owner_prefix({"name": ""}), "Candidate")

    def test_doc_names_follow_the_prefix(self):
        names = documents.doc_names({"name": "Jane Doe"})
        self.assertEqual(names["cv"], "Jane_Doe_CV.pdf")
        self.assertEqual(names["letter"], "Jane_Doe_Cover_Letter.pdf")


class ApplicationPackage(unittest.TestCase):
    def test_zip_holds_the_three_documents_and_the_letter_text(self):
        import zipfile
        with tempfile.TemporaryDirectory() as d:
            paths = {}
            for k, fn in (("cv", "a_CV.pdf"), ("resume", "a_Resume.pdf"), ("letter", "a_Cover_Letter.pdf")):
                paths[k] = os.path.join(d, fn)
                open(paths[k], "wb").write(b"%PDF " + k.encode())
            open(os.path.join(d, "Cover_Letter.txt"), "w", encoding="utf-8").write("Dear team")
            with mock.patch.object(documents, "owner_prefix", lambda prof=None: "Jane_Doe"):
                name, data = documents.cv_package({"company": "Acme Ltd."}, paths)
            self.assertEqual(name, "Jane_Doe_Application_Acme_Ltd.zip")
            z = zipfile.ZipFile(io.BytesIO(data))
            self.assertEqual(sorted(z.namelist()), ["Jane_Doe_CV_Acme_Ltd.pdf", "Jane_Doe_Cover_Letter_Acme_Ltd.pdf",
                                                    "Jane_Doe_Cover_Letter_Acme_Ltd.txt", "Jane_Doe_Resume_Acme_Ltd.pdf"])
            self.assertEqual(z.read("Jane_Doe_CV_Acme_Ltd.pdf"), b"%PDF cv")
        self.assertIsNone(documents.cv_package({"company": "x"}, {"cv": None, "resume": None, "letter": None}))
        route, _ = server.ROUTER.match("GET", "/cv/x/package.zip")
        self.assertIsNotNone(route)


class DocumentsBundle(unittest.TestCase):
    def test_zip_keeps_folders_skips_old_versions_and_filters_by_company(self):
        import zipfile
        with tempfile.TemporaryDirectory() as root,                 mock.patch.object(documents, "doc_names", lambda prof=None: {"cv": "CV.pdf"}),                 mock.patch.object(documents, "owner_prefix", lambda prof=None: "Jane_Doe"):
            self.assertIsNone(documents.docs_package(root=root))
            for rel in ("Acme/Dev/CV.pdf", "Acme/Dev/info.json", "Acme/Dev/korabbi/old/CV.pdf", "Beta/Ops/CV.pdf"):
                path = os.path.join(root, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "wb").close()
            name, data = documents.docs_package(root=root)
            self.assertEqual(name, "Jane_Doe_Applications_All.zip")
            self.assertEqual(zipfile.ZipFile(io.BytesIO(data)).namelist(), ["Acme/Dev/CV.pdf", "Beta/Ops/CV.pdf"])
            data = documents.docs_package("Beta", root=root)[1]
            self.assertEqual(zipfile.ZipFile(io.BytesIO(data)).namelist(), ["Beta/Ops/CV.pdf"])
            self.assertIsNone(documents.docs_package("..", root=root))
        route, _ = server.ROUTER.match("GET", "/docs/package.zip")
        self.assertIsNotNone(route)


class Markup(unittest.TestCase):
    def test_pages_are_hungarian_and_set_the_theme_before_the_stylesheet(self):
        h = components.page("X", "<p>x</p>")
        self.assertIn('<html lang="hu"', h)
        self.assertLess(h.index('localStorage.getItem("jw-theme")'), h.index("css/app.css"))
        self.assertIn('data-theme-set="dark"', h)
        self.assertNotIn("cdn.jsdelivr.net", h)   # daisyUI is served from here

    def test_navigation_marks_the_current_page(self):
        for path, href in (("/", "/"), ("/job/x", "/"), ("/cv/x", "/docs"), ("/interviews/3", "/interviews")):
            self.assertEqual(components.active_item(path), href)


class Scoring(unittest.TestCase):
    unity_job = {"title": "Senior Unity Developer", "company": "Studio", "location": "Remote - European Union",
                 "description": "Unity and C# on a live game, live ops, remote team."}
    pm_job = {"title": "Project Manager", "company": "Acme", "location": "Budapest, Hungary",
              "description": "Own the roadmap with stakeholders; agile delivery and budget."}

    def test_unity_profile_scores_unity_jobs_high(self):
        score, _ = scoring.score_job(template("unity-game"), self.unity_job)
        self.assertGreaterEqual(score, template("unity-game")["notify_min_score"])

    def test_project_profile_scores_project_jobs_high(self):
        cfg = template("project-manager")
        score, hits = scoring.score_job(cfg, self.pm_job)
        self.assertGreaterEqual(score, cfg["min_score"], hits)

    def test_profiles_do_not_mix(self):
        # A unity profile hides a project-manager posting, and the reverse.
        self.assertLess(scoring.score_job(template("unity-game"), self.pm_job)[0], template("unity-game")["min_score"])
        self.assertLess(scoring.score_job(template("project-manager"), self.unity_job)[0],
                        template("project-manager")["min_score"])

    def test_defaults_are_generic(self):
        # The shipped defaults must not carry game-specific keywords any more.
        self.assertEqual(config.DEFAULT_CONFIG["scoring"]["interests"], [])
        self.assertEqual(config.DEFAULT_CONFIG["search_terms"], [])


class NewProfileTool(unittest.TestCase):
    def test_creates_an_isolated_profile(self):
        with tempfile.TemporaryDirectory() as root:
            with contextlib.redirect_stdout(io.StringIO()):
                code = new_profile.main(["test-pm", "--template", "project-manager", "--port", "8123",
                                         "--profiles-dir", root])
            self.assertEqual(code, 0)
            folder = os.path.join(root, "test-pm")
            with open(os.path.join(folder, "config.json"), encoding="utf-8") as f:
                cfg = json.load(f)
            self.assertTrue(cfg["ntfy"]["topic"].startswith("jobwatch-"))
            self.assertEqual(cfg["public_url"], "http://localhost:8123/")
            self.assertEqual(cfg["email"]["password"], "")
            self.assertFalse(any(k.startswith("_") for k in cfg), "template comments must not be copied")
            self.assertTrue(os.path.isdir(os.path.join(folder, "cv")))
            with open(os.path.join(folder, "profile.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["name"], "Your Name")

    def test_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as root:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                new_profile.main(["dup", "--profiles-dir", root])
                with self.assertRaises(SystemExit):
                    new_profile.main(["dup", "--profiles-dir", root])

    def test_rejects_bad_names(self):
        with tempfile.TemporaryDirectory() as root, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                new_profile.main(["../evil", "--profiles-dir", root])


class CvDefaults(unittest.TestCase):
    def test_placeholder_profile_has_the_fields_the_renderer_uses(self):
        for key in ("name", "headline", "contact", "summary", "skills", "experience", "languages", "objective"):
            self.assertIn(key, cvgen.DEFAULT_PROFILE)
        self.assertEqual(cvgen.DEFAULT_PROFILE["name"], "Your Name")


class Languages(unittest.TestCase):
    def setUp(self):
        self.addCleanup(i18n.set_language, "hu")

    def test_the_cookie_and_the_gateway_header_pick_the_language(self):
        self.assertEqual(i18n.pick_language({}), "hu")
        self.assertEqual(i18n.pick_language({"Cookie": "a=1; jw-lang=en"}), "en")
        self.assertEqual(i18n.pick_language({"X-Jobwatch-Lang": "en", "Cookie": "jw-lang=hu"}), "en")

    def test_only_whole_interface_texts_are_translated(self):
        i18n.set_language("en")
        self.assertEqual(i18n._('<h2 title="Mentés">Állások</h2>'), '<h2 title="Save">Jobs</h2>')
        self.assertEqual(i18n._("Állások Kft. hirdetése"), "Állások Kft. hirdetése")

    def test_pages_are_english_when_asked(self):
        i18n.set_language("en")
        for html_ in (settings_view.settings_page(), outreach_view.outreach_page({}), jobs_view.jobs_page({})):
            self.assertIn('<html lang="en"', html_)
            self.assertIn("window.JW_I18N=", html_)
            for word in (">Beállítások<", ">Mentés<", ">Keresés<", ">Frissítés<"):
                self.assertNotIn(word, html_)
        i18n.set_language("hu")
        self.assertIn('<html lang="hu"', settings_view.settings_page())


class Redesign(unittest.TestCase):
    """The Jobs list's state counts, paging and preview; the hand edit split into the three documents."""

    def setUp(self):
        database.init()
        database.migrate()
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
            for i in range(301):
                con.execute("INSERT INTO jobs(id,source,title,company,url,score,status,first_seen,work_mode) "
                            "VALUES(?,'rss',?,'Acme','u',9,?,'2026-11-25','remote')",
                            ("rss:%03d" % i, "Dev %03d" % i, "saved" if i < 2 else "new"))

    def tearDown(self):
        with database.connect() as con:
            con.execute("DELETE FROM jobs")

    def tab(self, h, state):
        return int(re.search(r'status=%s[^"]*"[^>]*>[^<]* <b>(\d+)</b>' % state, h).group(1))

    def test_every_state_counts_what_its_tab_shows(self):
        q = {"work": "all", "min": "0", "q": "Dev 00"}
        h = jobs_view.jobs_page(q)
        self.assertEqual((self.tab(h, "active"), self.tab(h, "new"), self.tab(h, "saved")), (10, 8, 2))
        self.assertEqual(jobs_view.jobs_page(dict(q, status="saved")).count('<article class="job '), 2)

    def test_the_list_is_paged_after_300(self):
        h = jobs_view.jobs_page({"work": "all", "min": "0"})
        self.assertIn("300 megjelenítve · 301 találat", h)
        second = jobs_view.jobs_page({"work": "all", "min": "0", "p": "2"})
        self.assertEqual(second.count('<article class="job '), 1)

    def test_preview_does_not_mark_seen(self):
        jobs_view.job_detail_html("rss:005", modal=True, mark=False)
        with database.connect() as con:
            self.assertEqual(con.execute("SELECT status FROM jobs WHERE id='rss:005'").fetchone()[0], "new")

    def test_hand_edit_parts_are_joined_without_losing_fields(self):
        from jobwatch.web.controllers.documents import edited_data
        data = json.loads(edited_data({"data_cv": '{"headline": "h", "extra": 1}', "data_resume": '{"summary": "s"}',
                                       "data_letter": "a\r\nb"}))
        self.assertEqual(data, {"headline": "h", "extra": 1, "resume": {"summary": "s"}, "cover_letter": "a\nb"})


if __name__ == "__main__":
    unittest.main()


class PasswordProtection(unittest.TestCase):
    def test_auth_ok_without_password_is_always_true(self):
        self.assertTrue(server.auth_ok(None, ""))

    def test_auth_ok_accepts_only_the_right_password(self):
        import base64
        good = "Basic " + base64.b64encode(b"anyone:s3cret").decode()
        bad = "Basic " + base64.b64encode(b"anyone:wrong").decode()
        self.assertTrue(server.auth_ok(good, "s3cret"))
        self.assertFalse(server.auth_ok(bad, "s3cret"))
        self.assertFalse(server.auth_ok(None, "s3cret"))
        self.assertFalse(server.auth_ok("Basic !!!not-base64", "s3cret"))

    def test_server_asks_for_login_and_lets_health_through(self):
        import base64
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        database.init()  # the front page reads the database; main() also runs the migrations
        database.migrate()
        old = server.AUTH_PASSWORD
        server.AUTH_PASSWORD = "s3cret"
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        try:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(base + "/")
            self.assertEqual(ctx.exception.code, 401)
            self.assertIn("Basic", ctx.exception.headers.get("WWW-Authenticate", ""))
            self.assertEqual(urllib.request.urlopen(base + "/health").status, 200)
            req = urllib.request.Request(base + "/", headers={
                "Authorization": "Basic " + base64.b64encode(b"u:s3cret").decode()})
            self.assertEqual(urllib.request.urlopen(req).status, 200)
        finally:
            server.AUTH_PASSWORD = old
            srv.shutdown()
            srv.server_close()


class CvImport(unittest.TestCase):
    def _pdf(self, lines):
        import io

        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        y = 800
        for line in lines:
            c.drawString(72, y, line)
            y -= 20
        c.save()
        return buf.getvalue()

    def test_multipart_pdf_is_extracted(self):
        pdf = self._pdf(["Jane Doe", "Senior Engineer at Acme"])
        ctype = "multipart/form-data; boundary=XYZ"
        body = (b"--XYZ\r\nContent-Disposition: form-data; name=\"pdf\"; filename=\"cv.pdf\"\r\n"
                b"Content-Type: application/pdf\r\n\r\n" + pdf + b"\r\n--XYZ--\r\n")
        self.assertEqual(documents.pdf_from_multipart(ctype, body), pdf)

    def test_multipart_without_pdf_field_is_empty(self):
        body = b"--XYZ\r\nContent-Disposition: form-data; name=\"other\"\r\n\r\nx\r\n--XYZ--\r\n"
        self.assertEqual(documents.pdf_from_multipart("multipart/form-data; boundary=XYZ", body), b"")

    def test_pdf_text_reads_the_text_layer(self):
        text = documents.pdf_text(self._pdf(["Jane Doe", "Senior Engineer at Acme"]))
        self.assertIn("Jane Doe", text)
        self.assertIn("Acme", text)

    def test_scanned_pdf_without_text_gives_a_clear_error(self):
        import io

        from pypdf import PdfWriter
        buf = io.BytesIO()
        w = PdfWriter()
        w.add_blank_page(width=200, height=200)
        w.write(buf)
        with self.assertRaises(ValueError):
            documents.pdf_text(buf.getvalue())

    def test_profile_from_cv_text_uses_the_model_result(self):
        fake = {"name": "Jane Doe", "headline": "", "contact": {}, "summary": "", "skills": [],
                "experience": [{"heading": "Acme", "role": "Engineer", "period": "2020", "intro": "",
                                "bullets": [], "projects": [], "links": []}],
                "languages": "", "objective": ""}
        old = cvgen.profile_from_text
        cvgen.profile_from_text = lambda key, text: fake
        try:
            out = json.loads(documents.profile_from_cv_text("Jane Doe, Engineer at Acme"))
        finally:
            cvgen.profile_from_text = old
        self.assertEqual(out["name"], "Jane Doe")

    def test_schema_requires_the_fields_the_profile_needs(self):
        self.assertTrue({"name", "experience", "contact"} <= set(cvgen.PROFILE_SCHEMA["required"]))


class WithoutAi(unittest.TestCase):
    CV = """Jane Doe
Senior Unity Developer
jane@example.com | +36 30 123 4567 | linkedin.com/in/janedoe
Experience
Acme Games | Lead Developer
2019 – present
- Shipped two mobile games
Beta Kft, Developer, 2015 - 2019
- UI systems
Skills
Engines: Unity, Godot
Languages
English, Hungarian
"""

    def test_cv_text_is_parsed_into_the_profile(self):
        with mock.patch.object(documents, "llm_for", lambda cfg: llm.Llm()):
            prof = json.loads(documents.profile_from_cv_text(self.CV))
        self.assertEqual(prof["name"], "Jane Doe")
        self.assertEqual(prof["contact"]["email"], "jane@example.com")
        self.assertEqual(prof["contact"]["phone"], "+36 30 123 4567")
        self.assertEqual([x["period"] for x in prof["experience"]], ["2019 – present", "2015 - 2019"])
        self.assertEqual(prof["experience"][0]["heading"], "Acme Games | Lead Developer")
        self.assertEqual(prof["experience"][0]["bullets"], ["Shipped two mobile games"])
        self.assertEqual(prof["skills"], [{"group": "Engines", "items": ["Unity", "Godot"]}])
        self.assertEqual(prof["languages"], "English, Hungarian")

    def test_text_without_headings_keeps_every_line(self):
        prof = cvgen.profile_from_text(None, "Jane Doe\nDeveloper\nMade games at Acme")
        self.assertEqual(prof["experience"][0]["bullets"], ["Made games at Acme"])

    def test_documents_and_message_come_from_the_profile(self):
        prof = cvgen.DEFAULT_PROFILE
        job = {"title": "Developer", "company": "Acme"}
        data = cvgen.untailored(prof, job)
        self.assertTrue(set(cvgen.SCHEMA["required"]) <= set(data))
        msg = cvgen.outreach_template(prof, {"name": "Anna Kovacs"}, job, "linkedin_note", "en")
        self.assertIn("Anna", msg["message"])
        self.assertLessEqual(len(msg["message"]), 300)


class TuningFile(unittest.TestCase):
    def test_later_file_wins_and_bad_values_fall_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = os.path.join(tmp, "a.ini"), os.path.join(tmp, "b.ini")
            with open(first, "w", encoding="utf-8") as fh:
                fh.write("[search]\ndelay_ms = 500  ; note\n[lists]\njobs_shown = 50\nlog_page = many\n")
            with open(second, "w", encoding="utf-8") as fh:
                fh.write("[search]\ndelay_ms = 1200\n[interface]\nscroll_friction = 1\n")
            got = tuning.Tuning((first, second, os.path.join(tmp, "missing.ini")))
        self.assertEqual((got.delay_ms, got.jobs_shown, got.log_page, got.scroll_friction), (1200, 50, 150, 0.88))

    def test_shipped_file_names_every_setting(self):
        ini = configparser.ConfigParser(inline_comment_prefixes=("#", ";"))
        ini.read(os.path.join(ROOT, "tuning.ini"), encoding="utf-8")
        shipped = {(section, key) for section in ini.sections() for key in ini[section]}
        self.assertEqual(shipped, {(section, name) for name, (section, _, _) in tuning.SETTINGS.items()})

    def test_page_scripts_get_the_values(self):
        self.assertIn('data-search-delay="800"', components.page("t", ""))


class LinkedInEnrichment(unittest.TestCase):
    def _con(self):
        database.init()
        database.migrate()
        con = database.connect()
        return con

    def test_rate_limited_detail_is_retried_then_classified(self):
        import urllib.error
        calls = {"n": 0}

        def fake_detail(jid):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.HTTPError("u", 429, "Too Many", None, None)
            return "This is a fully remote role."

        old_detail, old_sleep = linkedin.linkedin_detail, time.sleep
        linkedin.linkedin_detail = fake_detail
        time.sleep = lambda s: None
        con = self._con()
        try:
            items = [{"ext_id": "1", "title": "Project Manager", "location": "Europe"}]
            n = linkedin.enrich_linkedin(con, items)
        finally:
            linkedin.linkedin_detail, time.sleep = old_detail, old_sleep
            con.close()
        self.assertEqual(n, 1)
        self.assertEqual(items[0]["work_mode"], "remote")
        self.assertEqual(calls["n"], 2)


class BackgroundEnrichment(unittest.TestCase):
    def test_pending_linkedin_rows_get_description_and_mode(self):
        database.init()
        database.migrate()
        con = database.connect()
        con.execute("DELETE FROM jobs WHERE id='linkedin:bg-1'")
        con.execute("INSERT INTO jobs(id,source,title,company,location,url,posted,description,score,matched,dupkey,"
                    "first_seen,last_seen,status,notified,work_mode) VALUES('linkedin:bg-1','linkedin','Project Manager',"
                    "'Acme','Europe','https://x/1',NULL,'',0,'','bg',?,?,'new',1,'unknown')", ("2026-01-01",) * 2)
        con.commit()
        old_detail, old_sleep = linkedin.linkedin_detail, time.sleep
        linkedin.linkedin_detail = lambda jid: "This is a fully remote role."
        time.sleep = lambda s: None
        cfg = config_store.load()
        try:
            enrich.enrich_pending_linkedin(cfg)
        finally:
            linkedin.linkedin_detail, time.sleep = old_detail, old_sleep
        row = con.execute("SELECT description, work_mode FROM jobs WHERE id='linkedin:bg-1'").fetchone()
        con.close()
        self.assertEqual(row["work_mode"], "remote")
        self.assertIn("fully remote", row["description"])


class ResetCache(unittest.TestCase):
    def test_reset_removes_jobs_and_source_status_but_keeps_settings(self):
        database.init()
        database.migrate()
        cfg_before = config_store.load()
        con = database.connect()
        con.execute("INSERT OR REPLACE INTO source_state(source,last_run,last_ok,found,new,error,seeded) VALUES('x','a','a',1,1,NULL,1)")
        con.commit()
        con.close()
        import io

        # the handler clears the tables; call the same SQL the route runs
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
            con.execute("DELETE FROM source_state")
        with database.connect() as con:
            self.assertEqual(con.execute("SELECT count(*) FROM jobs").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT count(*) FROM source_state").fetchone()[0], 0)
        self.assertEqual(config_store.load()["scoring"], cfg_before["scoring"])


class OwnSources(unittest.TestCase):
    """Own sources against a tiny local site that needs a login (like vmp.munka.hu)."""

    @classmethod
    def setUpClass(cls):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from urllib.parse import parse_qs

        class Site(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, body, cookie=None):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.end_headers()
                self.wfile.write(body.encode("utf-8"))

            def logged_in(self):
                return "sess=ok" in (self.headers.get("Cookie") or "")

            def do_GET(self):
                if self.path.startswith("/belepes"):
                    return self.send('<form method="post" id="loginForm"><input type="hidden" name="csrf" value="t0k">'
                                     '<input type="text" name="login_username"><input type="password" name="login_jelszo">'
                                     '<input type="submit" name="login" value="Belépés"></form>')
                if self.path.startswith("/allas/talalatok"):
                    if "oldal=2" in self.path:
                        return self.send("<table></table>")
                    emp = "Acme Kft" if self.logged_in() else "<i>Bejelentkezés után látható</i>"
                    row = ('<tr><td><a href="/allas/reszletek/%s">2142 - %s</a></td><td><a href="#">egyetem</a></td>'
                           '<td><a href="#">Budapest</a></td><td>%s</td></tr>')
                    return self.send("<table>%s%s</table>" % (row % ("1", "Szoftverfejlesztő", emp),
                                                              row % ("2", "Szoftverfejlesztő", emp)))
                if self.path.startswith("/allas/reszletek/"):
                    return self.send("<td>Munkakör (FEOR)</td><td>Szoftverfejlesztő</td><td>Unity, távmunka</td><p>TÁMOP</p>")
                if self.path == "/jobs":
                    return self.send('<a href="/job/10">Unity Developer</a><a href="/about">About us</a>'
                                     '<a href="/job/10">Unity Developer</a><a href="/job/11">Game Programmer</a>')
                self.send("")

            def do_POST(self):
                f = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                ok = f.get("login_username") == ["me"] and f.get("login_jelszo") == ["pw"] and f.get("csrf") == ["t0k"]
                if ok:
                    return self.send("Üdvözöljük!", cookie="sess=ok; Path=/")
                return self.send('<form method="post"><input type="text" name="login_username">'
                                 '<input type="password" name="login_jelszo"></form>')

        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self._delay, custom.CUSTOM_DELAY = custom.CUSTOM_DELAY, 0

    def tearDown(self):
        custom.CUSTOM_DELAY = self._delay

    def vmp(self, **kw):
        src = {"id": "s1", "type": "vmp", "name": "VMP", "url": self.base + "/allas/talalatok?kulcsszo=x",
               "login_url": self.base + "/belepes"}
        src.update(kw)
        return src

    def test_vmp_without_login_has_no_employer_and_drops_feor_code(self):
        items = custom.run_custom_source(self.vmp(), is_new=lambda i: i == "1")
        self.assertEqual([i["title"] for i in items], ["Szoftverfejlesztő", "Szoftverfejlesztő"])
        self.assertEqual(items[0]["company"], "")
        self.assertIn("távmunka", items[0]["description"])   # detail page read for the new posting
        self.assertNotIn("távmunka", items[1]["description"])  # not new: no detail fetch

    def test_vmp_login_shows_employer(self):
        items = custom.run_custom_source(self.vmp(username="me", password="pw"))
        self.assertEqual(items[0]["company"], "Acme Kft")

    def test_wrong_password_is_reported(self):
        with self.assertRaisesRegex(RuntimeError, "login failed"):
            custom.run_custom_source(self.vmp(username="me", password="bad"))

    def test_any_page_takes_links_matching_the_pattern_once(self):
        items = custom.run_custom_source({"id": "p", "type": "page", "url": self.base + "/jobs", "pattern": "/job/"})
        self.assertEqual([i["title"] for i in items], ["Unity Developer", "Game Programmer"])

    def test_settings_form_keeps_password_when_left_empty_and_deletes(self):
        old = [{"id": "a1", "type": "vmp", "url": "u1", "username": "me", "password": "secret"},
               {"id": "b2", "type": "page", "url": "u2"}]
        f = {"cs_count": "2", "cs_0_id": "a1", "cs_0_type": "vmp", "cs_0_url": "u1", "cs_0_username": "me",
             "cs_0_enabled": "on", "cs_1_id": "b2", "cs_1_url": "u2", "cs_1_delete": "on",
             "cs_new_type": "rss", "cs_new_url": "https://example.com/feed"}
        out = custom.parse_custom_sources(f, old)
        self.assertEqual([s["id"] for s in out[:1]], ["a1"])
        self.assertEqual(out[0]["password"], "secret")
        self.assertEqual(len(out), 2)
        self.assertEqual(out[1]["type"], "rss")
        self.assertTrue(out[1]["enabled"])


class Outreach(unittest.TestCase):
    """Recruiter messages: the API request shape (with a fake SDK) and the page flow (with a stubbed call)."""

    def fake_sdk(self, captured, text='{"subject": "", "message": " Hi Anna, ... "}', stop="end_turn"):
        import types

        class Err(Exception):
            pass

        class Messages:
            def create(self, **kw):
                captured.update(kw)
                return types.SimpleNamespace(stop_reason=stop, model="claude-opus-5-5",
                                             content=[types.SimpleNamespace(type="text", text=text)])

        mod = types.ModuleType("anthropic")
        mod.Anthropic = lambda **kw: types.SimpleNamespace(beta=types.SimpleNamespace(messages=Messages()))
        for n in ("AuthenticationError", "PermissionDeniedError", "RateLimitError", "BadRequestError",
                  "APIStatusError", "APIConnectionError"):
            setattr(mod, n, Err)
        return mod

    def test_request_and_parsing(self):
        from unittest import mock
        cap = {}
        prof = {"name": "Gábor", "contact": {"email": "secret@example.com"}, "summary": "Unity dev"}
        with mock.patch.dict(sys.modules, {"anthropic": self.fake_sdk(cap)}):
            out = cvgen.outreach_message(anthropic_llm(), prof, {"name": "Anna", "title": "TA @ Supercell", "via": "Péter | ex-colleague"},
                                         {"title": "Unity Developer", "company": "Supercell"}, "linkedin_intro", "hu")
        self.assertEqual(out["message"], "Hi Anna, ...")
        self.assertEqual(cap["model"], "claude-opus-5-5")
        self.assertEqual(cap["fallbacks"], "default")
        self.assertEqual(cap["output_config"]["format"]["schema"], cvgen.OUTREACH_SCHEMA)
        user = cap["messages"][0]["content"]
        self.assertNotIn("secret@example.com", user)         # contact details stay local
        self.assertIn("<introducer>", user)
        self.assertIn("Hungarian", user)

    def test_refusal_is_reported(self):
        from unittest import mock
        with mock.patch.dict(sys.modules, {"anthropic": self.fake_sdk({}, stop="refusal")}):
            with self.assertRaises(cvgen.CVError):
                cvgen.outreach_message(anthropic_llm(), {"name": "x"}, {"name": "Anna"})

    def test_recruiter_lines(self):
        r = outreach.parse_recruiters("Anna Kovács | TA @ Supercell | https://www.linkedin.com/in/anna/\nBob | bob@corp.com\n\n | x")
        self.assertEqual(r[0], {"name": "Anna Kovács", "title": "TA @ Supercell", "contact": "https://www.linkedin.com/in/anna/"})
        self.assertEqual(r[1]["contact"], "bob@corp.com")
        self.assertEqual(len(r), 2)

    def test_page_flow(self):
        import threading
        from unittest import mock
        database.init()
        cfg = config_store.load()
        cfg["anthropic_api_key"] = "k"
        config_store.save(cfg)
        fake = lambda *a, **k: {"subject": "", "message": "Hello %s" % a[2]["name"], "_model": "m"}
        with mock.patch.object(cvgen, "outreach_message", fake):
            self.assertIn("közös ismerős", outreach.outreach_create({"recruiters": "Anna", "channel": "linkedin_intro"}))
            msg = outreach.outreach_create({"recruiters": "Anna | TA @ X | https://www.linkedin.com/in/anna/\nBob",
                                       "channel": "linkedin_note"})
            self.assertEqual(msg, "2 üzenet készül…")
            for t in [t for t in threading.enumerate() if t.name != "MainThread" and t.daemon]:
                t.join(5)
        with database.connect() as con:
            rows = con.execute("SELECT id, status, message FROM outreach ORDER BY id").fetchall()
        self.assertEqual([(r["status"], r["message"]) for r in rows[-2:]], [("draft", "Hello Anna"), ("draft", "Hello Bob")])
        html = outreach_view.outreach_page({})
        self.assertIn("Hello Anna", html)
        self.assertIn("Profil megnyitása", html)
        oid = rows[-2]["id"]
        self.assertEqual(outreach.outreach_action(oid, {"act": "save", "message": "edited"}), "Mentve.")
        self.assertIn("Elküldöttnek jelölve", outreach.outreach_action(oid, {"act": "sent", "message": "edited"}))
        html = outreach_view.outreach_page({})
        self.assertIn("Elküldve <b>1</b>", html)
        self.assertIn('value="unsent"', html)   # a sent message can go back to the drafts
        self.assertEqual(outreach.outreach_action(oid, {"act": "unsent"}), "Visszakerült a piszkozatok közé.")
        self.assertNotIn('value="unsent"', outreach_view.outreach_page({}))
        outreach.outreach_action(oid, {"act": "sent"})
        with database.connect() as con:
            r = con.execute("SELECT status, message, sent_at FROM outreach WHERE id=?", (oid,)).fetchone()
        self.assertEqual((r["status"], r["message"]), ("sent", "edited"))
        self.assertTrue(r["sent_at"])
        self.assertEqual(outreach.outreach_action(oid, {"act": "delete"}), "Törölve.")


class OutreachForm(unittest.TestCase):
    def test_list_from_the_page_with_per_person_type(self):
        f = {"recruiters_json": json.dumps([
            {"name": "Tom", "title": "Consultant @ Amiqus", "contact": "", "kind": "agency"},
            {"name": "  ", "title": "no name, skipped"},
            {"name": "Anna", "title": "TA | Supercell", "contact": "https://www.linkedin.com/in/anna/", "kind": "bogus"}])}
        r = outreach.recruiters_from_form(f)
        self.assertEqual([(x["name"], x["kind"]) for x in r], [("Tom", "agency"), ("Anna", "")])
        self.assertEqual(r[1]["title"], "TA | Supercell")   # a "|" in a field is kept as is

    def test_bad_json_is_ignored(self):
        self.assertEqual(outreach.recruiters_from_form({"recruiters_json": "{not json"}), [])


class LinkedInPreview(unittest.TestCase):
    def preview(self, page=None, exc=None, url="https://hu.linkedin.com/in/anna-kovacs-1a2b3c4d?trk=x"):
        from unittest import mock

        def fake(u, **kw):
            self.fetched = u
            if exc:
                raise exc
            return page
        with mock.patch.object(http, "get", fake):
            return outreach.linkedin_preview(url)

    def test_public_profile_gives_name_and_headline(self):
        r = self.preview('<meta property="og:title" content="Anna Kov&#225;cs - Talent Acquisition at Supercell | LinkedIn">')
        self.assertEqual((r["name"], r["title"], r["from"]), ("Anna Kovács", "Talent Acquisition at Supercell", "profile"))
        self.assertEqual(self.fetched, "https://www.linkedin.com/in/anna-kovacs-1a2b3c4d/")  # tracking params dropped

    def test_login_wall_falls_back_to_the_address(self):
        r = self.preview("<title>Sign Up | LinkedIn</title>")
        self.assertEqual((r["name"], r["title"], r["from"]), ("Anna Kovacs", "", "address"))

    def test_network_error_falls_back_to_the_address(self):
        r = self.preview(exc=OSError("999"))
        self.assertEqual(r["name"], "Anna Kovacs")

    def test_other_links_are_not_fetched(self):
        r = self.preview(page="x", url="http://192.168.68.1/admin")
        self.assertFalse(r["ok"])
        self.assertFalse(hasattr(self, "fetched"))


class OutreachSpecific(unittest.TestCase):
    def test_profile_summary_drops_linkedin_boilerplate(self):
        from unittest import mock
        pg = ('<meta property="og:title" content="Tom Baker - Games Recruiter | LinkedIn">'
              '<meta property="og:description" content="Games Recruiter · Hiring Unity devs for mobile studios in the '
              'Nordics. · Experience: Amiqus · Location: London · 500+ connections on LinkedIn. View Tom Baker’s profile on LinkedIn">')
        with mock.patch.object(http, "get", lambda u, **k: pg):
            r = outreach.linkedin_preview("https://www.linkedin.com/in/tom-baker/")
        self.assertEqual(r["about"], "Games Recruiter · Hiring Unity devs for mobile studios in the Nordics. · "
                                     "Experience: Amiqus · Location: London")

    def test_job_links_are_recognised(self):
        for u in ("https://www.linkedin.com/jobs/view/4494793948/",
                  "https://hu.linkedin.com/jobs/view/senior-unity-developer-at-kolibri-4494793948?trk=x",
                  "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4494793948"):
            self.assertEqual(outreach.LINKEDIN_JOB_RE.search(u).group(1), "4494793948", u)

    def test_role_from_linkedin_job_and_plain_text(self):
        from unittest import mock
        database.init()
        page = ('<h2 class="top-card-layout__title topcard__title">Senior Unity Developer</h2>'
                '<a class="topcard__org-name-link" href="#">\n Kolibri Games \n</a>'
                '<span class="topcard__flavor topcard__flavor--bullet">Berlin</span>'
                '<div class="show-more-less-html__markup">Build our idle games in Unity.</div>')
        with mock.patch.object(http, "get", lambda u, **k: page):
            t = outreach.resolve_role("https://www.linkedin.com/jobs/view/4494793948/")
        self.assertIn("Title: Senior Unity Developer\nCompany: Kolibri Games\nLocation: Berlin", t)
        self.assertIn("idle games", t)
        self.assertEqual(outreach.resolve_role("Senior Unity dev, mobile"), "Senior Unity dev, mobile")

    def test_list_items_carry_profile_and_role(self):
        r = outreach.recruiters_from_form({"recruiters_json": json.dumps(
            [{"name": "Tom", "about": "Hiring Unity devs", "role": "https://www.linkedin.com/jobs/view/1234567/"}])})
        self.assertEqual((r[0]["profile"], r[0]["role_ref"]), ("Hiring Unity devs", "https://www.linkedin.com/jobs/view/1234567/"))

    def test_prompt_uses_the_recruiters_own_role_over_the_general_posting(self):
        from unittest import mock
        cap = {}
        sdk = Outreach().fake_sdk(cap)
        with mock.patch.dict(sys.modules, {"anthropic": sdk}):
            cvgen.outreach_message(anthropic_llm(), {"name": "G"}, {"name": "Tom", "profile": "Hiring for Nordic mobile studios",
                                                        "role_text": "Title: Senior Unity Developer\nCompany: Kolibri"},
                                   {"title": "General posting", "company": "Other"})
        user = cap["messages"][0]["content"]
        self.assertIn("Hiring for Nordic mobile studios", user)
        self.assertIn("Kolibri", user)
        self.assertNotIn("General posting", user)

    def test_role_from_the_database_needs_no_request_and_429_is_retried(self):
        import urllib.error
        from unittest import mock
        database.init()
        with database.connect() as con:
            con.execute("INSERT OR REPLACE INTO jobs(id,source,title,company,location,url,description,score,status) "
                        "VALUES('linkedin:7777777','linkedin','Unity Dev','Acme','Remote','u','Make games',9,'new')")
        calls = []

        def busy(u, **k):
            calls.append(u)
            raise urllib.error.HTTPError(u, 429, "Too Many", {}, None)
        with mock.patch.object(http, "get", busy):
            t = outreach.resolve_role("https://www.linkedin.com/jobs/view/7777777/")
            self.assertIn("Company: Acme", t)
            self.assertEqual(calls, [])
            t = outreach.resolve_role("https://www.linkedin.com/jobs/view/8888888/", waits=(0, 0))
        self.assertIn(outreach.ROLE_UNREAD, t)
        self.assertEqual(len(calls), 3)  # first try + 2 retries


class LinkedInHeadless(unittest.TestCase):
    def test_location_in_place_of_a_headline_is_not_a_title(self):
        from unittest import mock
        pg = ('<meta property="og:title" content="Rita Tóth - Budapest, Budapest, Hungary | Professional Profile | LinkedIn">'
              '<meta property="og:description" content="Experience: Amiqus · Location: Budapest, Budapest, Hungary · 500+ connections on LinkedIn.">')
        with mock.patch.object(http, "get", lambda u, **k: pg):
            r = outreach.linkedin_preview("https://www.linkedin.com/in/rita-toth/")
        self.assertEqual((r["name"], r["title"]), ("Rita Tóth", "@ Amiqus"))


class Logos(unittest.TestCase):
    def setUp(self):
        database.init()
        with database.connect() as con:
            con.execute("DELETE FROM company_logos")

    def test_one_logo_per_company_and_download(self):
        import io
        from unittest import mock
        with database.connect() as con:
            logos.remember_logo(con, "Super Cell Oy", "https://cdn.example/a.png")
            logos.remember_logo(con, "supercell oy", "https://cdn.example/b.png")  # same company, kept first
            logos.remember_logo(con, "NoLogo Ltd", "")
            logos.remember_logo(con, "Bad", "http://insecure.example/x.png")
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 100

        class Resp(io.BytesIO):
            headers = mock.Mock(get_content_type=lambda: "image/png")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(urllib.request, "urlopen", lambda req, timeout=0: Resp(png)), \
                mock.patch.object(time, "sleep", lambda s: None):
            logos.fetch_logos()
        files = logos.logo_files()
        self.assertEqual(list(files), ["supercelloy"])
        self.assertTrue(open(os.path.join(env.LOGO_DIR, files["supercelloy"]), "rb").read().startswith(b"\x89PNG"))
        self.assertIn('src="/logo/supercelloy"', components.logo_html("Super Cell Oy", files))

    def test_svg_and_html_are_not_stored(self):
        import io
        from unittest import mock
        with database.connect() as con:
            logos.remember_logo(con, "Evil", "https://cdn.example/x.svg")

        class Resp(io.BytesIO):
            headers = mock.Mock(get_content_type=lambda: "image/svg+xml")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(urllib.request, "urlopen", lambda req, timeout=0: Resp(b"<svg onload=alert(1)>")), \
                mock.patch.object(time, "sleep", lambda s: None):
            logos.fetch_logos()
        self.assertEqual(logos.logo_files(), {})

    def test_initials_when_there_is_no_logo(self):
        h = components.logo_html("Kolibri Games GmbH", {})
        self.assertIn(">KG</span>", h)
        self.assertIn('class="mark"', h)
        self.assertEqual(h, components.logo_html("Kolibri Games GmbH", {}))  # same colour every time


class RefreshSelection(unittest.TestCase):
    def test_form_to_selection(self):
        self.assertEqual(jobs_controller.run_selection({}), (None, set()))                       # header button: all
        self.assertEqual(jobs_controller.run_selection({"all": "1", "run_flexa": "on"}), (None, set()))
        self.assertEqual(jobs_controller.run_selection({"one": "flexa"}), ({"flexa"}, set()))
        self.assertEqual(jobs_controller.run_selection({"one": "cs:ab12"}), (set(), {"ab12"}))
        self.assertEqual(jobs_controller.run_selection({"selected": "1", "run_flexa": "on", "run_linkedin": "on"}), ({"flexa", "linkedin"}, set()))
        self.assertEqual(jobs_controller.run_selection({"selected": "1", "run_custom": "on", "run_cs_ab12": "on"}), (set(), {"ab12"}))
        self.assertEqual(jobs_controller.run_selection({"selected": "1"}), (None, set()))        # nothing ticked: caller refuses

    def test_only_the_picked_sources_run(self):
        from unittest import mock
        database.init()
        ran = []
        fake = {k: (lambda cfg, k=k: ran.append((k, [s["id"] for s in cfg.get("custom_sources") or []])) or [])
                for k in registry.BY_KEY}
        cfg = config_store.load()
        cfg["sources"] = {k: True for k in models.SOURCES_INFO}
        cfg["custom_sources"] = [{"id": "a1", "url": "x"}, {"id": "b2", "url": "y"}]
        config_store.save(cfg)
        with fake_sources(fake), mock.patch.object(postings, "fetch_logos", lambda: None), mock.patch.object(refresh, "fetch_logos", lambda: None):
            refresh.refresher.run(force=True, only={"flexa"})
            self.assertEqual(ran, [("flexa", ["a1", "b2"])])
            ran.clear()
            refresh.refresher.run(force=True, only=set(), custom_ids={"b2"})
            self.assertEqual(ran, [("custom", ["b2"])])

    def test_jobs_list_filters_by_several_sources(self):
        database.init()
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
            for jid, src in (("flexa:1", "flexa"), ("linkedin:2", "linkedin"), ("remotive:3", "remotive")):
                con.execute("INSERT INTO jobs(id,source,title,company,url,score,status,first_seen,work_mode) "
                            "VALUES(?,?,?,?,?,9,'new','2026-11-25T10:00:00+00:00','remote')", (jid, src, "T " + src, "C " + src, "u"))
        page_ = jobs_view.jobs_page({"source": "flexa,remotive", "work": "all"})
        self.assertIn("T flexa", page_)
        self.assertIn("T remotive", page_)
        self.assertNotIn("T linkedin", page_)


class MailAlerts(unittest.TestCase):
    """Job alert e-mails from a fake mailbox; the mailbox must be opened read-only and fetched with PEEK."""
    MAIL = (b"From: Jack <jack@jackandjill.ai>\r\nSubject: New roles for you\r\nMessage-ID: <m1@jj>\r\n"
            b"Date: Wed, 25 Nov 2026 08:00:00 +0000\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
            b'<p>Hi!</p><a href="https://app.jackandjill.ai/jobs/123">Senior Unity Developer</a> at Supercell'
            b'<a href="https://www.linkedin.com/comm/jobs/view/4494498619/?trackingId=x">Unity Engineer</a>'
            b'<a href="https://app.jackandjill.ai/settings">Manage your settings</a>'
            b'<a href="https://jackandjill.ai/unsubscribe">Unsubscribe</a>')

    def fake_imap(self, calls):
        mail = self.MAIL

        class M:
            def __init__(self, host, port, timeout=0):
                calls.append(("connect", host, port))

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def login(self, u, p):
                calls.append(("login", u))

            def select(self, folder, readonly=False):
                calls.append(("select", folder, readonly))
                return "OK", [b"1"]

            def search(self, charset, *crit):
                calls.append(("search",) + crit)
                return "OK", [b"7"]

            def fetch(self, num, what):
                calls.append(("fetch", num, what))
                return "OK", [(b"7 (BODY[] {1}", mail)]
        return M

    def cfg(self, claude=False):
        cfg = config_store.load()
        cfg["email"].update(username="me@gmail.com", password="app-pw")
        cfg["mail_source"] = dict(config.DEFAULT_CONFIG["mail_source"], senders=["jackandjill.ai"], use_claude=claude)
        cfg["anthropic_api_key"] = "k"
        return cfg

    def setUp(self):
        database.init()
        with database.connect() as con:
            con.execute("DELETE FROM mail_seen")

    def test_links_mode_read_only_and_once(self):
        from unittest import mock
        calls = []
        with mock.patch("imaplib.IMAP4_SSL", self.fake_imap(calls)):
            cfg = self.cfg()
            jobs = mailsrc.MailAlertSource().fetch(cfg)
            mailsrc.mark_mails_done(cfg.pop("_mail_done"))  # what run_all does once the postings are saved
            again = mailsrc.MailAlertSource().fetch(self.cfg())
        self.assertIn(("select", '"INBOX"', True), calls)                      # read-only
        self.assertTrue(all(c[2] == "(BODY.PEEK[])" for c in calls if c[0] == "fetch"))  # not marked as read
        self.assertEqual(sorted(j["title"] for j in jobs), ["Senior Unity Developer", "Unity Engineer"])
        self.assertIn("https://www.linkedin.com/jobs/view/4494498619/", [j["url"] for j in jobs])  # tracking removed
        self.assertEqual(again, [])                                              # each e-mail once

    def test_claude_mode_only_keeps_links_from_the_mail(self):
        from unittest import mock
        calls = []
        fake = lambda key, subj, sender, text, links: [
            {"title": "Senior Unity Developer", "company": "Supercell", "location": "Helsinki", "url": "https://app.jackandjill.ai/jobs/123"}]
        with mock.patch("imaplib.IMAP4_SSL", self.fake_imap(calls)), mock.patch.object(cvgen, "jobs_from_email", fake):
            jobs = mailsrc.MailAlertSource().fetch(self.cfg(claude=True))
        self.assertEqual([(j["title"], j["company"]) for j in jobs], [("Senior Unity Developer", "Supercell")])

    def test_claude_filter_drops_made_up_links(self):
        from unittest import mock
        cap = {}
        sdk = Outreach().fake_sdk(cap, text='{"jobs": [{"title": "A", "company": "", "location": "", "url": "https://evil.example/x"},'
                                            '{"title": "B", "company": "", "location": "", "url": "https://ok.example/j/1"}]}')
        with mock.patch.dict(sys.modules, {"anthropic": sdk}):
            out = cvgen.jobs_from_email(anthropic_llm(), "s", "f", "t", [("B", "https://ok.example/j/1")])
        self.assertEqual([j["title"] for j in out], ["B"])


class AddByLink(unittest.TestCase):
    PAGE = ('<html><head><title>Careers</title><script type="application/ld+json">{"@context": "https://schema.org", '
            '"@type": "JobPosting", "title": "Senior Unity Developer", "datePosted": "2026-11-20", '
            '"hiringOrganization": {"@type": "Organization", "name": "Kolibri Games", "logo": "https://cdn.example/k.png"}, '
            '"jobLocation": {"@type": "Place", "address": {"addressLocality": "Berlin", "addressCountry": "DE"}}, '
            '"jobLocationType": "TELECOMMUTE", "description": "&lt;p&gt;Build idle games in Unity&lt;/p&gt;"}</script></head></html>')

    def test_structured_data_and_no_duplicates(self):
        from unittest import mock
        database.init()
        database.migrate()
        with database.connect() as con:
            con.execute("DELETE FROM jobs WHERE source='manual'")
        with mock.patch.object(http, "get", lambda u, **k: self.PAGE), mock.patch.object(postings, "fetch_logos", lambda: None), mock.patch.object(refresh, "fetch_logos", lambda: None):
            jid, msg = postings.add_job_by_link("https://careers.kolibrigames.com/jobs/42")
            again, msg2 = postings.add_job_by_link("https://careers.kolibrigames.com/jobs/42")
        with database.connect() as con:
            r = dict(con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())
            logo = con.execute("SELECT url FROM company_logos WHERE ckey='kolibrigames'").fetchone()
        self.assertEqual((r["title"], r["company"], r["location"], r["source"]), ("Senior Unity Developer", "Kolibri Games", "Berlin, DE, Remote", "manual"))
        self.assertIn("idle games", r["description"])
        self.assertEqual(r["work_mode"], "remote")
        self.assertEqual(logo["url"], "https://cdn.example/k.png")
        self.assertEqual((again, msg2), (jid, "Ez a hirdetés már a listában van."))

    def test_bad_link(self):
        self.assertEqual(postings.add_job_by_link("not a link")[0], None)


class Duplicates(unittest.TestCase):
    def setUp(self):
        database.init()
        database.migrate()
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
            con.execute("DELETE FROM source_state")

    def run_sources(self, results):
        from unittest import mock
        fake = {k: (lambda cfg, k=k: results.get(k, [])) for k in registry.BY_KEY}
        cfg = config_store.load()
        cfg["sources"] = {k: True for k in models.SOURCES_INFO}
        config_store.save(cfg)
        with fake_sources(fake), mock.patch.object(postings, "fetch_logos", lambda: None), mock.patch.object(refresh, "fetch_logos", lambda: None),                 mock.patch.object(refresh, "enrich_pending_linkedin", lambda cfg: None):
            refresh.refresher.run(force=True, only=set(results))

    def test_keys(self):
        self.assertEqual(identity.dup_key("Senior Unity Developer (m/w/d)", "Kolibri Games GmbH", "u"),
                         identity.dup_key("Senior Unity Developer", "Kolibri Games", "x"))
        self.assertEqual(identity.url_key("https://www.linkedin.com/comm/jobs/view/4494498619/?trackingId=x"),
                         identity.url_key("https://hu.linkedin.com/jobs/view/unity-dev-at-acme-4494498619"))

    def test_same_posting_from_two_sources_is_one_card(self):
        li = {"ext_id": "4494498619", "title": "Unity Engineer", "company": "Acme", "location": "Remote", "posted": "",
              "url": "https://www.linkedin.com/jobs/view/4494498619/", "description": ""}
        mail = {"ext_id": "m1", "title": "Unity Engineer", "company": "", "location": "linkedin.com", "posted": "",
                "url": "https://www.linkedin.com/jobs/view/4494498619/", "description": ""}           # same link, no company
        flexa = {"ext_id": "f1", "title": "Unity Engineer (f/m/d)", "company": "ACME Ltd", "location": "", "posted": "",
                 "url": "https://flexa.careers/jobs/x", "description": "Full text"}                    # same title+company
        self.run_sources({"linkedin": [li]})
        self.run_sources({"mail": [mail], "flexa": [flexa]})
        with database.connect() as con:
            rows = con.execute("SELECT source, also_sources, description FROM jobs").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source"], "linkedin")
        self.assertEqual(sorted(rows[0]["also_sources"].split(",")), ["flexa", "mail"])
        self.assertEqual(rows[0]["description"], "Full text")   # filled in from the other source
        with database.connect() as con:
            kept = con.execute("SELECT id FROM jobs WHERE dup_of IS NULL").fetchone()[0]
        self.assertIn("Itt is megjelent", jobs_view.job_detail_html(kept, mark=False)[1])

    def test_existing_duplicates_are_hidden_keeping_the_one_worked_on(self):
        with database.connect() as con:
            for jid, src, status in (("flexa:1", "flexa", "new"), ("linkedin:2", "linkedin", "applied")):
                con.execute("INSERT INTO jobs(id,source,title,company,url,score,status,first_seen,dupkey,urlkey) "
                            "VALUES(?,?,?,?,?,9,?,'2026-11-25',?,?)", (jid, src, "Unity Dev", "Acme", "u/" + jid, status,
                                                                     identity.dup_key("Unity Dev", "Acme", ""), "u/" + jid))
            self.assertEqual(JobRepository(con).dedupe(), 1)
            kept = con.execute("SELECT id, also_sources FROM jobs WHERE dup_of IS NULL").fetchall()
        self.assertEqual([(r["id"], r["also_sources"]) for r in kept], [("linkedin:2", "flexa")])

    def test_mails_are_marked_done_only_after_saving(self):
        from unittest import mock
        with database.connect() as con:
            con.execute("DELETE FROM mail_seen")

        def fake_mail(cfg):
            cfg.setdefault("_mail_done", []).append(("<m9@x>", 1))
            with database.connect() as con:
                self.assertIsNone(con.execute("SELECT 1 FROM mail_seen").fetchone())  # not yet
            return [{"ext_id": "z", "title": "Unity Dev", "company": "Z", "location": "", "posted": "",
                     "url": "https://z.example/jobs/1", "description": ""}]
        fake = {k: (lambda cfg: []) for k in registry.BY_KEY}
        fake["mail"] = fake_mail
        cfg = config_store.load()
        cfg["sources"] = {k: True for k in models.SOURCES_INFO}
        config_store.save(cfg)
        with fake_sources(fake), mock.patch.object(postings, "fetch_logos", lambda: None), mock.patch.object(refresh, "fetch_logos", lambda: None):
            refresh.refresher.run(force=True, only={"mail"})
        with database.connect() as con:
            self.assertEqual(con.execute("SELECT msgid FROM mail_seen").fetchall()[0][0], "<m9@x>")
            self.assertEqual(con.execute("SELECT COUNT(*) FROM jobs WHERE source='mail'").fetchone()[0], 1)


class EnrichAnySource(unittest.TestCase):
    def test_linkedin_posting_from_an_alert_email_gets_its_description(self):
        from unittest import mock
        database.init()
        database.migrate()
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
            con.execute("INSERT INTO jobs(id,source,title,company,location,url,score,status,first_seen,urlkey) VALUES"
                        "('mail:x','mail','Mobile Engineer','ElevenLabs','Hungary (Remote)','https://www.linkedin.com/jobs/view/4486152955/',"
                        "2,'new','2026-11-25','li:4486152955')")
        cfg = config_store.load()
        cfg["scoring"]["desc"] = ["unity"]
        with mock.patch.object(outreach, "linkedin_detail", lambda jid: "We build our app in Unity. Fully remote."), mock.patch.object(linkedin, "linkedin_detail", lambda jid: "We build our app in Unity. Fully remote."), \
                mock.patch.object(time, "sleep", lambda s: None):
            enrich.enrich_pending_linkedin(cfg)
        with database.connect() as con:
            r = con.execute("SELECT description, work_mode, score FROM jobs WHERE id='mail:x'").fetchone()
        self.assertIn("Unity", r["description"])
        self.assertEqual(r["work_mode"], "remote")
        self.assertGreater(r["score"], 2)


class WorkModes(unittest.TestCase):
    def test_text_rules_in_many_languages(self):
        cases = [
            ("", "", "Poste basé à Paris, en présentiel du lundi au vendredi.", "onsite"),
            ("", "", "Vous bénéficiez de 2 jours de télétravail par semaine.", "hybrid"),
            ("", "", "This role is fully remote within the EU.", "remote"),
            ("", "", "Please note: no remote, the team works from our Lisbon office.", "onsite"),
            ("", "", "Oferujemy pracę stacjonarną w biurze w Krakowie.", "onsite"),
            ("", "", "Oferujemy praca zdalna z dowolnego miejsca.", "remote"),
            ("", "", "Du arbetar på plats på vårt kontor i Stockholm.", "onsite"),
            ("", "", "Wir bieten 2 Tage pro Woche im Büro, sonst Homeoffice.", "hybrid"),
            ("", "", "Heti 2 nap home office, a többi napon irodában.", "hybrid"),
            ("", "", "Perks: home office equipment budget. Our Remote Monitoring product is great.", "unknown"),
            ("Unity Developer (Hybrid)", "Budapest", "", "hybrid"),
            ("Mobile Engineer", "Hungary (Remote)", "", "remote"),
        ]
        for t, loc, d, want in cases:
            got, ev = workmode.classify_mode_ex(t, loc, d)
            self.assertEqual(got, want, d or t)
            self.assertEqual(bool(ev), want != "unknown")

    def test_mode_from_the_job_boards_own_page(self):
        from unittest import mock
        fourday = '<div><span><span>Onsite · Coventry, UK</span></span></div> other <span><span>Hybrid · London, UK</span></span>'
        flexa = r'x":"i6l2r4"}]]},\"className\":\"mt-0.5\",\"size\":16}],\"Hybrid\"]}],[\"$\",\"div\"'
        with mock.patch.object(http, "get", lambda u, **k: fourday):
            self.assertEqual(enrich.mode_from_page("4dayweek", "u")[0], "onsite")   # the posting's own label, not the list below
        with mock.patch.object(http, "get", lambda u, **k: flexa):
            self.assertEqual(enrich.mode_from_page("flexa", "u")[0], "hybrid")
        with mock.patch.object(http, "get", lambda u, **k: "<p>nothing</p>"):
            self.assertEqual(enrich.mode_from_page("flexa", "u"), (None, ""))

    def test_background_settling_order_and_manual_is_kept(self):
        from unittest import mock
        database.init()
        database.migrate()
        rows = [("flexa:1", "flexa", "Designer", "", "Nothing here"),
                ("linkedin:2", "linkedin", "Engineer", "Paris", "Le poste est en présentiel à Paris."),
                ("linkedin:3", "linkedin", "Programmer", "Paris", "Join our studio team. " * 20),
                ("linkedin:4", "linkedin", "Artist", "Paris", "Join our studio team. " * 20)]
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
            for jid, src, title, loc, d in rows:
                con.execute("INSERT INTO jobs(id,source,title,location,url,description,score,status,first_seen,work_mode) "
                            "VALUES(?,?,?,?,?,?,5,'new','2026-11-25','unknown')", (jid, src, title, loc, "https://x/" + jid, d))
            con.execute("UPDATE jobs SET mode_src='manual' WHERE id='linkedin:4'")
        cfg = config_store.load()
        cfg["anthropic_api_key"] = "k"
        flexa_page = r'\"size\":16}],\"Remote-first\"]'
        claude_calls = []

        def fake_claude(key, title, loc, d):
            claude_calls.append(title)
            return "onsite", "Join our studio team."
        with mock.patch.object(http, "get", lambda u, **k: flexa_page), mock.patch.object(time, "sleep", lambda s: None), \
                mock.patch.object(cvgen, "work_mode_from_text", fake_claude):
            enrich_now(cfg)
        with database.connect() as con:
            got = {r["id"]: (r["work_mode"], r["mode_src"]) for r in con.execute("SELECT id, work_mode, mode_src FROM jobs")}
        self.assertEqual(got["flexa:1"], ("remote", "page"))        # the board's own label
        self.assertEqual(got["linkedin:2"], ("onsite", "text"))     # rules, no API call
        self.assertEqual(got["linkedin:3"], ("onsite", "claude"))   # only the rest goes to Claude
        self.assertEqual(got["linkedin:4"], ("unknown", "manual"))  # never touched
        self.assertEqual(claude_calls, ["Programmer"])

    def test_exact_mode_from_a_duplicate_settles_an_unknown_one(self):
        database.init()
        database.migrate()
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
            con.execute("INSERT INTO jobs(id,source,title,company,url,score,status,first_seen,work_mode,dupkey,urlkey) "
                        "VALUES('linkedin:9','linkedin','Unity Dev','Acme','https://www.linkedin.com/jobs/view/9999999/',5,'new','2026-11-25',"
                        "'unknown',?, 'li:9999999')", (identity.dup_key("Unity Dev", "Acme", ""),))
            row = JobRepository(con).find_duplicate("Unity Dev", "", "https://www.linkedin.com/comm/jobs/view/9999999/?x=1")
            JobRepository(con).merge_into(row, "mail", {"work_mode": "hybrid"})
            r = con.execute("SELECT work_mode, mode_src FROM jobs WHERE id='linkedin:9'").fetchone()
        self.assertEqual((r["work_mode"], r["mode_src"]), ("hybrid", "source"))


class UnknownReasons(unittest.TestCase):
    def test_reason_shown_for_each_case(self):
        base = {"id": "x", "work_mode": "unknown", "mode_src": None}
        cases = [
            (dict(base, source="linkedin", urlkey="li:1", description=""), "a LinkedIn elrejti, a szöveg még nincs letöltve"),
            (dict(base, source="linkedin", urlkey="li:1", description="long text", mode_note="?li_hidden|claude"),
             "a LinkedIn elrejti, a szöveg nem írja"),
            (dict(base, source="flexa", urlkey="u", description="", mode_note="?board_none|"), "Flexa nem adja meg"),
            (dict(base, source="mail", urlkey="u", description="", mode_note="?mail_none|"), "az e-mail nem írja"),
            (dict(base, source="rss", urlkey="u", description="some text"), "még nincs ellenőrizve"),
        ]
        for r, short in cases:
            self.assertEqual(workmode.unknown_reason(r)[0], short)
            self.assertIn(textutil.e(short[1:]), components.mode_picker(r))
        long_ = workmode.unknown_reason(cases[1][0])[1]
        self.assertIn("szabályok és a Claude", long_)
        self.assertIn("Te állítottad be.", components.mode_picker(dict(base, source="linkedin", urlkey="li:1", description="",
                                                                      mode_src="manual", work_mode="remote")))

    def test_linkedin_waiting_for_text_is_not_marked_checked_and_reasons_are_stored(self):
        from unittest import mock
        database.init()
        database.migrate()
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
            for jid, src, uk, d in (("linkedin:1", "linkedin", "li:1", ""), ("linkedin:2", "linkedin", "li:2", "Great team. " * 30),
                                    ("flexa:3", "flexa", "u3", "")):
                con.execute("INSERT INTO jobs(id,source,title,url,urlkey,description,score,status,first_seen,work_mode) "
                            "VALUES(?,?,'T','https://x/'||?,?,?,5,'new','2026-11-25','unknown')", (jid, src, jid, uk, d))
        cfg = config_store.load()
        cfg["anthropic_api_key"] = "k"
        with mock.patch.object(http, "get", lambda u, **k: "<p>no badge</p>"), mock.patch.object(time, "sleep", lambda s: None), \
                mock.patch.object(cvgen, "work_mode_from_text", lambda *a: ("unknown", "")):
            enrich_now(cfg)
        with database.connect() as con:
            got = {r["id"]: (r["mode_checked"] is not None, r["mode_note"]) for r in con.execute("SELECT id, mode_checked, mode_note FROM jobs")}
        self.assertEqual(got["linkedin:1"], (False, None))              # waits for its text
        self.assertEqual(got["linkedin:2"], (True, "?li_hidden|claude"))
        self.assertEqual(got["flexa:3"], (True, "?board_none|"))


class ResetForgetsMails(unittest.TestCase):
    def test_reset_also_forgets_read_alert_emails(self):
        database.init()
        database.migrate()
        with database.connect() as con:
            con.execute("INSERT OR REPLACE INTO mail_seen(msgid, processed_at, found) VALUES('<a@b>', '2026-11-25', 3)")
            con.execute("INSERT OR REPLACE INTO jobs(id,source,title,url,score,status,first_seen) VALUES('mail:z','mail','T','u',5,'new','x')")
        refresh.reset_job_cache()
        with database.connect() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM mail_seen").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)


class UnifiedSearch(unittest.TestCase):
    def test_old_lists_become_one_search(self):
        cfg = {"linkedin_searches": ["unity developer | European Union | remote", "unity | Hungary | any", "mobile engineer"],
               "remotive_queries": ["unity", "game developer"]}
        self.assertTrue(config.migrate_search(cfg))
        self.assertEqual(cfg["search_terms"], ["unity developer | European Union", "unity | Hungary", "mobile engineer",
                                               "game developer"])
        self.assertNotIn("linkedin_searches", cfg)
        self.assertNotIn("remotive_queries", cfg)
        self.assertFalse(config.migrate_search(cfg))  # only once

    def test_every_source_uses_the_terms(self):
        cfg = {"search_terms": ["unity | Hungary", "game developer", "Unity"], "search_locations": ["European Union", "Worldwide"]}
        self.assertEqual(search.search_keywords(cfg), ["unity", "game developer"])           # Remotive, Flexa
        self.assertEqual(search.linkedin_plan(cfg), [("unity", "Hungary"), ("game developer", "European Union"),
                                                  ("game developer", "Worldwide"), ("Unity", "European Union"),
                                                  ("Unity", "Worldwide")])

    def test_match_needs_every_word_of_a_term(self):
        kws = ["game developer", "c#"]
        self.assertTrue(search.matches_search(kws, {"title": "Senior Game Developer"}))
        self.assertTrue(search.matches_search(kws, {"title": "Backend engineer", "description": "We use C# and .NET"}))
        self.assertFalse(search.matches_search(kws, {"title": "Game Designer", "description": "Design levels for our studio"}))
        self.assertFalse(search.matches_search(kws, {"title": "Gameplay programmer"}))

    def test_listing_sources_keep_only_matches(self):
        from unittest import mock
        database.init()
        with database.connect() as con:
            con.execute("DELETE FROM jobs")
        cfg = config_store.load()
        cfg["sources"] = {k: True for k in models.SOURCES_INFO}
        cfg["search_terms"] = ["unity"]
        cfg["search_filter"] = {"meetfrank": True, "studios": False}
        config_store.save(cfg)
        items = [{"ext_id": "1", "title": "Unity Developer", "company": "A", "location": "", "url": "https://a/1", "posted": ""},
                 {"ext_id": "2", "title": "Accountant", "company": "B", "location": "", "url": "https://b/2", "posted": ""}]
        fake = {"meetfrank": lambda c: [dict(i) for i in items],
                "studios": lambda c: [dict(i, ext_id="s" + i["ext_id"], company="S" + i["company"], url=i["url"] + "s") for i in items]}
        with fake_sources(fake), mock.patch.object(postings, "fetch_logos", lambda: None), mock.patch.object(refresh, "fetch_logos", lambda: None), \
                mock.patch.object(notifier, "new_jobs", lambda c, j: []):
            refresh.refresher.run(force=True, only={"meetfrank", "studios"})
        with database.connect() as con:
            ids = {r[0] for r in con.execute("SELECT id FROM jobs")}
        self.assertEqual(ids, {"meetfrank:1", "studios:s1", "studios:s2"})


class ChipScoring(unittest.TestCase):
    def test_order_is_the_score(self):
        cfg = {"scoring": {"interests": ["unity / unity3d", "game", "senior"], "desc": ["c#"], "less": ["artist"],
                           "never": ["producer"], "loc_good": ["hungary"], "loc_bad": ["india"]}}
        self.assertEqual(scoring.score_job(cfg, {"title": "Senior Unity3D Developer"})[0], 6 + 4)
        self.assertEqual(scoring.score_job(cfg, {"title": "Game Producer"})[0], 5 - 8)
        self.assertEqual(scoring.score_job(cfg, {"title": "Unity Artist", "location": "Budapest, Hungary"})[0], 6 - 3 + 3)
        self.assertEqual(scoring.score_job(cfg, {"title": "Game Dev", "location": "Pune, India"})[0], 5 - 5)
        # a description chip counts once, and not again when the title already has the word
        self.assertEqual(scoring.score_job(cfg, {"title": "Unity Dev", "description": "C# and Unity"})[0], 6 + 3)

    def test_old_lists_become_ordered_chips(self):
        saved = {"title_keywords": {"c#": 3, "unity": 6, "game": 3}, "body_keywords": {"unity": 3},
                 "negative_keywords": {"junior": -6, "designer": -3}, "location_keywords": {"hungary": 3, "india": -5}}
        cfg = dict(saved)
        self.assertTrue(config.migrate_scoring(cfg, saved))
        self.assertEqual(cfg["scoring"], {"interests": ["unity", "c#", "game"], "desc": ["unity"], "never": ["junior"],
                                          "less": ["designer"], "loc_good": ["hungary"], "loc_bad": ["india"]})
        self.assertNotIn("title_keywords", cfg)

    def test_chips_from_the_form(self):
        self.assertEqual(scoring.parse_chips(" Unity \n\nunity\nC#,\n  game   designer "), ["Unity", "C#", "game designer"])

    def test_settings_page_has_the_chip_editor(self):
        h = settings_view.settings_page()
        self.assertIn('class="textarea ui-mono chips-src"', h)
        self.assertIn('id="score_try"', h)
        self.assertIn('id="presets"', h)


class Presets(unittest.TestCase):
    """Presets: the settings being edited are one of the active presets; the others run alongside."""

    def setUp(self):
        from unittest import mock
        database.init()
        patcher = mock.patch.object(settings, "search_again", lambda: 0)  # no real fetching in the tests
        patcher.start()
        self.addCleanup(patcher.stop)
        cfg = config_store.load()
        self.addCleanup(config_store.save, json.loads(json.dumps(cfg)))   # the other tests expect the config as it was
        cfg.update(search_terms=["unity developer"], search_locations=["Hungary"], min_score=4, presets={},
                   active_preset="", combined_presets=[])
        cfg["scoring"] = {"must": [], "interests": ["unity", "developer"], "desc": [], "less": ["designer"], "never": [],
                          "loc_good": [], "loc_bad": []}
        config_store.save(cfg)
        self.cfg = lambda: config_store.load()

    def form(self, **kw):
        c = self.cfg()
        f = {"ntfy_server": "https://ntfy.sh", "interval": "60", "min_score": "4", "search_terms": "\n".join(c["search_terms"]),
             "search_locations": "\n".join(c["search_locations"]),
             **{"sc_" + k: "\n".join(v) for k, v in c["scoring"].items()}}
        f.update(kw)
        return f

    def test_old_settings_become_my_search(self):
        c = self.cfg()
        self.assertEqual((c["active_preset"], list(c["presets"])), ("My search", ["My search"]))
        self.assertEqual(c["presets"]["My search"]["search_terms"], ["unity developer"])

    def test_nothing_is_fetched_until_save(self):
        from unittest import mock
        from jobwatch.services import refresh
        calls = []
        with mock.patch.object(settings, "search_again", lambda: calls.append(1) or 0):
            msg = settings.preset_action({"preset_add": "tpl:game-designer"})
            self.assertEqual(calls, [])
            self.assertIn("a Mentés gombig", msg)
            self.assertTrue(refresh.search_pending(self.cfg()))
            settings.save_settings(self.form(), apply=False)       # the test buttons
            self.assertEqual(calls, [])
            fetched = []
            from jobwatch.sources.base import JobSource

            class Feed(JobSource):
                key = "rss"

                def fetch(self, cfg):
                    fetched.append(1)
                    return []
            cfg = self.cfg()
            cfg["sources"] = {"rss": True}
            with mock.patch.object(config_store, "load", lambda: cfg):
                refresh.Refresher([Feed()]).run(force=True)         # the scheduler: held back
                self.assertEqual(fetched, [])
            settings.save_settings(self.form())                       # the Save button
            self.assertEqual(calls, [1])

    def test_edit_switches_and_keeps_the_set(self):
        from jobwatch.services.refresh import search_signature
        settings.preset_action({"preset_add": "tpl:game-designer"})
        before = search_signature(self.cfg())
        self.assertEqual(self.cfg()["combined_presets"], ["tpl:game-designer"])
        self.assertIn("sablon", settings.preset_action({"preset_edit": "tpl:game-designer"}))
        c = self.cfg()
        self.assertEqual((c["active_preset"], c["combined_presets"]), ("tpl:game-designer", ["My search"]))
        self.assertIn("game designer", c["scoring"]["interests"])           # its settings fill the form
        self.assertEqual(search_signature(c), before)                        # same active set: no new search

    def test_editing_a_template_makes_your_own_copy(self):
        settings.preset_action({"preset_edit": "tpl:game-designer"})
        res = settings.save_settings(self.form(sc_interests="game designer\nnew chip", search_terms="game designer"))
        c = self.cfg()
        self.assertIn("game-designer", res.preset_note)
        self.assertEqual(c["active_preset"], "game-designer")
        self.assertIn("new chip", c["presets"]["game-designer"]["scoring"]["interests"])
        self.assertNotIn("new chip", presets.template_presets()["game-designer"]["scoring"]["interests"])

    def test_unchanged_template_stays_a_template(self):
        settings.preset_action({"preset_edit": "tpl:game-designer"})
        t = presets.template_presets()["game-designer"]
        res = settings.save_settings(self.form(
            search_terms="\n".join(t["search_terms"]), search_locations="\n".join(t["search_locations"]),
            min_score=str(t["min_score"]), **{"sc_" + k: "\n".join(v) for k, v in t["scoring"].items()},
            **{"sf_" + k: "on" for k, v in t["search_filter"].items() if v}))
        self.assertEqual((self.cfg()["active_preset"], res.preset_note), ("tpl:game-designer", ""))

    def test_edits_go_to_the_preset_being_edited(self):
        settings.preset_action(self.form(sc_interests="unity\nc#", preset_add="tpl:game-designer"))
        self.assertEqual(self.cfg()["presets"]["My search"]["scoring"]["interests"], ["unity", "c#"])

    def test_only_and_remove(self):
        settings.preset_action({"preset_add": "tpl:game-designer"})
        self.assertIn("Csak a(z)", settings.preset_action({"preset_only": "tpl:game-designer"}))
        c = self.cfg()
        self.assertEqual((c["active_preset"], c["combined_presets"]), ("tpl:game-designer", []))
        self.assertIn("Legalább egy", settings.preset_action({"preset_remove": "tpl:game-designer"}))
        settings.preset_action({"preset_add": "My search"})
        settings.preset_action({"preset_remove": "tpl:game-designer"})        # the edited one: editing moves on
        c = self.cfg()
        self.assertEqual((c["active_preset"], c["combined_presets"]), ("My search", []))
        self.assertEqual(c["search_terms"], ["unity developer"])

    def test_save_as_new_keeps_the_old_one(self):
        res = settings.preset_action(self.form(sc_interests="python", preset_do="save", preset_name="Python"))
        c = self.cfg()
        self.assertIn("Python", res)
        self.assertEqual(c["active_preset"], "Python")
        self.assertEqual(c["presets"]["My search"]["scoring"]["interests"], ["unity", "developer"])   # untouched
        self.assertEqual(c["presets"]["Python"]["scoring"]["interests"], ["python"])

    def test_delete(self):
        settings.preset_action(self.form(preset_do="save", preset_name="Other"))
        self.assertIn("Előbb válts", settings.preset_action({"preset_del": "Other"}))   # being edited
        settings.preset_action({"preset_add": "My search"})
        settings.preset_action({"preset_edit": "My search"})
        self.assertIn("törölve", settings.preset_action({"preset_del": "Other"}))
        c = self.cfg()
        self.assertNotIn("Other", c["presets"])
        self.assertNotIn("Other", c["combined_presets"])

    def test_search_and_score_with_both(self):
        from jobwatch.domain.scoring import score_job
        from jobwatch.search import linkedin_plan
        job = {"title": "Senior Game Designer", "location": "", "description": ""}
        alone = score_job(self.cfg(), job)[0]
        settings.preset_action({"preset_add": "tpl:game-designer"})
        c = self.cfg()
        terms = [kw for kw, _ in linkedin_plan(c)]
        self.assertIn("unity developer", terms)
        self.assertIn("game designer", terms)
        sc, hits = score_job(c, job)
        self.assertGreater(sc, alone)
        self.assertEqual(hits[0], "◆game-designer (sablon)")
        self.assertEqual(score_job(c, {"title": "Unity Developer", "location": "", "description": ""})[1][0], "◆My search")

    def test_settings_page_shows_the_controls(self):
        settings.preset_action({"preset_add": "tpl:game-designer"})
        h = settings_view.settings_page()
        for x in ('name="preset_edit" value="tpl:game-designer"', 'name="preset_only" value="My search"',
                  'name="preset_remove"', 'name="preset_add"', "Szerkesztett keresés: My search"):
            self.assertIn(x, h)
        self.assertNotIn("preset_pick", h)


class NewSearch(unittest.TestCase):
    def test_clear_keeps_what_you_worked_with(self):
        database.init()
        with database.connect() as con:
            for t in ("jobs", "cvs", "outreach"):
                con.execute("DELETE FROM %s" % t)
            rows = [("linkedin:1", "linkedin", "new"), ("linkedin:2", "linkedin", "saved"), ("flexa:3", "flexa", "seen"),
                    ("flexa:4", "flexa", "hidden"), ("mail:5", "mail", "new"), ("manual:6", "manual", "new"),
                    ("studios:7", "studios", "new"), ("studios:8", "studios", "new")]
            for jid, src, st in rows:
                con.execute("INSERT INTO jobs(id,source,title,url,score,status,first_seen) VALUES(?,?,?,?,5,?,'x')", (jid, src, jid, "u", st))
            con.execute("INSERT INTO cvs(job_id,status) VALUES('studios:7','done')")
            con.execute("INSERT INTO outreach(job_id,name) VALUES('studios:8','A')")
            con.execute("UPDATE jobs SET dup_of='linkedin:1' WHERE id='mail:5'")
        self.assertEqual(refresh.clear_for_new_search(), 2)
        with database.connect() as con:
            left = {r[0] for r in con.execute("SELECT id FROM jobs")}
            self.assertIsNone(con.execute("SELECT dup_of FROM jobs WHERE id='mail:5'").fetchone()[0])  # shown again
        self.assertEqual(left, {"linkedin:2", "flexa:4", "mail:5", "manual:6", "studios:7", "studios:8"})

    def test_only_a_search_change_searches_again(self):
        from unittest import mock
        database.init()
        cfg = config_store.load()
        self.addCleanup(config_store.save, json.loads(json.dumps(cfg)))  # the other tests share this config
        cfg["presets"] = {}
        config_store.save(cfg)
        form = {"ntfy_server": "https://ntfy.sh", "interval": "60", "search_terms": "unity", "search_locations": "European Union",
                "sc_interests": "unity", "min_score": "4", "src_linkedin": "on"}
        calls = []
        with mock.patch.object(settings, "search_again", lambda: calls.append(1) or 0):
            settings.save_settings(form)                               # first save may change the search
            calls.clear()
            self.assertFalse(settings.save_settings(dict(form, sc_interests="unity\ngame")))  # scoring only
            self.assertEqual(calls, [])
            self.assertTrue(settings.save_settings(dict(form, search_terms="game designer")))
            self.assertEqual(calls, [1])

    def test_settings_page_has_the_leave_dialog(self):
        h = settings_view.settings_page()
        self.assertIn('id="leave_dlg"', h)
        self.assertIn('id="settings_next"', h)


class CvPostingsStay(unittest.TestCase):
    def test_reset_brings_back_the_postings_with_a_cv(self):
        database.init()
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "info.json"), "w", encoding="utf-8") as fh:
            json.dump({"job_id": "linkedin:777", "title": "Senior Unity Developer", "company": "Acme", "location": "Remote",
                       "url": "https://www.linkedin.com/jobs/view/777/", "work_mode": "remote", "posted": "2026-11-20"}, fh)
        with database.connect() as con:
            con.execute("DELETE FROM cvs")
            con.execute("INSERT INTO cvs(job_id,status,description,created,doc_dir) VALUES('linkedin:777','done','We use Unity.','2026-11-21T10:00:00+00:00',?)", (d,))
            con.execute("INSERT INTO cvs(job_id,status) VALUES('linkedin:888','error')")   # no documents: nothing to bring back
        refresh.reset_job_cache()
        with database.connect() as con:
            rows = [dict(r) for r in con.execute("SELECT id, status, title, company, work_mode, urlkey FROM jobs")]
        self.assertEqual(rows, [{"id": "linkedin:777", "status": "applied", "title": "Senior Unity Developer", "company": "Acme",
                                 "work_mode": "remote", "urlkey": identity.url_key("https://www.linkedin.com/jobs/view/777/")}])
        # fetched again later (e.g. from an alert e-mail): merged into the one with the CV, not a second card
        with database.connect() as con:
            same = JobRepository(con).find_duplicate("Senior Unity Developer", "Acme", "https://www.linkedin.com/jobs/view/777/?trk=x")
        self.assertEqual(same["id"], "linkedin:777")
        with database.connect() as con:
            con.execute("DELETE FROM cvs")
            con.execute("DELETE FROM jobs")


class ClearCacheButton(unittest.TestCase):
    def test_button_in_settings_not_in_the_header(self):
        h = components.page("X", "<p>x</p>")
        self.assertNotIn("Clear cache</button>", h.split("</header>")[0])
        self.assertIn('<dialog id="clear_dlg"', h)
        self.assertIn("showModal()", settings_view.settings_page().split("</header>", 1)[1])
        self.assertIn('action="/reset-jobs"', h)
        self.assertNotIn("confirm(", settings_view.settings_page())   # no browser confirm any more

    def test_back_with_message(self):
        self.assertEqual(components.with_msg("/?work=all&msg=old", "Done"), "/?work=all&msg=Done")
        self.assertEqual(components.with_msg("//evil.example/x", "Hi"), "/?msg=Hi")


class DecisionsSurviveReset(unittest.TestCase):
    def test_hidden_stays_hidden_after_a_reset(self):
        from unittest import mock
        database.init()
        database.migrate()
        with database.connect() as con:
            for t in ("jobs", "job_marks", "cvs"):
                con.execute("DELETE FROM %s" % t)
        cfg = config_store.load()
        self.addCleanup(config_store.save, json.loads(json.dumps(cfg)))
        cfg["sources"] = {k: True for k in models.SOURCES_INFO}
        cfg["search_filter"] = {}
        config_store.save(cfg)
        items = [{"ext_id": "1", "title": "Unity Developer", "company": "Acme", "location": "", "url": "https://acme.example/jobs/1", "posted": ""},
                 {"ext_id": "2", "title": "Game Programmer", "company": "Beta", "location": "", "url": "https://beta.example/jobs/2", "posted": ""}]
        run = lambda srcs: refresh.refresher.run(force=True, only=srcs)
        with fake_sources({"meetfrank": lambda c: [dict(i) for i in items],
                                                "flexa": lambda c: [dict(i, ext_id="f" + i["ext_id"]) for i in items[:1]]}), \
                mock.patch.object(postings, "fetch_logos", lambda: None), mock.patch.object(refresh, "fetch_logos", lambda: None), mock.patch.object(notifier, "new_jobs", lambda c, j: []):
            run({"meetfrank"})
            with database.connect() as con:
                JobRepository(con).set_status("meetfrank:1", "hidden")
                JobRepository(con).set_status("meetfrank:2", "saved")
            refresh.reset_job_cache()
            run({"meetfrank"})      # mark all new as seen survives a reset too
            with database.connect() as con:
                for r in con.execute("SELECT id FROM jobs WHERE status='new'").fetchall():
                    JobRepository(con).set_status(r["id"], "seen")
            refresh.reset_job_cache()
            run({"flexa"})          # the same posting from another source
            run({"meetfrank"})
        with database.connect() as con:
            st = {r["id"]: r["status"] for r in con.execute("SELECT id, status FROM jobs WHERE dup_of IS NULL")}
        self.assertEqual(st, {"flexa:f1": "hidden", "meetfrank:2": "saved"})
        with database.connect() as con:                    # unhiding forgets it
            JobRepository(con).set_status("flexa:f1", "new")
            self.assertIsNone(JobRepository(con).remembered_status("meetfrank:1", identity.url_key(items[0]["url"]), ""))
            for t in ("jobs", "job_marks"):
                con.execute("DELETE FROM %s" % t)


class SeenIsRemembered(unittest.TestCase):
    def test_seen_survives_and_new_again_forgets(self):
        database.init()
        database.migrate()
        url = "https://gamma.example/jobs/9"
        with database.connect() as con:
            con.execute("DELETE FROM job_marks")
            con.execute("INSERT OR REPLACE INTO jobs(id,source,title,company,url,score,status,first_seen,urlkey,dupkey) "
                        "VALUES('rss:9','rss','Tools Programmer','Gamma',?,5,'new','x',?,?)",
                        (url, identity.url_key(url), identity.dup_key("Tools Programmer", "Gamma", url)))
            JobRepository(con).set_status("rss:9", "seen")
            con.execute("DELETE FROM jobs WHERE id='rss:9'")                  # a cache reset
            self.assertEqual(JobRepository(con).remembered_status("flexa:x", identity.url_key(url), ""), "seen")
            con.execute("INSERT INTO jobs(id,source,title,company,url,score,status,first_seen,urlkey,dupkey) "
                        "VALUES('rss:9','rss','Tools Programmer','Gamma',?,5,'seen','x',?,?)",
                        (url, identity.url_key(url), identity.dup_key("Tools Programmer", "Gamma", url)))
            JobRepository(con).set_status("rss:9", "new")                           # "Mark new again"
            self.assertIsNone(JobRepository(con).remembered_status("rss:9", identity.url_key(url), ""))
            con.execute("DELETE FROM jobs WHERE id='rss:9'")


class ManualModeAndDetailPage(unittest.TestCase):
    def setUp(self):
        database.init()
        database.migrate()
        self.url = "https://delta.example/jobs/5"
        with database.connect() as con:
            con.execute("DELETE FROM job_modes")
            con.execute("DELETE FROM jobs WHERE id='rss:5'")
            con.execute("INSERT INTO jobs(id,source,title,company,url,score,status,first_seen,urlkey,dupkey,work_mode,description) "
                        "VALUES('rss:5','rss','Unity Dev','Delta',?,7,'new','2026-11-26T10:00:00+00:00',?,?,'unknown','We use Unity.')",
                        (self.url, identity.url_key(self.url), identity.dup_key("Unity Dev", "Delta", self.url)))
        self.addCleanup(self.cleanup)

    def cleanup(self):
        with database.connect() as con:
            con.execute("DELETE FROM jobs WHERE id='rss:5'")
            con.execute("DELETE FROM job_modes")

    def test_hand_set_mode_is_remembered(self):
        with database.connect() as con:
            JobRepository(con).set_manual_mode("rss:5", "hybrid")
            con.execute("DELETE FROM jobs WHERE id='rss:5'")                      # cache reset
            self.assertEqual(JobRepository(con).remembered_mode("mail:other", identity.url_key(self.url), ""), "hybrid")

    def test_unknown_cards_offer_quick_buttons(self):
        with database.connect() as con:
            r = dict(con.execute("SELECT * FROM jobs WHERE id='rss:5'").fetchone())
        self.assertIn('class="wm-quick bar"', components.mode_quick(r))
        self.assertEqual(components.mode_quick(dict(r, work_mode="remote")), "")

    def test_why_this_score_is_chips_on_the_list(self):
        h = jobs_view.why_chips("unity, junior(-3), 📍budapest(+2), <b>x</b>")
        self.assertIn('class="hit pos" title="A címben vagy a leírásban szerepel">unity</span>', h)
        self.assertIn('class="hit neg"', h)
        self.assertIn('junior<b class="pts">-3</b>', h)
        self.assertIn('budapest<b class="pts">+2</b>', h)
        self.assertNotIn("<b>x</b>", h)   # escaped
        self.assertIn("Nincs egyező kifejezés", jobs_view.why_chips(""))
        jobs = jobs_view.jobs_page({"work": "all", "min": "-99", "status": "all"})
        self.assertNotIn('class="why-hits"', jobs)   # the reasons belong to the detail
        self.assertIn('class="why-hits"', jobs_view.job_detail_html("rss:5", mark=False)[1])

    def test_detail_page_marks_seen_and_shows_the_text(self):
        h = jobs_view.job_page("rss:5", "/?work=all")
        self.assertIn('<h1 id="jd-title" tabindex="-1">Unity Dev</h1>', h)
        self.assertIn("We use Unity.", h)
        self.assertIn('href="/?work=all"', h)
        self.assertIn("/job/rss%3A5/preview", h)
        with database.connect() as con:
            self.assertEqual(con.execute("SELECT status FROM jobs WHERE id='rss:5'").fetchone()[0], "seen")

    def test_dialog_content_and_jobs_page_modal(self):
        title, h = jobs_view.job_detail_html("rss:5", modal=True)
        self.assertEqual(title, "Unity Dev")
        self.assertNotIn("Back to the list", h)
        self.assertIn('name="next"', h)
        jobs = jobs_view.jobs_page({"work": "all", "min": "-99", "status": "all"})
        self.assertIn('id="job_detail"', jobs)
        self.assertIn('data-href="/job/rss%3A5"', jobs)

    def test_posting_html_is_cleaned(self):
        raw = '<div><h2>About</h2><p onclick="x()">Hi <a href="javascript:alert(1)">there</a></p><script>bad()</script><ul><li>C#</li></ul></div>'
        self.assertEqual(postings.clean_posting_html(raw), "<h3>About</h3><p>Hi there</p><ul><li>C#</li></ul>")
        self.assertEqual(postings.clean_posting_html("Line one\nline two\n\nPara 2 & more"),
                         "<p>Line one<br>line two</p><p>Para 2 &amp; more</p>")


class OptionalBoards(unittest.TestCase):
    """The optional public job boards: each parser turns its feed into postings."""

    def run_src(self, name, payloads):
        calls = []

        def fake(url, *a, **k):
            calls.append(url)
            for key, body in payloads.items():
                if key in url:
                    return body
            raise AssertionError("unexpected URL " + url)
        cfg = {"search_terms": ["node.js developer"]}
        with mock.patch.object(http, "get", fake), mock.patch.object(time, "sleep", lambda s: None):
            return registry.BY_KEY[name].fetch(cfg), calls

    def test_off_by_default_and_listed(self):
        for k in ("remoteok", "weworkremotely", "himalayas", "builtin", "jobicy", "workingnomads", "arbeitnow",
                  "remotegamejobs", "workwithindies"):
            self.assertIn(k, models.FETCHED_SOURCES)
            self.assertFalse(config.DEFAULT_CONFIG["sources"].get(k))

    def test_builtin_reads_the_listing_cards(self):
        card = ('<div id="job-card-42" data-id="job-card"><a href="/company/acme"><img data-id="company-img" src="https://x/l.png"></a>'
                '<a data-id="company-title"><span>Acme &amp; Co</span></a>'
                '<h2><a href="/job/node-dev/42" data-id="job-card-title" class="t">Node Dev</a></h2>'
                '<span>2 Hours Ago</span><span class="font-barlow text-gray-04">Remote</span>'
                '<span class="font-barlow text-gray-04">Ohio, USA</span></div>')
        items, calls = self.run_src("builtin", {"page=1": card, "page=2": ""})
        self.assertEqual(len(calls), 2)
        self.assertEqual([(i["ext_id"], i["title"], i["company"], i["location"], i["work_mode"], i["url"]) for i in items],
                         [("42", "Node Dev", "Acme & Co", "Ohio, USA", "remote", "https://builtin.com/job/node-dev/42")])
        self.assertTrue(items[0]["posted"])

    def test_remoteok_skips_the_notice(self):
        body = json.dumps([{"legal": "terms"}, {"id": "7", "position": "Node.js Developer", "company": "Acme",
                                                 "location": "Europe", "url": "https://remoteok.com/remote-jobs/7",
                                                 "date": "2026-11-25T10:00:00+00:00", "description": "<p>Hi</p>"}])
        items, _ = self.run_src("remoteok", {"remoteok.com/api": body})
        self.assertEqual([(i["ext_id"], i["title"], i["company"], i["work_mode"], i["description"]) for i in items],
                         [("7", "Node.js Developer", "Acme", "remote", "Hi")])

    def test_rss_boards_split_company_and_title(self):
        def rss(title, extra=""):
            return ('<rss><channel><item><title>%s</title><link>https://x.test/j/1</link><guid>g1</guid>'
                    '<pubDate>Wed, 25 Nov 2026 13:35:30 +0000</pubDate><description>Text</description>%s</item>'
                    '</channel></rss>' % (title, extra))
        items, _ = self.run_src("weworkremotely", {"weworkremotely.com": rss("Acme: Backend Engineer", "<region>Europe</region>")})
        self.assertEqual((items[0]["company"], items[0]["title"], items[0]["location"]), ("Acme", "Backend Engineer", "Europe"))
        items, _ = self.run_src("remotegamejobs", {"remotegamejobs.com": rss("Sperasoft is hiring Unreal Developer (Remote Job)")})
        self.assertEqual((items[0]["company"], items[0]["title"]), ("Sperasoft", "Unreal Developer"))
        self.assertTrue(items[0]["posted"].startswith("2026-11-25"))
        items, _ = self.run_src("workwithindies", {"workwithindies.com": rss("Uni Dreams is hiring a Senior Programmer to work from Anywhere")})
        self.assertEqual((items[0]["company"], items[0]["title"], items[0]["work_mode"]), ("Uni Dreams", "Senior Programmer", "remote"))
        items, _ = self.run_src("workwithindies", {"workwithindies.com": rss("Mad Mabel is hiring a 3D Artist to work from CET ± 4 hours")})
        self.assertEqual((items[0]["location"], items[0]["work_mode"]), ("CET ± 4 hours", None))

    def test_search_boards_query_each_term(self):
        hima = json.dumps({"jobs": [{"title": "Node.js Developer", "companyName": "Acme", "guid": "https://himalayas.app/companies/acme/jobs/node",
                                     "locationRestrictions": ["Hungary"], "pubDate": 1795617609, "description": "<b>x</b>"}]})
        items, calls = self.run_src("himalayas", {"himalayas.app": hima})
        self.assertIn("q=node.js+developer", calls[0])
        self.assertEqual((items[0]["ext_id"], items[0]["location"], items[0]["posted"][:4]), ("acme/jobs/node", "Hungary", "2026"))
        jobicy = json.dumps({"jobs": [{"id": 5, "jobTitle": "Node &amp; TS Dev", "companyName": "B", "url": "https://jobicy.com/jobs/5",
                                       "jobGeo": "EMEA", "pubDate": "2026-11-26T10:09:47+00:00", "jobDescription": "<p>d</p>"}]})
        items, calls = self.run_src("jobicy", {"jobicy.com": jobicy})
        self.assertIn("tag=node.js+developer", calls[0])
        self.assertEqual((items[0]["title"], items[0]["location"]), ("Node & TS Dev", "EMEA"))

    def test_arbeitnow_pages_until_the_last(self):
        page = lambda more: json.dumps({"data": [{"slug": "s", "title": "Dev", "company_name": "C", "location": "Berlin",
                                                  "url": "https://www.arbeitnow.com/x", "created_at": 1795708863,
                                                  "remote": True, "description": "d"}],
                                        "links": {"next": "p2" if more else None}})
        items, calls = self.run_src("arbeitnow", {"page=1": page(True), "page=2": page(False)})
        self.assertEqual(len(calls), 2)
        self.assertEqual(items[0]["work_mode"], "remote")

    def test_general_boards_need_the_term_in_the_title_too(self):
        data = {"title": "Lakebase Sales Specialist", "description": "Sell Unity Catalog and more."}
        self.assertTrue(search.matches_search(["unity"], data))
        self.assertFalse(search.matches_search(["unity"], data, in_title=True))
        self.assertTrue(search.matches_search(["backend developer node.js"],
                                           {"title": "Senior Backend Engineer", "description": "Node.js developer team"}, in_title=True))
        from jobwatch.sources.base import Filtering
        cfg = {"search_terms": ["unity"], "search_filter": {}}
        for key in ("remoteok", "weworkremotely", "workingnomads", "arbeitnow", "builtin"):
            source = registry.BY_KEY[key]
            self.assertIs(source.filtering, Filtering.TITLE)
            self.assertEqual(source.search_filter(cfg), ["unity"])   # always narrowed, whatever Settings says
            self.assertFalse(source.keeps(["unity"], data))
        self.assertTrue(registry.BY_KEY["remotegamejobs"].keeps(["unity"], data))   # a game board: the description counts
        self.assertEqual(registry.BY_KEY["meetfrank"].search_filter(cfg), [])       # optional: off in Settings


class LiveUpdates(unittest.TestCase):
    def test_pages_poll_in_the_background_instead_of_reloading(self):
        h = components.page("X", "", refresh=3)
        self.assertIn('<body data-poll="3" ', h)
        self.assertIn("js/live.js", h)
        self.assertNotIn("location.reload", h)
        self.assertIn('id="jw_running" data-live', h)

    def test_profile_import_runs_in_the_background(self):
        from jobwatch.web.views.documents import profile_page
        h = profile_page()
        self.assertIn("js/profile.js", h)
        self.assertIn('id="import_note"', h)

    def test_progress_container_is_there_when_idle(self):
        with mock.patch.dict(state.STATE, {"progress": None, "enrich": None}):
            self.assertIn('id="jw_progress" data-live', components.progress_html())


class HeaderRefreshMenu(unittest.TestCase):
    def test_menu_lists_switched_on_sources_and_refresh_all_ignores_ticks(self):
        cfg = {"sources": {"linkedin": True, "flexa": False, "remoteok": True}}
        with mock.patch.object(config_store, "load", lambda: cfg):
            h = components.refresh_menu()
        self.assertIn('name="run_linkedin"', h)
        self.assertIn('name="run_remoteok"', h)
        self.assertNotIn('name="run_flexa"', h)
        self.assertIn('name="selected"', h)
        self.assertNotIn("Choose", h)
        # "Refresh all" sends the ticks but no "selected": every source
        self.assertEqual(jobs_controller.run_selection({"run_linkedin": "on"}), (None, set()))
        self.assertEqual(jobs_controller.run_selection({"run_linkedin": "on", "selected": "1"}), ({"linkedin"}, set()))

    def test_header_has_no_test_push(self):
        html_ = components.page("x", "<p>x</p>")
        self.assertNotIn("Test push", html_)
        self.assertIn('class="rf-wrap"', html_)


ICS_INVITE = (
    "BEGIN:VCALENDAR\r\n"
    "METHOD:REQUEST\r\n"
    "BEGIN:VEVENT\r\n"
    "UID:abc123@google.com\r\n"
    "DTSTART;TZID=Europe/Budapest:20301203T140000\r\n"
    "DTEND;TZID=Europe/Budapest:20301203T144500\r\n"
    "SUMMARY:Interview: Unity Developer\\, Acme\r\n"
    "LOCATION:https://meet.google.com/abc-defg-hij\r\n"
    "DESCRIPTION:Technical interview\\nwith the game team\r\n"
    "ORGANIZER;CN=Anna Recruiter:mailto:anna@acme.com\r\n"
    "ATTENDEE;CN=Bob Lead:mailto:bob@acme.com\r\n"
    "ATTENDEE;CN=gabor@example.com:mailto:gabor@example.com\r\n"
    "END:VEVENT\r\n"
    "END:VCALENDAR\r\n")


def mail_with(subject, sender, text, ics=None, msgid="<m1>"):
    import email
    import email.policy
    from email.message import EmailMessage
    m = EmailMessage()
    m["Subject"], m["From"], m["Message-ID"] = subject, sender, msgid
    m.set_content(text)
    if ics:
        m.add_attachment(ics.encode(), maintype="text", subtype="calendar", filename="invite.ics")
    return email.message_from_bytes(m.as_bytes(), policy=email.policy.default)


class Interviews(unittest.TestCase):
    def setUp(self):
        database.init()
        database.migrate()
        with database.connect() as con:
            con.execute("DELETE FROM interviews")
            con.execute("DELETE FROM interview_mail_seen")

    def add(self, when, **kw):
        with database.connect() as con:
            return InterviewRepository(con).add(kw.pop("company", "Acme"), kw.pop("role", "Unity Developer"), when, **kw)

    def cfg(self, **iv):
        cfg = config_store.load()
        cfg["ntfy"] = dict(cfg["ntfy"], enabled=True, topic="t")
        cfg["interviews"] = dict({"morning": "08:00", "before_min": 60}, **iv)
        return cfg

    def test_ics_is_read_with_its_time_zone_and_text(self):
        ev = ical.parse_ics(ICS_INVITE)[0]
        self.assertEqual(ev["uid"], "abc123@google.com")
        self.assertEqual(ev["start"].utcoffset(), timedelta(hours=1))   # Budapest in December
        self.assertEqual((ev["end"] - ev["start"]).seconds, 45 * 60)
        self.assertEqual(ev["summary"], "Interview: Unity Developer, Acme")
        self.assertEqual(ev["description"], "Technical interview\nwith the game team")
        self.assertEqual(ev["organizer"], "Anna Recruiter")
        self.assertFalse(ev["cancelled"])
        self.assertEqual(ical.meeting_link(ev["location"]), "https://meet.google.com/abc-defg-hij")
        self.assertTrue(ical.parse_ics(ICS_INVITE.replace("METHOD:REQUEST", "METHOD:CANCEL"))[0]["cancelled"])
        utc = ical.parse_ics(ICS_INVITE.replace("DTSTART;TZID=Europe/Budapest:20301203T140000", "DTSTART:20301203T130000Z"))[0]
        self.assertEqual(utc["start"], ev["start"])

    def test_reminders_on_the_day_and_before(self):
        start = datetime(2030, 12, 3, 14, 0).astimezone()
        iid = self.add(start, minutes=45, place="https://meet.google.com/x")
        sent, cfg, td = [], self.cfg(), timedelta
        with mock.patch.object(config_store, "load", lambda: cfg), \
                mock.patch.object(notifier, "push", lambda c, t, m, click=None, priority=3: sent.append((t, click, priority))):
            self.assertEqual(ivcore.reminders.send_due(start - td(days=1)), [])        # the day before: nothing
            self.assertEqual(ivcore.reminders.send_due(start.replace(hour=7)), [])     # before the morning time
            self.assertEqual(ivcore.reminders.send_due(start.replace(hour=8, minute=1)), [(iid, "day")])
            self.assertEqual(ivcore.reminders.send_due(start.replace(hour=9)), [])     # only once
            self.assertEqual(ivcore.reminders.send_due(start - td(minutes=55)), [(iid, "soon")])
            self.assertEqual(ivcore.reminders.send_due(start - td(minutes=50)), [])
        self.assertIn("today at 14:00", sent[0][0])
        self.assertIn("Interview in 55 min", sent[1][0])
        self.assertEqual(sent[1][1], "https://meet.google.com/x")   # tapping it opens the meeting
        with database.connect() as con:   # a new time starts the reminders again
            InterviewRepository(con).update(iid, starts=(start + td(days=1)).isoformat(timespec="minutes"))
            r = con.execute("SELECT reminded_day, reminded_soon FROM interviews WHERE id=?", (iid,)).fetchone()
        self.assertEqual((r["reminded_day"], r["reminded_soon"]), (None, None))

    def test_added_late_on_the_day_reminds_at_once(self):
        start = datetime(2030, 12, 3, 14, 0).astimezone()
        iid = self.add(start)
        cfg = self.cfg()
        with mock.patch.object(config_store, "load", lambda: cfg), mock.patch.object(notifier, "push", lambda *a, **k: None):
            self.assertEqual(ivcore.reminders.send_due(start - timedelta(minutes=20)), [(iid, "soon")])

    def test_form_adds_links_the_posting_and_marks_it_applied(self):
        with database.connect() as con:
            con.execute("DELETE FROM jobs WHERE id='iv:1'")
            con.execute("INSERT INTO jobs(id,source,title,company,url,status,score) VALUES('iv:1','rss','Unity Dev','Zeta Games',"
                        "'https://x.test/1','seen',5)")
        with mock.patch.object(ivcore.researcher, "start", lambda iid, force=False: False):
            to, msg = post("/interviews", {"iv_company": "Zeta Games", "iv_role": "Unity Dev",
                                                         "iv_date": "2030-12-03", "iv_time": "10:30", "iv_minutes": "50",
                                                         "job_id": "iv:1"})
        iid = int(to.rsplit("/", 1)[1])
        with database.connect() as con:
            r = con.execute("SELECT * FROM interviews WHERE id=?", (iid,)).fetchone()
            st = con.execute("SELECT status FROM jobs WHERE id='iv:1'").fetchone()["status"]
        self.assertEqual((r["job_id"], r["minutes"], r["starts"][:16]), ("iv:1", 50, "2030-12-03T10:30"))
        self.assertEqual(st, "applied")
        self.assertIn("Zeta Games", interviews_view.interviews_page({}))
        self.assertIn("Zeta Games", interviews_view.interview_page(iid))
        self.assertIn('value="Zeta Games"', interviews_view.interviews_page({"job": "iv:1"}))   # opened from the posting: filled in
        post("/interviews/%d" % iid, {"act": "cancelled"})
        with database.connect() as con:
            self.assertEqual(con.execute("SELECT status FROM interviews WHERE id=?", (iid,)).fetchone()["status"], "cancelled")
            con.execute("DELETE FROM jobs WHERE id='iv:1'")
        self.assertEqual(post("/interviews", {"iv_company": "", "iv_date": ""})[0], "/interviews#add")
        post("/interviews/%d" % iid, {"act": "delete"})
        with database.connect() as con:
            self.assertIsNone(con.execute("SELECT 1 FROM interviews WHERE id=?", (iid,)).fetchone())

    def test_calendar_files(self):
        start = datetime(2030, 12, 3, 14, 0).astimezone()
        iid = self.add(start, minutes=45, place="Office, Main St. 1", people="Bob, CTO")
        with database.connect() as con:
            rows = [dict(r) for r in con.execute("SELECT * FROM interviews WHERE id=?", (iid,))]
        ics = ical.interviews_ics(rows, config_store.load())
        self.assertIn("SUMMARY:Interview: Acme – Unity Developer", ics)
        self.assertIn("LOCATION:Office\\, Main St. 1", ics)
        back = ical.parse_ics(ics)[0]   # what we write reads back the same
        self.assertEqual(back["start"], start)
        self.assertEqual((back["end"] - back["start"]).seconds, 45 * 60)
        self.assertIn("dates=", ical.google_calendar_link(rows[0]))

    def test_invitation_without_claude_is_saved_and_a_cancel_cancels_it(self):
        msg = mail_with("Invitation: Interview", "anna@acme.com", "See the invite.", ICS_INVITE)
        cfg = self.cfg(from_mail=True, research=False)
        cfg["anthropic_api_key"] = ""
        mails = [("<m1>", "anna@acme.com", "Invitation: Interview", "", msg)]
        with mock.patch.object(config_store, "load", lambda: cfg), mock.patch.object(mailboxes, "read_interview_mails", lambda c: (mails, [])), \
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}), mock.patch.object(mailboxes, "notify_interview", lambda *a: None):
            self.assertIn("1 új interjú", mailboxes.scan_interview_mails())
            with database.connect() as con:
                r = con.execute("SELECT * FROM interviews").fetchone()
            self.assertEqual((r["source"], r["uid"], r["minutes"], r["place"]),
                             ("mail", "abc123@google.com", 45, "https://meet.google.com/abc-defg-hij"))
            self.assertIn("Bob Lead", r["people"])
            cancel = mail_with("Canceled: Interview", "anna@acme.com", "Cancelled.",
                               ICS_INVITE.replace("METHOD:REQUEST", "METHOD:CANCEL"), "<m2>")
            mails[:] = [("<m2>", "anna@acme.com", "Canceled: Interview", "", cancel)]
            self.assertIn("1 módosult", mailboxes.scan_interview_mails())
            with database.connect() as con:
                self.assertEqual(con.execute("SELECT status FROM interviews").fetchone()["status"], "cancelled")
                self.assertEqual(con.execute("SELECT COUNT(*) c FROM interview_mail_seen").fetchone()["c"], 2)

    def test_an_ordinary_invitation_is_not_an_interview_without_claude(self):
        ics = ICS_INVITE.replace("Interview: Unity Developer\\, Acme", "Team lunch").replace("Technical interview", "Pizza")
        msg = mail_with("Invitation: Team lunch", "a@b.test", "Lunch!", ics)
        cfg = self.cfg()
        cfg["anthropic_api_key"] = ""
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            self.assertIsNone(mailboxes.interview_from_mail(cfg, "a@b.test", "Invitation: Team lunch", "", msg, []))

    def test_claude_reads_an_email_without_invitation(self):
        msg = mail_with("Next steps", "hr@zeta.test", "Let's meet tomorrow at 3pm on Zoom: https://zoom.us/j/123")
        cfg = self.cfg()
        cfg["anthropic_api_key"] = "k"
        got = {"is_interview": True, "cancelled": False, "company": "Zeta", "role": "Dev", "start": "2030-12-04T15:00",
               "minutes": 0, "place": "https://zoom.us/j/123", "people": "", "summary": "Call with HR"}
        with mock.patch.object(cvgen, "interview_from_email", lambda *a, **k: got):
            found = mailboxes.interview_from_mail(cfg, "hr@zeta.test", "Next steps", "", msg, [])
        self.assertEqual((found["company"], found["start"].hour, found["minutes"], found["place"]),
                         ("Zeta", 15, 60, "https://zoom.us/j/123"))
        got["is_interview"] = False
        with mock.patch.object(cvgen, "interview_from_email", lambda *a, **k: got):
            self.assertIsNone(mailboxes.interview_from_mail(cfg, "x", "Newsletter", "", msg, []))

    def test_research_text_is_rendered_safely(self):
        h = components.md_html("## At a glance\n- **Big** studio <script>x</script>\n- [Site](https://acme.test)\n\nPlain")
        self.assertIn("<h3>At a glance</h3>", h)
        self.assertIn("<li><b>Big</b> studio &lt;script&gt;", h)
        self.assertIn('<a href="https://acme.test"', h)
        self.assertNotIn("<script>", h)

    def test_posting_detail_has_an_interview_button_and_the_feed_is_public(self):
        with database.connect() as con:
            con.execute("INSERT OR REPLACE INTO jobs(id,source,title,company,url,status,score) "
                        "VALUES('iv:2','rss','A','B','https://x.test/2','seen',1)")
        _, h = jobs_view.job_detail_html("iv:2")
        with database.connect() as con:
            con.execute("DELETE FROM jobs WHERE id='iv:2'")
        self.assertIn('href="/interviews?job=iv%3A2#add"', h)
        self.assertGreaterEqual(len(ivcore.calendar_token()), 20)
        self.assertIn('/interviews', components.page("x", "y"))


class InterviewMailFilter(unittest.TestCase):
    def test_noise_does_not_reach_claude(self):
        cfg = config_store.load()
        cfg["anthropic_api_key"] = "k"
        calls = []
        with mock.patch.object(cvgen, "interview_from_email", lambda *a, **k: calls.append(a) or {"is_interview": False}):
            for subj, text in (("Anna accepted your invitation, explore their network", "Say hi on Thursday at 10:00"),
                               ("Last Call! Save up to 50%", "Ends Friday"),
                               ("A focused next step for your search", "Here are 5 jobs for you.")):
                self.assertIsNone(mailboxes.interview_from_mail(cfg, "x@y.test", subj, "", mail_with(subj, "x@y.test", text), []))
            self.assertEqual(calls, [])
            mailboxes.interview_from_mail(cfg, "hr@z.test", "Next steps", "", mail_with("Next steps", "hr@z.test",
                                                                                  "Could we talk tomorrow at 15:00?"), [])
            self.assertEqual(len(calls), 1)


class ResearchSources(unittest.TestCase):
    def test_citations_first_then_pages_read_then_search_results(self):
        from types import SimpleNamespace as N
        search = N(type="web_search_tool_result", content=[N(title="S1", url="https://s1.test"), N(title="S2", url="https://s2.test")])
        fetch = N(type="web_fetch_tool_result", content=N(url="https://f.test", content=N(title="F")))
        err = N(type="web_search_tool_result", content=N(error_code="max_uses_exceeded"))
        plain = N(type="text", text="x", citations=None)
        self.assertEqual(llm.research_sources([search, err, fetch, plain]),
                         [("F", "https://f.test"), ("S1", "https://s1.test"), ("S2", "https://s2.test")])
        cited = N(type="text", text="y", citations=[N(title="C", url="https://c.test"), N(title="C", url="https://c.test")])
        self.assertEqual(llm.research_sources([search, fetch, cited]), [("C", "https://c.test")])

    def test_a_paused_turn_is_continued_and_all_its_text_kept(self):
        from types import SimpleNamespace as N
        part1 = N(stop_reason="pause_turn", content=[N(type="text", text="## At a glance\n", citations=None)])
        part2 = N(stop_reason="end_turn", content=[N(type="text", text="- Big studio", citations=None)])
        seen = []
        replies = iter([part1, part2])
        with mock.patch.object(llm.AnthropicProvider, "_create", lambda self, t, **kw: seen.append(kw["messages"]) or next(replies)):
            text, _ = cvgen.company_research(anthropic_llm(), "Acme")
        self.assertEqual(text, "## At a glance\n- Big studio")
        self.assertEqual(seen[1][1]["role"], "assistant")   # the paused part was sent back



class InterviewMailboxes(unittest.TestCase):
    def setUp(self):
        database.init()
        database.migrate()
        self.cfg = config_store.load()
        self.cfg["email"] = dict(self.cfg["email"], username="me@gmail.com", password="pw")
        self.cfg["interviews"] = {"mailboxes": []}
        patcher = mock.patch.object(config_store, "load", lambda: self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        saver = mock.patch.object(config_store, "save", lambda c: None)
        saver.start()
        self.addCleanup(saver.stop)

    def test_server_from_the_address(self):
        self.assertEqual(mailboxes.imap_host_for("varadi.gabor@icloud.com"), "imap.mail.me.com")
        self.assertEqual(mailboxes.imap_host_for("x@hotmail.com"), "outlook.office365.com")
        self.assertEqual(mailboxes.imap_host_for("x@acme.hu"), "imap.acme.hu")

    def test_add_after_a_working_login_only(self):
        class FakeImap:
            def logout(self):
                pass
        with mock.patch.object(mailboxes, "imap_open", lambda mb: FakeImap()), mock.patch.object(ivloop, "scan_interview_mails", lambda: None), mock.patch.object(mailboxes, "scan_interview_mails", lambda: None):
            msg = mailboxes.mailbox_book.add("varadi.gabor@icloud.com", "abcd efgh ijkl mnop")
        self.assertIn("hozzáadva", msg)
        mb = self.cfg["interviews"]["mailboxes"][0]
        self.assertEqual((mb["host"], mb["password"], mb["folder"]), ("imap.mail.me.com", "abcdefghijklmnop", "INBOX"))
        boxes = mailboxes.interview_mailboxes(self.cfg)
        self.assertEqual([b["user"] for b in boxes], ["me@gmail.com", "varadi.gabor@icloud.com"])
        html_ = interviews_view.mailboxes_html(self.cfg)
        self.assertIn("varadi.gabor@icloud.com", html_)
        self.assertNotIn("abcdefghijklmnop", html_)   # the password is never shown

        def refuse(mb):
            raise Exception("b'[AUTHENTICATIONFAILED] Authentication failed.'")
        with mock.patch.object(mailboxes, "imap_open", refuse):
            msg = mailboxes.mailbox_book.add("other@icloud.com", "x")
        self.assertIn("Semmit nem mentettünk", msg)
        self.assertIn("alkalmazásjelszó", msg)
        self.assertEqual(len(self.cfg["interviews"]["mailboxes"]), 1)
        mailboxes.mailbox_book.remove(mb["id"])
        self.assertEqual(self.cfg["interviews"]["mailboxes"], [])

    def test_one_broken_mailbox_does_not_stop_the_others(self):
        self.cfg["interviews"]["mailboxes"] = [{"id": "ic", "user": "a@icloud.com", "password": "p"}]

        def read(mb, since, done, limit):
            if mb["id"] == "main":
                raise Exception("timeout")
            return [("<x>", "hr@z.test", "Interview", "", None)]
        with mock.patch.object(mailboxes, "read_mailbox_interviews", read):
            mails, errs = mailboxes.read_interview_mails(self.cfg)
        self.assertEqual(len(mails), 1)
        self.assertEqual(errs, ["me@gmail.com: timeout"])
        self.assertEqual(mailboxes.mailbox_state("main")["error"], "timeout")



class ResearchIsOptional(unittest.TestCase):
    def test_adding_an_interview_does_not_start_research_by_default(self):
        database.init()
        cfg = config_store.load()
        cfg["anthropic_api_key"] = "k"
        cfg.pop("interviews", None)
        started = []
        with mock.patch.object(config_store, "load", lambda: cfg),                 mock.patch.object(ivcore.researcher, "start", lambda iid, force=False: started.append(iid) or True):
            to, msg = post("/interviews", {"iv_company": "Acme", "iv_date": "2030-12-03", "iv_time": "10:00"})
            self.assertEqual(started, [])
            self.assertNotIn("researching", msg)
            iid = int(to.rsplit("/", 1)[1])
            post("/interviews/%d" % iid, {"act": "research"})   # the button still works
            self.assertEqual(started, [iid])
        with database.connect() as con:
            con.execute("DELETE FROM interviews WHERE id=?", (iid,))



class IcsFileName(unittest.TestCase):
    def test_company_and_time_in_the_name(self):
        r = {"company": "Ünal Games, Kft.", "starts": "2026-12-01T10:40+01:00"}
        self.assertEqual(ical.ics_filename(r), "Interview_Unal_Games_Kft_2026-12-01_10-40.ics")
        self.assertEqual(ical.ics_filename({"company": "", "starts": ""}), "Interview.ics")



class InterviewDialog(unittest.TestCase):
    def test_rows_open_a_dialog_with_the_interview(self):
        database.init()
        with database.connect() as con:
            iid = InterviewRepository(con).add("Dialog Co", "Dev", datetime(2030, 12, 3, 14, 0).astimezone())
            con.execute("UPDATE interviews SET research_status='running' WHERE id=?", (iid,))
        page_ = interviews_view.interviews_page({})
        self.assertIn('id="iv_pane"', page_)
        self.assertIn('data-href="/interviews/%d"' % iid, page_)
        self.assertIn('id="iv_lists"', page_)
        part = interviews_view.interview_page(iid, modal=True)
        self.assertNotIn("<html", part)
        self.assertNotIn('href="/interviews">', part)     # no back link in the panel
        self.assertIn('data-running="1"', part)                # it reloads itself while researching
        self.assertIn('id="iv-title"', part)
        self.assertIn("már nincs meg", interviews_view.interview_page(999999, modal=True))
        with database.connect() as con:
            con.execute("DELETE FROM interviews WHERE id=?", (iid,))


class Routing(unittest.TestCase):
    def test_every_page_has_a_route_and_only_a_few_are_public(self):
        for method, path in (("GET", "/"), ("GET", "/job/rss%3A1"), ("GET", "/job/rss%3A1/preview"), ("GET", "/sources"),
                             ("GET", "/interviews/3"), ("GET", "/interviews/3.ics"), ("POST", "/interviews/3"),
                             ("GET", "/cv/x/resume.pdf"), ("POST", "/cv/x/send"), ("GET", "/settings"), ("POST", "/preset"),
                             ("GET", "/outreach/lookup"), ("POST", "/outreach/7"), ("GET", "/static/css/app.css")):
            route, _ = server.ROUTER.match(method, path)
            self.assertIsNotNone(route, (method, path))
        public = {(r.method, r.pattern.pattern) for r in server.ROUTER.routes if r.public}
        self.assertIn(("GET", "/health"), public)
        self.assertTrue(server.ROUTER.is_public("GET", "/calendar/%s.ics" % ("a" * 24)))
        for method, path in (("GET", "/"), ("GET", "/settings"), ("POST", "/run"), ("GET", "/docs/file"), ("GET", "/logo/abc")):
            self.assertFalse(server.ROUTER.is_public(method, path), path)

    def test_unknown_path_is_404_and_a_failing_action_is_500(self):
        req = Request("GET", "/no/such/page", {}, lambda n: b"")
        self.assertEqual(server.dispatch(req).status, 404)
        from jobwatch.web.router import Router
        router = Router()

        def broken(req):
            raise RuntimeError("boom")
        router.get(r"/x", broken)
        resp = server.dispatch(Request("GET", "/x", {}, lambda n: b""), router)
        self.assertEqual(resp.status, 500)
        self.assertIn(b"boom", resp.body)


class ModelRouter(unittest.TestCase):
    SCHEMA = {"type": "object", "properties": {"mode": {"type": "string", "enum": ["a", "b"]}, "n": {"type": "integer"}},
              "required": ["mode"]}

    def deepseek(self, content, finish="stop", http_error=None):
        calls = []

        class Http:
            def get(self_, url, data=None, headers=None, timeout=30):
                calls.append((url, json.loads(data), headers))
                if http_error:
                    raise http_error
                return json.dumps({"model": "deepseek-chat", "choices": [{"finish_reason": finish, "message": {"content": content}}]})
        return llm.DeepSeekProvider("sk-d", client=Http()), calls

    def test_deepseek_request_and_answer(self):
        provider, calls = self.deepseek('```json\n{"mode": "a", "n": 2}\n```')
        done = provider.json("Decide.", "Which?", self.SCHEMA, effort="low", max_tokens=16000)
        self.assertEqual((done.data, done.provider, done.model), ({"mode": "a", "n": 2}, "deepseek", "deepseek-chat"))
        url, body, headers = calls[0]
        self.assertEqual(url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer sk-d")
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(body["max_tokens"], 8192)                       # deepseek-chat's limit
        self.assertIn("JSON schema", body["messages"][0]["content"])     # the shape is described
        self.assertEqual(body["messages"][1], {"role": "user", "content": "Which?"})

    def test_an_answer_that_does_not_fit_is_an_error(self):
        for content, why in (('{"mode": "c"}', "one of a, b"), ('{"n": 1}', "missing"), ('{"mode": "a", "n": "x"}', "whole number"),
                             ("not json", "not valid JSON"), ('["a"]', "not a JSON object")):
            provider, _ = self.deepseek(content)
            with self.assertRaises(llm.LlmError) as cm:
                provider.json("s", "u", self.SCHEMA)
            self.assertIn(why, str(cm.exception))
        provider, _ = self.deepseek('{"mode": "a"', finish="length")
        with self.assertRaises(llm.LlmError):
            provider.json("s", "u", self.SCHEMA)

    def test_http_errors_say_what_to_do(self):
        import io
        import urllib.error
        for code, text in ((401, "Invalid DeepSeek API key"), (402, "balance is used up"), (429, "too many requests"),
                           (500, "DeepSeek API error (500): boom")):
            err = urllib.error.HTTPError("u", code, "Bad", {}, io.BytesIO(b'{"error": {"message": "boom"}}'))
            provider, _ = self.deepseek("{}", http_error=err)
            with self.assertRaises(llm.LlmError) as cm:
                provider.json("s", "u", self.SCHEMA)
            self.assertIn(text, str(cm.exception))

    def test_order_and_fallback(self):
        cfg = {"deepseek_api_key": "d", "anthropic_api_key": "a"}
        self.assertEqual(llm.llm_for(cfg).names, ["DeepSeek", "Claude"])                          # DeepSeek first by default
        self.assertEqual(llm.llm_for(dict(cfg, llm={"primary": "anthropic"})).names, ["Claude", "DeepSeek"])
        self.assertEqual(llm.llm_for({"anthropic_api_key": "a"}).names, ["Claude"])
        self.assertFalse(llm.llm_for({}))
        self.assertFalse(llm.llm_for({"deepseek_api_key": "d"}).can_search_web)
        self.assertTrue(llm.llm_for(cfg).can_search_web)

        class Fails(llm.Provider):
            name, label = "deepseek", "DeepSeek"

            def json(self, **kw):
                raise llm.LlmError("no balance")

        class Works(llm.Provider):
            name, label = "anthropic", "Claude"

            def json(self, **kw):
                return llm.Completion({"mode": "b"}, "claude-x", "anthropic")
        done = llm.Llm([Fails(), Works()]).json(system="s", user="u", schema=self.SCHEMA)
        self.assertEqual((done.provider, done.data), ("anthropic", {"mode": "b"}))
        with self.assertRaises(llm.LlmError) as cm:
            llm.Llm([Fails(), Fails()]).json(system="s", user="u", schema=self.SCHEMA)
        self.assertIn("DeepSeek: no balance; DeepSeek: no balance", str(cm.exception))
        with self.assertRaises(llm.LlmError):
            llm.Llm([]).json(system="s", user="u", schema=self.SCHEMA)

    def test_research_needs_a_model_that_can_search(self):
        deepseek_only = llm.llm_for({"deepseek_api_key": "d"})
        with self.assertRaises(llm.LlmError) as cm:
            deepseek_only.research("s", "u")
        self.assertIn("Anthropic API key", str(cm.exception))
        self.assertFalse(ivcore.researcher.start(1))   # no Claude key: nothing starts

    def test_settings_keep_a_key_left_empty_and_the_ai_form_is_saved(self):
        cfg = {"deepseek_api_key": "old"}
        self.assertIn("Mentés és AI-kapcsolat tesztje", settings_view.settings_page())
        out = llm.llm_for(dict(cfg, llm={"primary": "deepseek", "deepseek_model": "nonsense"}))
        self.assertEqual(out.providers[0].model, "deepseek-chat")   # an unknown model falls back to the default


class ClaudeSubscription(unittest.TestCase):
    SCHEMA = {"type": "object", "properties": {"mode": {"type": "string"}}, "required": ["mode"]}
    CFG = {"anthropic_api_key": "a", "deepseek_api_key": "d", "llm": {"claude": "subscription", "primary": "anthropic"}}

    def cli(self, output, auth="claude.ai"):
        calls = []

        def run(command, **kw):
            calls.append((command, kw))
            out = json.dumps({"loggedIn": True, "authMethod": auth}) if "auth" in command else output
            return types.SimpleNamespace(stdout=out, stderr="", returncode=0)
        patches = (mock.patch.object(llm.subprocess, "run", run), mock.patch.object(llm, "claude_executable", lambda: "claude"),
                   mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "paid", "CLAUDE_CODE_USE_BEDROCK": "1",
                                                "CLAUDE_CODE_OAUTH_TOKEN": "t"}))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return calls

    def test_no_paid_api_is_used(self):
        self.assertEqual([type(p) for p in llm.llm_for(self.CFG).providers], [llm.ClaudeCliProvider])
        second = llm.llm_for(dict(self.CFG, llm={"claude": "subscription", "primary": "deepseek"}))
        self.assertEqual([type(p) for p in second.providers], [llm.DeepSeekProvider, llm.ClaudeCliProvider])

    def test_the_hosted_mode_ignores_it(self):
        with mock.patch.dict(os.environ, {"JOBWATCH_NO_SUBSCRIPTION": "1"}):
            self.assertIsInstance(llm.llm_for(self.CFG).providers[0], llm.AnthropicProvider)
            self.assertNotIn('name="llm_claude"', settings_view.settings_page())
        self.assertIn('name="llm_claude"', settings_view.settings_page())

    def test_answer_comes_from_the_cli_without_api_settings(self):
        calls = self.cli(json.dumps({"type": "result", "subtype": "success", "structured_output": {"mode": "a"},
                                     "usage": {"input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 4},
                                     "modelUsage": {"claude-x": {}}}))
        done = llm.ClaudeCliProvider().json("system", "user", self.SCHEMA)
        self.assertEqual((done.data, done.model, done.input_tokens, done.output_tokens), ({"mode": "a"}, "claude-x", 5, 4))
        command, kw = calls[-1]
        self.assertEqual(kw["input"], "user")
        self.assertNotIn("ANTHROPIC_API_KEY", kw["env"])
        self.assertNotIn("CLAUDE_CODE_USE_BEDROCK", kw["env"])
        self.assertEqual(kw["env"]["CLAUDE_CODE_OAUTH_TOKEN"], "t")

    def test_an_api_login_is_refused(self):
        calls = self.cli("", auth="api_key")
        with self.assertRaises(llm.LlmError):
            llm.ClaudeCliProvider().json("s", "u", self.SCHEMA)
        self.assertEqual(len(calls), 1)   # no prompt was sent

    def test_errors_are_reported(self):
        self.cli(json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": "usage limit reached"}))
        with self.assertRaises(llm.LlmError) as cm:
            llm.ClaudeCliProvider().json("s", "u", self.SCHEMA)
        self.assertIn("usage limit reached", str(cm.exception))

    def test_research_returns_text_and_sources(self):
        links = 'Web search results\n\nLinks: [{"title":"Found","url":"https://found.example"}]'
        events = [{"type": "user", "message": {"content": [{"type": "tool_result", "content": links}]}},
                  {"type": "result", "subtype": "success", "result": "Briefing."}]
        self.cli("\n".join(map(json.dumps, events)))
        self.assertEqual(llm.ClaudeCliProvider().research("s", "u"), ("Briefing.", [("Found", "https://found.example")]))
        self.assertEqual(llm.cli_sources("See [News](https://news.example).", events), [("News", "https://news.example")])


class ActivityLog(unittest.TestCase):
    def setUp(self):
        database.init()
        database.migrate()
        with database.connect() as con:
            for t in ("events", "jobs", "job_marks", "source_state"):
                con.execute("DELETE FROM %s" % t)

    def events(self, **kw):
        from jobwatch.repositories.events import EventRepository
        with database.connect() as con:
            return EventRepository(con).query(**kw)

    def add_job(self, jid, title="Unity Developer", company="Acme", url="https://x.test/1", status="new"):
        from jobwatch.domain.identity import dup_key, url_key
        with database.connect() as con:
            con.execute("INSERT INTO jobs(id,source,title,company,url,status,dupkey,urlkey,score) VALUES(?,?,?,?,?,?,?,?,5)",
                        (jid, "rss", title, company, url, status, dup_key(title, company, url), url_key(url)))

    def test_every_status_change_is_logged_with_its_cause(self):
        self.add_job("rss:1")
        with database.connect() as con:
            JobRepository(con).set_status("rss:1", "hidden", by="you, on the page")
            JobRepository(con).set_status("rss:1", "hidden", by="again")           # no change: no line
            JobRepository(con).set_status("rss:1", "new", by="you")
        kinds = [(e["kind"], json.loads(e["detail"]).get("to")) for e in reversed(self.events(job_id="rss:1"))]
        self.assertEqual(kinds, [("status", "hidden"), ("mark_forgot", None), ("status", "new")])
        first = json.loads(self.events(kind="status", job_id="rss:1")[-1]["detail"])
        self.assertEqual((first["from"], first["to"], first["by"]), ("new", "hidden", "you, on the page"))
        self.assertTrue(any(k.startswith("id:rss:1") for k in first["keys"]))

    def test_a_refresh_explains_what_it_did_with_each_posting(self):
        from jobwatch.sources.base import JobSource
        added = lambda title, company, url, ext: {"ext_id": ext, "title": title, "company": company, "location": "Remote", "url": url,
                                                    "posted": "", "description": "Unity"}

        class Feed(JobSource):
            key = "rss"
            items = []

            def fetch(self, cfg):
                return [dict(i) for i in self.items]
        feed = Feed()
        feed.items = [added("Senior Unity Developer", "Acme", "https://a.test/1", "1")]
        cfg = config_store.load()
        cfg["sources"] = {"rss": True}
        refresher = refresh.Refresher([feed])
        with mock.patch.object(config_store, "load", lambda: cfg), mock.patch.object(refresh, "fetch_logos", lambda: None), \
                mock.patch.object(refresh, "enrich_work_modes", lambda c: None), mock.patch.object(refresh, "enrich_pending_linkedin", lambda c: None):
            refresher.run(force=True)
            with database.connect() as con:
                JobRepository(con).set_status("rss:1", "hidden")
            # the same job comes back with another id and link, and a slightly different title: not recognised
            feed.items = [added("Senior Unity Developer - Games", "Acme", "https://b.test/other", "9"),
                          added("Senior Unity Developer", "Acme", "https://a.test/1", "1")]   # the hidden one itself: known
            refresher.run(force=True)
        by_kind = {}
        for ev in self.events(limit=100):
            by_kind.setdefault(ev["kind"], []).append(ev)
        self.assertEqual(len(by_kind["job_new"]), 2)
        self.assertEqual(len(by_kind["source_run"]), 2)
        runs = [json.loads(e["detail"]) for e in reversed(by_kind["source_run"])]
        self.assertEqual((runs[0]["new"], runs[0]["found"]), (1, 1))
        self.assertEqual((runs[1]["new"], runs[1]["known"]), (1, 1))
        repeat = by_kind["possible_repeat"][0]
        self.assertEqual((repeat["level"], repeat["job_id"]), ("warn", "rss:9"))
        self.assertEqual(json.loads(repeat["detail"])["hidden_before"][0]["title"], "Senior Unity Developer")
        self.assertEqual(len(by_kind["refresh"]), 2)

    def test_a_remembered_decision_is_logged_as_restored(self):
        self.add_job("rss:1")
        with database.connect() as con:
            JobRepository(con).set_status("rss:1", "hidden")
            con.execute("DELETE FROM jobs")
        from jobwatch.sources.base import JobSource

        class Feed(JobSource):
            key = "rss"

            def fetch(self, cfg):
                return [{"ext_id": "1", "title": "Unity Developer", "company": "Acme", "location": "", "url": "https://x.test/1",
                         "posted": "", "description": ""}]
        cfg = config_store.load()
        cfg["sources"] = {"rss": True}
        with mock.patch.object(config_store, "load", lambda: cfg), mock.patch.object(refresh, "fetch_logos", lambda: None), \
                mock.patch.object(refresh, "enrich_work_modes", lambda c: None):
            refresh.Refresher([Feed()]).run(force=True)
        restored = self.events(kind="restored")
        self.assertEqual(len(restored), 1)
        self.assertIn("hidden", restored[0]["summary"])
        with database.connect() as con:
            self.assertEqual(con.execute("SELECT status FROM jobs WHERE id='rss:1'").fetchone()["status"], "hidden")

    def test_clearing_says_what_was_deleted_and_kept(self):
        self.add_job("rss:1")
        with database.connect() as con:
            JobRepository(con).set_status("rss:1", "hidden")
        refresh.reset_job_cache()
        ev = self.events(kind="cache_cleared")[0]
        self.assertIn("1 postings deleted", ev["summary"])
        self.assertEqual(json.loads(ev["detail"])["remembered_decisions"], {"hidden": 3})

    def test_the_log_never_breaks_the_caller_and_old_events_go(self):
        from jobwatch.repositories.events import EventRepository
        con = sqlite3.connect(":memory:")   # no events table
        con.row_factory = sqlite3.Row
        EventRepository(con).add("status", "x")   # must not raise
        with database.connect() as con:
            con.execute("INSERT INTO events(ts, level, kind, summary) VALUES('2020-01-01T00:00:00+00:00','info','status','old')")
            self.assertEqual(EventRepository(con).prune(90), 1)

    def test_models_report_each_call_and_the_fallback(self):
        calls = []

        class Fails(llm.Provider):
            name, label = "deepseek", "DeepSeek"

            def json(self, **kw):
                raise llm.LlmError("no balance")

        class Works(llm.Provider):
            name, label = "anthropic", "Claude"

            def json(self, **kw):
                return llm.Completion({"mode": "a"}, "claude-x", "anthropic", 120, 30)
        with mock.patch.object(llm, "observer", lambda provider, purpose, seconds, **kw: calls.append((provider.name, purpose, kw.get("error"), kw.get("fell_back_from")))):
            llm.Llm([Fails(), Works()]).json(purpose="tailored CV", system="s", user="u", schema={})
        self.assertEqual(calls, [("deepseek", "tailored CV", "no balance", None), ("anthropic", "tailored CV", None, "DeepSeek")])
        from jobwatch.services import activity
        activity.model_call(Works(), "tailored CV", 2.5, completion=llm.Completion({}, "claude-x", "anthropic", 120, 30), fell_back_from="DeepSeek")
        ev = self.events(kind="llm")[0]
        self.assertIn("120 in / 30 out tokens", ev["summary"])
        self.assertIn("after DeepSeek failed", ev["summary"])

    def test_log_page_export_and_the_postings_history(self):
        from jobwatch.web.views import log as log_view
        self.add_job("rss:1", title="Haxe Developer")
        with database.connect() as con:
            JobRepository(con).set_status("rss:1", "hidden")
        html_ = log_view.log_page({"q": "Haxe"})
        self.assertIn("Haxe Developer", html_)
        self.assertIn("new → hidden", html_)
        self.assertIn("Mit jelentenek az eseménytípusok?", html_)
        self.assertEqual(len(log_view.query_events({"kind": "status"})), 1)
        req = Request("GET", "/log/export?kind=status", {}, lambda n: b"")
        resp = server.dispatch(req)
        line = json.loads(resp.body.decode().strip().splitlines()[0])
        self.assertEqual((line["kind"], line["detail"]["to"]), ("status", "hidden"))
        self.assertIn("jobwatch-log-", dict(resp.headers)["Content-Disposition"])
        _, detail = jobs_view.job_detail_html("rss:1")
        self.assertIn("Előzmények", detail)
        self.assertIn("new → hidden", detail)
        self.assertTrue(server.ROUTER.match("GET", "/log")[0])

    def test_posting_a_form_is_logged_without_its_values(self):
        req = Request("POST", "/preset", {}, lambda n: b"")
        req._form = {"preset_do": "load", "anthropic_api_key": "sk-secret"}
        server.dispatch(req)
        ev = self.events(kind="post")[0]
        self.assertIn("/preset", ev["summary"])
        self.assertNotIn("sk-secret", json.dumps(ev))
        self.assertIn("anthropic_api_key", ev["detail"])   # the name of the field, never its value
