"""The Log page: the activity log, filtered; and the history of one posting (shown in its detail view)."""
import json
import urllib.parse
from datetime import datetime

from jobwatch.i18n import _
from jobwatch.db import database
from jobwatch.repositories.events import KINDS, EventRepository
from jobwatch.tuning import tuning
from jobwatch.util.text import e
from jobwatch.web.components import ic, page

PAGE = tuning.log_page
DAYS = (("1", "24 óra"), ("7", "7 nap"), ("30", "30 nap"), (str(tuning.log_retention_days), "Minden megőrzött (%d nap)" % tuning.log_retention_days))
LEVEL_TAG = {"warn": ("Figyelmeztetés", " warn"), "error": ("Hiba", " bad")}
KIND_HU = {
    "status": ("Státusz", "Te (vagy egy művelet) módosítottad egy hirdetés állapotát: rejtett, mentett, jelentkezett, megnézett, új"),
    "mark_forgot": ("Döntés törölve", "Egy hirdetésről megjegyzett döntést elfelejtettünk (visszaállt újra / megnézettre)"),
    "job_new": ("Új hirdetés", "Egy hirdetés először került a listára"),
    "restored": ("Visszaállítva", "Egy hirdetés frissítés vagy gyorsítótár-ürítés után visszakapta a megjegyzett állapotát"),
    "possible_repeat": ("Lehetséges ismétlés", "Egy új hirdetés hasonlít egy elrejtettre, de nem volt eldönthető, hogy ugyanaz-e"),
    "duplicate": ("Duplikátum", "Egy hirdetést a listán lévőnek ismertünk fel (másik forrásból), és összevontuk"),
    "dedupe": ("Duplikátumok rejtése", "A listán lévő duplikátumokat elrejtettük a mögé, amelyikkel dolgoztál"),
    "source_run": ("Forráslekérés", "Egy forrás lekérése: hány hirdetés, hány új, hány kimaradt"),
    "refresh": ("Frissítés", "Egy frissítés befejeződött"),
    "refresh_waiting": ("Frissítés visszatartva", "A lekérés vár, amíg a módosított keresési beállításokat el nem mented"),
    "cache_cleared": ("Gyorsítótár ürítve", "A gyorsítótár ürítve (mi törlődött, mi maradt)"),
    "new_search": ("Új keresés", "A keresési beállítások változtak: a régi találatok törölve, új keresés indult"),
    "llm": ("AI-hívás", "Nyelvi modell hívása: melyik válaszolt, mennyi idő, hány token, hibák, tartalék"),
    "notify": ("Értesítés", "Push értesítés vagy e-mail ment ki (vagy nem sikerült)"),
    "interview": ("Interjú", "Interjú hozzáadva, postafiókban megtalálva, módosítva vagy emlékeztetve"),
    "post": ("Űrlapküldés", "Űrlap érkezett a kiszolgálóra (mit módosítottak az oldalakon)"),
    "error": ("Hiba", "Valami nem sikerült"),
}


def kind_label(k):
    return _(KIND_HU.get(k, (k, ""))[0])


def filters_of(q):
    """The query string's filters: kind, level, text, days, job."""
    days = q.get("days") if q.get("days") in {d for d, _label in DAYS} else "7"
    return {"kind": q.get("kind") if q.get("kind") in KINDS else "", "level": q.get("level") if q.get("level") in ("warn", "error", "info") else "",
            "text": (q.get("q") or "").strip()[:100], "days": int(days), "job_id": (q.get("job") or "").strip() or None}


def query_events(q, limit=PAGE, before=None):
    f = filters_of(q)
    with database.connect() as con:
        return EventRepository(con).query(kind=f["kind"] or None, level=f["level"] or None, text=f["text"] or None,
                                          job_id=f["job_id"], days=f["days"], before=before, limit=limit)


def stamp(ts):
    """A UTC time from the log as local date and time with seconds."""
    try:
        return datetime.fromisoformat(ts).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return ts or ""


def detail_html(ev):
    """The event's details, as readable text."""
    if not ev.get("detail"):
        return ""
    try:
        data = json.loads(ev["detail"])
    except ValueError:
        return "<pre>%s</pre>" % e(ev["detail"])
    return "<pre>%s</pre>" % e(json.dumps(data, ensure_ascii=False, indent=1))


