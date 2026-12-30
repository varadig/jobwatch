"""The Jobs page and a posting's detail view."""
import re
import threading
import time
import urllib.parse
from datetime import datetime, timezone

from jobwatch.i18n import _
from jobwatch.config import config_store
from jobwatch.db import database
from jobwatch.models import SOURCES_INFO, STATUS_LABEL, WORK_MODES
from jobwatch.repositories.jobs import JobRepository
from jobwatch.services.logos import logo_files
from jobwatch.services.postings import clean_posting_html
from jobwatch.services.refresh import refresher
from jobwatch.services.state import STATE
from jobwatch.tuning import tuning
from jobwatch.util.text import e
from jobwatch.util.timeutil import bucket_of, days_ago, fmt_dt, parse_dt, rel_day
from jobwatch.web.components import ic, logo_html, mode_picker, mode_quick, page, progress_html, refresh_menu, script
from jobwatch.web.views.log import history_html


_HIT_POINTS = re.compile(r"\(([+-]?\d+)\)$")

PAGE_SIZE = tuning.jobs_shown
ACTIVE = ("new", "seen", "saved")
STATES = (("active", "Aktív"), ("new", "Új"), ("saved", "Mentett"), ("applied", "Jelentkeztem"), ("hidden", "Rejtett"),
          ("all", "Összes"))
WORK_FILTERS = (("all", "Minden munkarend"), ("remote", "Távmunka"), ("remote_unknown", "Távmunka + ismeretlen"),
                ("remote_hybrid", "Távmunka + hibrid"), ("hybrid", "Hibrid"), ("onsite", "Iroda"))
WORK_SQL = {"remote": ["remote"], "remote_unknown": ["remote", "unknown"], "remote_hybrid": ["remote", "hybrid"],
            "hybrid": ["hybrid"], "onsite": ["onsite"]}
SORTS = (("posted", "Legfrissebb"), ("score", "Legtöbb pont"), ("seen", "Begyűjtés"))
AGES = (("all", "Bármikor"), ("0", "Ma"), ("1", "24 órán belül"), ("3", "3 nap"), ("7", "7 nap"), ("30", "30 nap"))


def why_chips(matched):
    """The terms that gave a posting its score, as chips (red: takes points off)."""
    hits = [h.strip() for h in (matched or "").split(", ") if h.strip()]
    if not hits:
        return _('<div class="why-hits"><span class="hit none">Nincs egyező kifejezés a pontozási címkéid közül</span></div>')
    out = []
    for h in hits:
        if h.startswith("◆"):
            out.append(_('<span class="hit preset" title="Ez a keresési profil adta a pontot">%s%s</span>') % (ic("tune"), e(h[1:])))
            continue
        loc = h.startswith("📍")
        if loc:
            h = h[1:]
        m = _HIT_POINTS.search(h)
        pts = m.group(1) if m else ""
        term = h[:m.start()] if m else h
        neg = pts.startswith("-")
        tip = _("Helyszín") if loc else (_("A címben szereplő, kevésbé kívánt kifejezés") if neg else _("A címben vagy a leírásban szerepel"))
        out.append('<span class="hit %s" title="%s">%s%s%s</span>' % (
            "neg" if neg else "pos", e(tip), ic("location_on") if loc else "", e(term),
            ('<b class="pts">%s</b>' % e(pts if pts[:1] in "+-" else "+" + pts)) if pts else ""))
    return _('<div class="why-hits" aria-label="A pontszám okai">%s</div>') % "".join(out)


def pts_html(score, notify_min):
    return _('<span class="pts%s">%d pont</span>') % ("" if score >= notify_min else " low", score)


def date_line(r):
    if r["_posted_known"]:
        return _("Közzétéve: %s") % rel_day(r["_pdays"])
    return _("Begyűjtve: %s") % rel_day(r["_sdays"])


def job_row(r, cfg, logos, has_cv):
    qid = e(urllib.parse.quote(r["id"], safe=""))
    loc = (r["location"] or "").strip()
    where = [e(r["company"] or "?")]
    if loc and loc.lower() not in ("remote", "(remote)", "anywhere"):
        where.append(e(loc[:60]))
    where.append(e(_(WORK_MODES.get(r.get("work_mode") or "unknown", ""))))
    state = [e(_(STATUS_LABEL.get(r["status"], r["status"]))), e(date_line(r))]
    if r["id"] in has_cv:
        state.append(_("van dokumentum"))
    closed = _(' <span class="tag bad">%s valószínűleg lezárt</span>') % ic("event_busy") if r["_closed"] else ""
    return ('<article class="job st-%s%s" data-href="/job/%s">%s<div class="grow"><a class="jt" href="/job/%s">%s</a>'
            '<div class="sub">%s</div><div class="sub">%s%s</div></div>%s</article>') % (
        e(r["status"]), " stale" if r["_closed"] or r["_pdays"] > tuning.old_days else "", qid, logo_html(r["company"], logos), qid, e(r["title"]), " · ".join(where), " · ".join(state), closed,
        pts_html(r["score"], cfg["notify_min_score"]))


