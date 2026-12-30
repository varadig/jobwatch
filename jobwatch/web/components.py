"""The building blocks of the pages: icons, the layout, form fields, sections."""
import hashlib
import json
import os
import re
import threading
import urllib.parse

from jobwatch.i18n import EN, JS_KEYS, _, language
from jobwatch.config import config_store
from jobwatch.domain.workmode import mode_why, unknown_reason
from jobwatch.env import STATIC_DIR
from jobwatch.models import FETCHED_SOURCES, SOURCES_INFO, WORK_MODES
from jobwatch.services.state import STATE
from jobwatch.tuning import tuning
from jobwatch.util.text import e, norm

REQ = threading.local()  # current request path (active menu item)


WORK_ICONS = {"remote": "home", "hybrid": "home_work", "onsite": "apartment", "unknown": "help"}


# Material Symbols Outlined (Google, Apache License 2.0). static/material-symbols.woff2 holds only these icons, each at
# its own code point: after adding one here, rebuild it with tools/make_symbols.py.
ICONS = {
    "location_on": 0xe0c8, "home": 0xe88a, "home_work": 0xea09, "apartment": 0xea40, "help": 0xe887,
    "edit": 0xe150, "auto_awesome": 0xe65f, "autorenew": 0xe028, "history": 0xe28e, "hourglass_top": 0xea5b,
    "work": 0xe8f9, "notifications": 0xe7f4, "refresh": 0xe5d5, "delete": 0xe872, "check_circle": 0xe86c,
    "error": 0xe000, "event_busy": 0xe615, "fiber_new": 0xe05e, "move_to_inbox": 0xe168, "star": 0xe838,
    "visibility": 0xe417, "visibility_off": 0xe8f5, "calendar_today": 0xe935, "target": 0xe719, "repeat": 0xe040,
    "open_in_new": 0xe895, "close": 0xe14c, "arrow_back": 0xe5c4, "subdirectory_arrow_right": 0xe5da,
    "check": 0xe5ca, "circle": 0xef4a, "expand_more": 0xe5cf, "tune": 0xe429,
    "event": 0xe24f, "calendar_month": 0xebcc, "videocam": 0xe04b, "travel_explore": 0xe2db, "download": 0xe171,
    "mail": 0xe0be, "person": 0xe7fd, "add": 0xe145, "task_alt": 0xe2e6, "undo": 0xe166,
}


def font_version():
    try:
        with open(os.path.join(STATIC_DIR, "material-symbols.woff2"), "rb") as fh:
            return hashlib.md5(fh.read()).hexdigest()[:10]
    except OSError:
        return "0"


def ic(name, fill=False):
    """An icon (decorative: the text next to it, or the button's label, says what it means)."""
    return '<span class="ms%s" aria-hidden="true">&#x%x;</span>' % (" fill" if fill else "", ICONS[name])


def wm_html(k):
    """A work mode with its icon."""
    return ic(WORK_ICONS.get(k, "help")) + " " + e(_(WORK_MODES.get(k, k)))


def logo_html(company, files, size=40):
    """The company's logo, or its initials when there is no logo."""
    key = norm(company)
    if key in files:
        return '<img class="logo" src="/logo/%s" alt="" width="%d" height="%d" loading="lazy">' % (e(key), size, size)
    words = [w for w in re.split(r"[\s\-_.,&/]+", company or "") if w and w[0].isalnum()]
    initials = "".join(w[0] for w in words[:2]).upper() or "?"
    return '<span class="mark" aria-hidden="true">%s</span>' % e(initials)


def mode_picker(r):
    """A posting's work mode: where the value comes from, and buttons to set it by hand (remembered)."""
    wm = r.get("work_mode") or "unknown"
    src = r.get("mode_src") or ""
    qid = e(urllib.parse.quote(r["id"], safe=""))
    opts = "".join('<button class="btn%s" name="work_mode" value="%s" aria-pressed="%s">%s</button>' % (
        " on" if k == wm else "", k, "true" if k == wm else "false", wm_html(k)) for k in ("remote", "hybrid", "onsite"))
    why = mode_why(r)
    if wm == "unknown" and src != "manual":
        short = unknown_reason(r)[0]
        why = "%s. %s" % (short[:1].upper() + short[1:], why)
    return (_('<form class="wm-pick" method="post" action="/job/%s"><p class="muted">%s</p><div class="wm-menu">%s'
            '<button class="btn" name="work_mode" value="auto" title="A jobwatch döntse el újra">%s Automatikus</button>'
            '</div></form>')) % (qid, e(why), opts, ic("autorenew"))