def event_row(ev):
    label, cls = LEVEL_TAG.get(ev["level"], ("", ""))
    label = _(label)
    job = (_('<a class="btn" href="/job/%s">%s Hirdetés</a> ') % (e(urllib.parse.quote(ev["job_id"], safe="")), ic("open_in_new"))) \
        if ev.get("job_id") and ":" in ev["job_id"] else ""
    if ev.get("job_id"):
        job += _('<a class="btn" href="/log?job=%s&amp;days=%d">Csak ez az állás</a>') % (e(urllib.parse.quote(ev["job_id"], safe="")), tuning.log_retention_days)
    det = detail_html(ev)
    line = ('<span class="log-when">%s</span><span class="tag plain">%s</span>%s<span class="log-what">%s</span>') % (
        e(stamp(ev["ts"])), e(kind_label(ev["kind"])), '<span class="tag%s">%s</span>' % (cls, label) if label else "", e(ev["summary"]))
    if not det and not job:
        return '<div class="log-row"><div class="log-line">%s</div></div>' % line
    return '<details class="log-row"><summary class="log-line">%s</summary><div class="log-body">%s<div class="bar">%s</div></div></details>' % (
        line, det, job)


def log_page(q, flash=""):
    f = filters_of(q)
    before = int(q["before"]) if (q.get("before") or "").isdigit() else None
    rows = query_events(q, PAGE + 1, before)
    more = len(rows) > PAGE
    rows = rows[:PAGE]
    with database.connect() as con:
        counts = EventRepository(con).counts(f["days"])
    link = lambda **c: "/log?" + urllib.parse.urlencode({k: v for k, v in dict(
        {"kind": f["kind"], "level": f["level"], "q": f["text"], "days": f["days"], "job": f["job_id"] or ""}, **c).items() if v not in ("", None)})
    kind_opts = _('<option value="">Minden típus</option>') + "".join(
        '<option value="%s"%s>%s%s</option>' % (k, " selected" if k == f["kind"] else "", e(kind_label(k)),
                                                (" (%d)" % counts[k]) if k in counts else "") for k in KINDS)
    level_opts = "".join('<option value="%s"%s>%s</option>' % (v, " selected" if v == f["level"] else "", t) for v, t in (
        ("", _("Minden szint")), ("warn", _("Figyelmeztetések és hibák")), ("info", _("Információ"))))
    days_opts = "".join('<option value="%s"%s>%s</option>' % (d, " selected" if int(d) == f["days"] else "",
        _(t) if d != str(tuning.log_retention_days) else _("Minden megőrzött (%d nap)") % tuning.log_retention_days) for d, t in DAYS)
    explain = "".join("<li><b>%s</b>: %s</li>" % (e(kind_label(k)), e(_(KIND_HU.get(k, (k, v))[1]))) for k, v in KINDS.items())
    export = link().replace("/log?", "/log/export?")
    body = (_('<form method="get" action="/log" class="panel toolbar">'
            '<input class="input" type="search" name="q" value="%s" placeholder="Esemény vagy állás" aria-label="Keresés a naplóban">'
            '<select class="select" name="kind" aria-label="Típus">%s</select>'
            '<select class="select" name="level" aria-label="Szint">%s</select>'
            '<select class="select" name="days" aria-label="Időszak">%s</select>%s'
            '<button class="btn btn-primary">Szűrés</button><a class="btn btn-link" href="/log">Alaphelyzet</a>'
            '<a class="btn" href="%s">%s Export · JSONL</a></form>'
            '<section class="panel flush" style="margin-top:16px" aria-label="Események">%s%s</section>'
            '<details class="panel fold" style="margin-top:16px"><summary>Mit jelentenek az eseménytípusok?</summary>'
            '<ul class="plain-list">%s</ul></details>')) % (
        e(f["text"]), kind_opts, level_opts, days_opts,
        (_('<input type="hidden" name="job" value="%s"><span class="tag">Egy állásra szűrve</span>') % e(f["job_id"])) if f["job_id"] else "",
        e(export), ic("download"),
        "".join(event_row(r) for r in rows) or _('<p class="empty">Nincs a szűrésnek megfelelő esemény.</p>'),
        (_('<div class="pager"><a class="btn" href="%s">Korábbi események</a></div>') % e(link(before=rows[-1]["id"]))) if more else "",
        explain)
    return page(_("Napló"), body, flash, lead=_("Mit csinált a jobwatch és miért: minden állapotváltás, frissítés, AI-hívás és értesítés. "
                                          "%d napig őrizzük meg.") % tuning.log_retention_days)


def history_html(jid, ref, limit=40):
    """The history of a posting (and of its copies: same title and company), for its detail view."""
    with database.connect() as con:
        rows = EventRepository(con).query(job_id=jid, ref=ref, limit=limit)
    if not rows:
        return ""
    items = "".join('<li><span class="when">%s</span> <span class="tag%s">%s</span> %s</li>' % (
        e(stamp(r["ts"])), LEVEL_TAG.get(r["level"], ("", " plain"))[1], e(kind_label(r["kind"])), e(r["summary"])) for r in rows)
    return (_('<details class="fold"><summary>Előzmények · %d</summary><ul class="hist">%s</ul>'
            '<a class="btn btn-link" href="/log?job=%s&amp;days=%d">Megnyitás a naplóban</a></details>')) % (
        len(rows), items, e(urllib.parse.quote(jid, safe="")), tuning.log_retention_days)