def jobs_page(q):
    with config_store.lock:
        cfg = config_store.load()
    # first load of an empty instance: start the first refresh now instead of showing nothing
    with database.connect() as con:
        empty = con.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
    if empty and not STATE["running"] and not STATE.get("progress"):
        threading.Thread(target=refresher.run, kwargs={"force": True}, daemon=True).start()
        time.sleep(0.3)
    status = q.get("status", "active")
    if status not in dict(STATES) and status != "seen":
        status = "active"
    # several sources: ?source=a,b (links) or src_a=on (the filter form)
    srcs = sorted({s for s in q.get("source", "").split(",") if s in SOURCES_INFO}
                  | {k[4:] for k in q if k.startswith("src_") and k[4:] in SOURCES_INFO})
    try:
        mn = int(q.get("min", cfg["min_score"]))
    except ValueError:
        mn = cfg["min_score"]
    text = q.get("q", "").strip()
    default_work = cfg.get("default_work_filter", "remote_unknown")
    wf = q.get("work", default_work)
    sort = q.get("sort", "posted")
    age = q.get("age", "all")
    sql, args = "SELECT * FROM jobs WHERE score>=? AND dup_of IS NULL", [mn]
    wf_sql = WORK_SQL.get(wf)
    if wf_sql:
        sql += " AND COALESCE(work_mode,'unknown') IN (%s)" % ",".join("?" * len(wf_sql))
        args += wf_sql
    if srcs:
        sql += " AND source IN (%s)" % ",".join("?" * len(srcs))
        args += srcs
    if text:
        sql += " AND (title LIKE ? OR company LIKE ? OR location LIKE ?)"
        args += ["%" + text + "%"] * 3
    with database.connect() as con:
        rows = [dict(r) for r in con.execute(sql, args).fetchall()]
        last_ok = {r["source"]: r["last_ok"] for r in con.execute("SELECT source, last_ok FROM source_state")}
        present = {r["source"] for r in con.execute("SELECT DISTINCT source FROM jobs")}
        has_cv = {r["job_id"] for r in con.execute("SELECT job_id FROM cvs WHERE status='done'")}
        new_total = con.execute("SELECT count(*) FROM jobs WHERE status='new'").fetchone()[0]
        any_job = con.execute("SELECT 1 FROM jobs LIMIT 1").fetchone()

    # dates: posted (if the source does not give it, the collection day), collected
    for r in rows:
        seen = parse_dt(r["first_seen"]) or datetime.now(timezone.utc)
        pd = parse_dt(r["posted"])
        r["_posted_known"] = pd is not None
        r["_posted"] = pd or seen
        r["_seen"] = seen
        r["_pdays"] = days_ago(r["_posted"])
        r["_sdays"] = days_ago(seen)
        # for a source that returns the full list (studios): if it is missing from the last successful fetch -> closed
        lo = last_ok.get(r["source"])
        r["_closed"] = r["source"] == "studios" and bool(lo) and (r["last_seen"] or "") < lo
    key_days = "_sdays" if sort == "seen" else "_pdays"
    if age != "all":
        try:
            lim = int(age)
            rows = [r for r in rows if r[key_days] <= lim]
        except ValueError:
            pass
    # every state's count is what its tab would show: the same filters, applied before the state and the page cut
    counts = {k: 0 for k, _ in STATES}
    for r in rows:
        counts["all"] += 1
        if r["status"] in ACTIVE:
            counts["active"] += 1
        if r["status"] in counts and r["status"] != "all":
            counts[r["status"]] += 1
    if status == "active":
        rows = [r for r in rows if r["status"] in ACTIVE]
    elif status != "all":
        rows = [r for r in rows if r["status"] == status]
    rows.sort(key=lambda r: r["id"])   # a stable second key, so pages do not overlap
    if sort == "seen":
        rows.sort(key=lambda r: (r["_seen"], r["score"]), reverse=True)
    elif sort == "score":
        rows.sort(key=lambda r: (r["score"], r["_posted"]), reverse=True)
    else:
        rows.sort(key=lambda r: (r["_posted"], r["score"]), reverse=True)
    total = len(rows)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    try:
        pno = max(1, min(pages, int(q.get("p", "1"))))
    except ValueError:
        pno = 1
    rows = rows[(pno - 1) * PAGE_SIZE:pno * PAGE_SIZE]

    src = ",".join(srcs)
    base_q = {"status": status, "source": src, "work": wf, "sort": sort, "age": age, "min": str(mn), "q": text}

    def link(**chg):
        d = dict(base_q, **chg)
        return "/?" + urllib.parse.urlencode({k: v for k, v in d.items() if v not in ("", None)})

    opts = lambda cur, items: "".join('<option value="%s"%s>%s</option>' % (
        e(v), " selected" if v == cur else "", e(_(l))) for v, l in items)
    tabs = "".join('<a href="%s"%s>%s <b>%d</b></a>' % (
        e(link(status=k)), ' aria-current="true"' if k == status else "", _(l), counts[k]) for k, l in STATES)
    state_opts = opts(status, [(k, _("%s · %d találat") % (_(l), counts[k])) for k, l in STATES])
    states = (_('<div id="jw_states"><nav class="seg states" aria-label="Állapot">%s</nav>'
              '<div class="states-select"><select class="select js-only" data-state-select aria-label="Állapot">%s</select>'
              '<nav class="seg no-js-only" aria-label="Állapot">%s</nav></div></div>')) % (tabs, state_opts, tabs)

    src_boxes = "".join('<label class="check"><input type="checkbox" class="checkbox" name="src_%s"%s> %s</label>' % (
        k, " checked" if k in srcs else "", e(_(v[0]))) for k, v in SOURCES_INFO.items() if k in present or k in srcs)
    hidden = '<input type="hidden" name="status" value="%s">' % e(status)
    more = (_('<details class="pop filter-pop"><summary class="btn">%s <span class="filter-label">Szűrők</span></summary><div class="pop-body">'
            '<fieldset><legend><b>Források</b></legend><div class="checks">%s</div></fieldset>'
            '<div class="field"><label for="age">Időszak</label><select class="select" id="age" name="age">%s</select>'
            '<span class="help">A napok száma a közzétételtől számít; ha a forrás nem adja meg, a begyűjtés napjától.</span></div>'
            '<div class="bar"><a class="btn" href="%s">Ma begyűjtött</a><a class="btn" href="%s">Frissen közzétett (≤ %d nap)</a></div>'
            '<div class="field"><label for="min">Minimum pont</label><input class="input" type="number" id="min" name="min" value="%d"></div>'
            '<button class="btn btn-primary">Szűrők alkalmazása</button></div></details>')) % (
        ic("tune"), src_boxes or _('<span class="muted">Még nincs forrásadat.</span>'), opts(age, AGES),
        e(link(age="0", sort="seen", status="active")), e(link(age=str(tuning.fresh_days), sort="posted", status="active")),
        tuning.fresh_days, mn)
    toolbar = (_('<form method="get" action="/" class="toolbar" id="jw_filter">%s'
               '<input class="input" type="search" name="q" value="%s" placeholder="Pozíció, cég vagy helyszín" aria-label="Keresés">'
               '<select class="select" name="work" aria-label="Munkarend" data-autosubmit>%s</select>'
               '<select class="select" name="sort" aria-label="Rendezés" data-autosubmit>%s</select>'
               '<button class="btn btn-primary">Keresés</button>%s</form>')) % (
        hidden, e(text), opts(wf, WORK_FILTERS), opts(sort, SORTS), more)

    active = []   # the limits in force, each removable on its own
    if text:
        active.append(("„%s”" % text, link(q="")))
    if wf != "all":
        active.append((_(dict(WORK_FILTERS).get(wf, wf)), link(work="all")))
    for s in srcs:
        active.append((_(SOURCES_INFO[s][0]), link(source=",".join(x for x in srcs if x != s))))
    if age != "all":
        active.append((_(dict(AGES)[age]) if age in dict(AGES) else age + _(" nap"), link(age="all")))
    if mn != 0:
        active.append((_("legalább %d pont") % mn, link(min="0")))
    changed = bool(text or srcs or age != "all" or mn != cfg["min_score"] or wf != default_work or sort != "posted"
                   or status != "active")
    found = (_("%d megjelenítve · %d találat") % (len(rows), total)) if total > len(rows) else _("%d találat") % total
    count = '<div id="jw_count" class="countline"><span class="muted" role="status">%s</span>%s%s%s</div>' % (
        found, "".join(_('<a class="btn" href="%s" aria-label="Szűrő törlése: %s">%s ×</a>') % (e(u), e(l), e(l)) for l, u in active),
        _('<a class="btn btn-link" href="/?reset=1">Alaphelyzet</a>') if changed else "",
        _('<a class="btn btn-link" href="%s">Teljes kínálat</a>') % e(link(status="all", work="all", age="all", q="", source="", min="-999")))

    logos = logo_files()
    cards, cur_bucket = [], None
    for r in rows:
        if sort != "score":
            bk = bucket_of(r[key_days])
            if bk != cur_bucket:
                cards.append('<div class="bucket">%s</div>' % e(bk))
                cur_bucket = bk
        cards.append(job_row(r, cfg, logos, has_cv))
    if not any_job:
        cards.append(_('<div class="empty"><p>Még nincs hirdetés. Állítsd be a forrásokat, majd indítsd az első frissítést.</p>'
                     '<div class="bar" style="justify-content:center"><a class="btn" href="/settings#search">Források beállítása</a>'
                     '<form method="post" action="/run"><button class="btn btn-primary">Első frissítés</button></form></div></div>'))
    elif not cards:
        cards.append(_('<div class="empty"><p>Nincs a szűrésnek megfelelő hirdetés.</p>'
                     '<a class="btn" href="/?status=all&amp;work=all&amp;min=-999">Szűrők törlése</a></div>'))
    pager = ""
    if pages > 1:
        pager = _('<nav class="pager" aria-label="Lapozás">%s<span class="muted">%d / %d. oldal</span>%s</nav>') % (
            _('<a class="btn" href="%s">← Előző</a>') % e(link(p=pno - 1)) if pno > 1 else "<span></span>", pno, pages,
            _('<a class="btn" href="%s">Következő →</a>') % e(link(p=pno + 1)) if pno < pages else "<span></span>")
    busy = bool(STATE.get("progress") or STATE.get("enrich") or STATE["running"])
    actions = (_('<form method="post" action="/add-job" class="field"><label for="add_url">Hirdetés hozzáadása hivatkozással</label>'
               '<input class="input" type="url" id="add_url" name="url" required placeholder="https://…">'
               '<button class="btn btn-primary" style="margin-top:8px">Hozzáadás</button></form>'
               '<form method="post" action="/mark-all-seen" data-confirm="Minden új hirdetés olvasottnak jelölése (%d db)? '
               'A szűrésen kívüli állásokra is vonatkozik." data-ok="Megjelölés">'
               '<button class="btn">Összes új megjelölése olvasottként</button></form><hr>')) % new_total
    body = (_('%s<div class="tools">%s%s%s</div><div class="jobs-deck" id="jobs_deck">'
            '<section class="job-list" aria-label="Állások"><div id="job_list">%s</div>%s</section>'
            '<article class="panel job-detail" id="job_detail" aria-live="off" hidden></article></div>'
            '<div id="jw_live" class="sr-only" aria-live="polite"></div>%s%s')) % (
        progress_html(), states, toolbar, count, "".join(cards), pager, script("posting-preview"), script("jobs"))
    return page(_("Állások"), body, q.get("msg", ""), refresh=tuning.busy_refresh_seconds if busy else tuning.refresh_seconds, menu=refresh_menu(actions, _("Műveletek")))