def mode_quick(r):
    """For a posting whose work mode is still unknown: one-click buttons to set it by hand (remembered)."""
    if (r.get("work_mode") or "unknown") != "unknown" or r.get("mode_src") == "manual":
        return ""
    return (_('<form class="wm-quick bar" method="post" action="/job/%s"><span class="muted">Munkarend megadása:</span>%s</form>') % (
        e(urllib.parse.quote(r["id"], safe="")), "".join(
            '<button class="btn" name="work_mode" value="%s">%s</button>' % (k, wm_html(k))
            for k in ("remote", "hybrid", "onsite"))))


def md_inline(s):
    s = e(s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return s


def md_html(text):
    """A small, safe renderer for the research briefing: headings, bullet lists, paragraphs, bold and links."""
    out, in_list = [], False
    for line in (text or "").splitlines():
        t = line.strip()
        bullet = re.match(r"(?:[-*•]|\d+[.)])\s+(.*)", t)
        if bullet:
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>%s</li>" % md_inline(bullet.group(1)))
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if not t:
            continue
        if t.startswith("#"):
            out.append("<h3>%s</h3>" % md_inline(t.lstrip("#").strip()))
        else:
            out.append("<p>%s</p>" % md_inline(t))
    if in_list:
        out.append("</ul>")
    return "".join(out)


def refresh_menu(extra="", label="Frissítés"):
    """The page header's menu. "Refresh all" fetches every source; the ticked ones can be refreshed on their own.
    One form: "Refresh all" sends no "selected", so the ticks do not matter for it. extra: the page's own actions."""
    try:
        with config_store.lock:
            on = config_store.load().get("sources") or {}
    except Exception:
        on = {}
    label = _(label)
    boxes = "".join('<label class="check"><input type="checkbox" class="checkbox" name="run_%s"> %s</label>' % (
        k, e(_(SOURCES_INFO[k][0]))) for k in FETCHED_SOURCES if on.get(k))
    selected = (_('<details class="fold"><summary>Kiválasztott források</summary><div class="rf-list">%s</div>'
                '<button class="btn" name="selected" value="1">Kijelöltek frissítése</button></details>') % boxes) if boxes else ""
    return (_('<details class="pop"><summary class="btn">%s %s ▾</summary><div class="pop-body">%s'
            '<form method="post" action="/run" class="rf-wrap"><button class="btn">%s Összes forrás frissítése</button>%s</form>'
            '<a class="btn btn-link" href="/sources">Források és állapotuk</a></div></details>')) % (
        ic("refresh"), label, extra, ic("refresh"), selected)


_ASSET_VERSIONS = {}


def asset_url(path):
    """The address of a static file with its checksum (?v=…), so browsers keep it but a changed one loads at once."""
    if path not in _ASSET_VERSIONS:
        try:
            with open(os.path.join(STATIC_DIR, path), "rb") as fh:
                digest = hashlib.md5(fh.read()).hexdigest()[:10]
            if path.endswith(".css"):   # the stylesheet names the icon font: its version follows the font's too
                digest += font_version()[:4]
        except OSError:
            digest = "0"
        _ASSET_VERSIONS[path] = digest
    return "/static/%s?v=%s" % (path, _ASSET_VERSIONS[path])


def script(name):
    """A page script from static/js."""
    return '<script src="%s"></script>' % asset_url("js/%s.js" % name)


def search_box(items, group="", placeholder="Keresés", fields=""):
    """A quick search that hides the non-matching items of the page as you type (static/js/search.js)."""
    placeholder = _(placeholder)
    return (_('<div class="pg-search js-only"><input class="input" type="search" data-search="%s" data-group="%s" data-fields="%s" '
            'placeholder="%s" aria-label="%s" autocomplete="off"><p id="search_none" class="muted" role="status" hidden>'
            'Nincs találat.</p></div>')) % (e(items), e(group), e(fields), e(placeholder), e(placeholder))


# Before the stylesheet: the remembered theme (or the system's on the first visit), so the page never flashes.
THEME_INIT = """<script>(function(){var t,r=document.documentElement;try{t=localStorage.getItem("jw-theme")}catch(x){}
if(t!=="light"&&t!=="dark")t=window.matchMedia&&matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";
r.dataset.theme=t;r.style.colorScheme=t;r.classList.replace("no-js","js")})()</script>"""

NAV = (("Munka", (("/", "Állások"), ("/docs", "Dokumentumok"), ("/outreach", "Kapcsolatok"), ("/interviews", "Interjúk"))),
       ("Fiók és rendszer", (("/profile", "Önéletrajzom"), ("/sources", "Források"), ("/settings", "Beállítások"),
                             ("/log", "Napló"))))
ACCOUNT_SLOT = "<!--jw-account-->"   # the multi-user gateway puts its "Fiók" menu item here


def active_item(path):
    if path.startswith("/cv/"):
        return "/docs"
    if path.startswith("/job/"):
        return "/"
    for _group, items in NAV:
        for href, _label in items:
            if href != "/" and (path == href or path.startswith(href + "/")):
                return href
    return "/" if path == "/" else ""


def language_switch():
    return '<div class="theme-switch js-only" role="group" aria-label="Language / Nyelv">%s</div>' % "".join(
        '<button type="button" data-lang-set="%s" lang="%s" aria-pressed="%s">%s</button>' % (
            code, code, "true" if code == language() else "false", name) for code, name in (("hu", "Magyar"), ("en", "English")))


def rail_html():
    cur = active_item(getattr(REQ, "path", "/"))
    groups = "".join('<span class="rail-group">%s</span>%s' % (_(group), "".join(
        '<a href="%s"%s>%s</a>' % (h, ' aria-current="page"' if h == cur else "", _(l)) for h, l in items))
        for group, items in NAV)
    return (_('<header class="rail"><a class="brand" href="/"><span aria-hidden="true">◈</span> jobwatch</a>'
            '<button type="button" class="rail-menu js-only" aria-expanded="false" aria-controls="rail_drawer">Menü</button>'
            '<div class="rail-drawer" id="rail_drawer"><nav class="rail-nav" aria-label="Fő navigáció">%s%s</nav>'
            '<div class="theme-switch js-only" role="group" aria-label="Téma">'
            '<button type="button" data-theme-set="light">☀ Világos</button>'
            '<button type="button" data-theme-set="dark">☾ Sötét</button></div>%s</div></header>')) % (groups, ACCOUNT_SLOT, language_switch())


def page_tuning():
    """The values from tuning.ini the page scripts read."""
    return 'data-search-delay="%d" data-toast="%d" data-scroll-boost="%s" data-scroll-friction="%s"' % (
        tuning.delay_ms, tuning.toast_seconds * 1000, tuning.scroll_boost, tuning.scroll_friction)


def i18n_script():
    """The English texts of the page scripts (T() in app.js)."""
    if language() != "en":
        return ""
    return "<script>window.JW_I18N=%s</script>" % json.dumps({k: EN[k] for k in JS_KEYS}, ensure_ascii=False).replace("</", "<\\/")


def page(title, body, flash="", refresh=0, heading=None, lead="", actions="", menu=None):
    """refresh: seconds between background updates of the page's [data-live] parts (0: none); see live.js.
    heading: the visible page title (None: title; "": the body brings its own). menu: the header menu (None: refresh)."""
    running = _('<span class="tag warn" role="status">%s frissítés folyamatban…</span>') % ic("hourglass_top") if STATE["running"] else ""
    heading = title if heading is None else heading
    head = ('<div class="pagehead">%s<div class="pagehead-actions"><span id="jw_running" data-live>%s</span>%s%s</div>%s</div>') % (
        "<h1>%s</h1>" % e(heading) if heading else "", running, actions, refresh_menu() if menu is None else menu,
        '<p class="lead">%s</p>' % lead if lead else "")
    return (_("""<!doctype html><html lang="%s" class="no-js"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
%s
<title>%s · jobwatch</title>
<link rel="icon" href="/favicon.ico" sizes="any"><link rel="icon" type="image/svg+xml" href="/favicon.svg"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#17352f">
<link href="%s" rel="stylesheet"><link rel="stylesheet" href="%s">%s</head><body data-poll="%d" %s><a class="skip" href="#main">Ugrás a tartalomra</a>
<div class="app">%s<main id="main">%s%s%s</main></div>%s%s%s</body></html>""")
            % (language(), THEME_INIT, e(title), asset_url("css/daisyui.css"), asset_url("css/app.css"), i18n_script() + script("app"), refresh, page_tuning(), rail_html(), head,
               '<div class="flash" role="status">%s</div>' % e(flash) if flash else "", body, _(COMMON_DIALOGS), script("live"), script("search")))


CLEAR_DIALOG = """<dialog id="clear_dlg" class="modal" aria-labelledby="clear_h"><form method="post" action="/reset-jobs" class="modal-box">
<h2 id="clear_h">Gyorsítótár ürítése?</h2>
<p>Törlődik minden eddig talált hirdetés, a források állapota és a már elolvasott értesítő e-mailek listája.</p>
<p class="muted">Megmarad: a beállítások, az önéletrajzprofil, a dokumentumok és a megkeresések; amelyik állásra készült
önéletrajz, az „Jelentkeztem” állapotban a listán marad.</p>
<label class="check"><input type="checkbox" class="checkbox" name="refetch" value="1" checked> Új keresés azonnal</label>
<div class="bar"><button type="button" class="btn" data-close autofocus>Mégse</button>
<button class="btn btn-danger" name="reset" value="1">Gyorsítótár ürítése</button></div></form>
<form method="dialog" class="modal-backdrop"><button aria-label="Bezárás" tabindex="-1"></button></form></dialog>"""

COMMON_DIALOGS = CLEAR_DIALOG + """<dialog id="confirm_dlg" class="modal" aria-labelledby="confirm_h"><div class="modal-box">
<h2 id="confirm_h">Megerősítés</h2><p id="confirm_text"></p><div class="summary" id="confirm_summary" hidden></div>
<div class="bar"><button type="button" class="btn" data-close autofocus>Mégse</button>
<button type="button" class="btn btn-primary" id="confirm_ok">Rendben</button></div></div>
<form method="dialog" class="modal-backdrop"><button aria-label="Bezárás" tabindex="-1"></button></form></dialog>
<div id="jw_toast" role="status" hidden></div>"""


def with_msg(path, msg):
    """path (a local URL) with ?msg= set to msg."""
    u = urllib.parse.urlparse(path if path.startswith("/") and not path.startswith("//") else "/")
    q = [(k, v) for k, v in urllib.parse.parse_qsl(u.query) if k != "msg"] + [("msg", msg)]
    return u.path + "?" + urllib.parse.urlencode(q)


def progress_html():
    """Live status bar: per-source progress of a refresh and the background description fetch."""
    prog = STATE.get("progress")
    enr = STATE.get("enrich")
    parts = []
    if prog:
        pct = int(100 * prog["done"] / prog["total"]) if prog["total"] else 100
        icons = {"fetching": ic("hourglass_top"), "done": ic("check_circle"), "error": ic("error")}
        words = {"fetching": _("lekérés"), "done": _("kész"), "error": _("hiba")}
        rows = ""
        for n, s in prog["sources"].items():
            first, _sep, rest = str(s).partition(" ")
            rows += '<span class="tag plain">%s %s: %s %s</span>' % (
                icons.get(first, "•"), e(_(SOURCES_INFO.get(n, (n,))[0])), e(words.get(first, first)), e(rest))
        parts.append(_('<div class="notice" role="status"><b>Források frissítése: %d / %d kész</b>'
                     '<progress class="progress progress-primary w-full" value="%d" max="100" style="width:100%%"></progress>'
                     '<div class="tags">%s</div></div>') % (prog["done"], prog["total"], pct, rows))
    if enr and enr.get("total"):
        parts.append(_('<div class="notice">LinkedIn-leírások: %d / %d letöltve a háttérben '
                     '(a munkarend és a pont az érkezésükkor frissül).</div>') % (enr.get("done", 0), enr["total"]))
    return '<div id="jw_progress" data-live>%s</div>' % "".join(parts)


def ui_field(name, label, value="", kind="text", help_="", extra="", wide=False):
    """A labelled input for the form grid."""
    return ('<div class="field%s"><label for="%s">%s</label><input class="input" id="%s" name="%s" type="%s" value="%s"%s>%s</div>') % (
        " wide" if wide else "", name, label, name, name, kind, e(value), extra,
        ('<span class="help">%s</span>' % help_) if help_ else "")


def ui_toggle(name, label, on, help_=""):
    return ('<div class="wide"><label class="check"><input type="checkbox" class="toggle toggle-primary" name="%s"%s> %s</label>%s</div>'
            % (name, " checked" if on else "", label, ('<span class="help">%s</span>' % help_) if help_ else ""))


def ui_sec(anchor, title, desc, inner, foot=""):
    return ('<section class="ui-section" id="%s" aria-labelledby="%s-h"><header><h2 id="%s-h">%s</h2>%s</header>'
            '<div class="ui-body">%s</div>%s</section>') % (
        anchor, anchor, anchor, title, ('<p class="ui-desc">%s</p>' % desc) if desc else "", inner,
        ('<div class="ui-foot">%s</div>' % foot) if foot else "")