def job_detail_html(jid, back="/", modal=False, mark=True):
    """(title, HTML) of one posting in detail: its data, your status and documents, and the full posting text.
    modal: the content of the detail panel on the Jobs page. mark: opening it marks a new posting seen (a preview
    that the list shows on its own does not)."""
    with database.connect() as con:
        r = con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if r and r["status"] == "new" and mark:
            JobRepository(con).set_status(jid, "seen", by="opened the details")   # opened: seen (remembered)
            r = con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        has_cv = bool(r and con.execute("SELECT 1 FROM cvs WHERE job_id=? AND status='done'", (jid,)).fetchone())
    close = _('<button type="button" class="btn back" data-back>← Lista</button>') if modal else ""
    if not r:
        return None, _('<div class="jd">%s<p class="empty">Ez a hirdetés már nincs a listában.</p>%s</div>') % (
            close, "" if modal else _('<a class="btn" href="/">Állások</a>'))
    r = dict(r)
    with config_store.lock:
        cfg = config_store.load()
    qid = e(urllib.parse.quote(jid, safe=""))
    sc = r["score"] or 0
    status = r["status"]
    nxt = '<input type="hidden" name="next" value="%s">' % e(back)

    def act(value, label, on_label, primary=False):
        current = status == value
        return '<button class="btn%s" name="status" value="%s" aria-pressed="%s">%s</button>' % (
            " btn-primary" if primary else "", "seen" if current else value, "true" if current else "false",
            on_label if current else label)

    acts = ('<form method="post" action="/job/%s" class="jd-status">%s%s%s%s</form>') % (
        qid, nxt, act("saved", ic("star") + _(" Mentés"), _("Mentés törlése"), True),
        act("applied", ic("check_circle") + _(" Jelentkeztem"), _("Vissza az aktívakhoz")),
        act("hidden", ic("visibility_off") + _(" Elrejtés"), _("Vissza az aktívakhoz")))
    posted = parse_dt(r["posted"])
    also = ", ".join(_(SOURCES_INFO.get(x, (x,))[0]) for x in (r.get("also_sources") or "").split(",") if x)
    source = _(SOURCES_INFO.get(r["source"], (r["source"],))[0])
    facts = "".join("<li>%s</li>" % x for x in (
        _("Közzétéve: %s") % e(posted.astimezone().strftime("%Y-%m-%d")) if posted else _("A közzététel dátuma ismeretlen"),
        _("Begyűjtve: %s") % e(fmt_dt(r["first_seen"])),
        _("Forrás: %s") % e(source), _("Itt is megjelent: %s") % e(also) if also else "") if x)
    marks = "".join('<button class="btn" name="status" value="%s">%s</button>' % (v, l)
                    for v, l in (("seen", _("Megnézettnek jelölés")), ("new", _("Újnak jelölés"))) if v != status)
    text = r["desc_html"] or clean_posting_html(r["description"] or "")
    loading = not r["desc_html"]
    heading = "h2" if modal else "h1"
    body = (_('<div class="jd" data-job="/job/%s" data-status="%s">%s'
            '<div><p class="muted">%s · %s</p><%s id="jd-title" tabindex="-1">%s</%s>'
            '<p class="muted">%s · %s · %s</p></div>'
            '<div class="jd-acts">%s<a class="btn" href="/open/%s" target="_blank" rel="noopener noreferrer">Eredeti hirdetés %s</a></div>'
            '<div class="notice"><b>Miért %d pont?</b>%s</div>'
            '<section aria-labelledby="jd-post-h"><h3 id="jd-post-h">A hirdetés</h3><p class="muted" id="jd-src">%s</p>'
            '<div class="jd-text" id="jd-text"%s>%s</div></section>'
            '<div class="jd-acts"><a class="btn" href="/cv/%s">%s</a><a class="btn" href="/interviews?job=%s#add">%s Interjú hozzáadása</a></div>'
            '%s<details class="fold"%s><summary>Munkarend</summary>%s</details>'
            '<details class="fold"><summary>Hirdetés adatai</summary><ul class="plain-list">%s</ul>'
            '<form method="post" action="/job/%s" class="bar">%s%s</form></details>%s%s</div>')) % (
        qid, e(status), close,
        e(r["company"] or "?"), e(_(STATUS_LABEL.get(status, status))), heading, e(r["title"]), heading,
        e(r["location"][:80] if r["location"] else _("Helyszín nincs megadva")),
        e(_(WORK_MODES.get(r.get("work_mode") or "unknown", ""))), e(source),
        acts, qid, ic("open_in_new"), sc, why_chips(r["matched"]),
        _("A teljes hirdetés betöltése az oldaláról…") if loading else _("A hirdetés saját oldaláról."),
        ' data-preview="/job/%s/preview"' % qid if loading else "",
        text or _('<p class="muted">Ehhez a hirdetéshez még nincs tárolt szöveg.</p>'),
        qid, _("Dokumentumok →") if has_cv else _("Önéletrajz készítése →"), qid, ic("event"),
        mode_quick(r), "", mode_picker(r),
        facts, qid, nxt, marks,
        history_html(jid, r["dupkey"]),
        "" if modal else _('<a class="btn" href="%s">%s Vissza a listához</a>') % (e(back), ic("arrow_back")))
    return r["title"], body


def job_page(jid, back="/", flash=""):
    """The posting's own page (opened in a new tab, or from a link)."""
    title, body = job_detail_html(jid, back)
    return page((title or _("Nincs ilyen hirdetés"))[:60], '<div class="panel">%s</div>' % body + script("posting-preview")
                + "<script>jdLoadPreview(document)</script>", flash, heading="")
