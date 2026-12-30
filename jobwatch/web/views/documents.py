"""The CV page of a posting, the Documents page and the CV profile page."""
import json
import os
import urllib.parse

from jobwatch.i18n import _
from jobwatch import cvgen
from jobwatch.config import config_store
from jobwatch.db import database
from jobwatch.env import DOCS_ROOT, OWN_CV_PATH
from jobwatch.llm import llm_for
from jobwatch.net import http
from jobwatch.services.documents import cv_paths, doc_names, load_profile, smb_path
from jobwatch.services.logos import logo_files
from jobwatch.util.text import e, safe_url, strip_tags
from jobwatch.util.timeutil import fmt_dt
from jobwatch.web.components import ic, logo_html, page, script, wm_html

DOC_NAME = {"cv": "Önéletrajz", "resume": "Rövid önéletrajz", "letter": "Kísérőlevél"}
STATE_TAG = {"done": ("Kész", ""), "running": ("Készül", " warn"), "error": ("Hiba", " bad"), "": ("Nincs dokumentum", " plain")}


def qq(s):
    return e(urllib.parse.quote(s, safe=""))


def has_ai():
    with config_store.lock:
        return bool(llm_for(config_store.load()))


def can_mail():
    with config_store.lock:
        m = config_store.load()["email"]
    return bool(m.get("username") and m.get("password"))


def state_tag(state):
    label, cls = STATE_TAG.get(state, STATE_TAG[""])
    return '<span class="tag%s">%s</span>' % (cls, _(label))


# ---- the list of everything that has documents (or is getting them)

def docs_index():
    """One entry per posting with documents on disk or a generation in the database, grouped by company."""
    with database.connect() as con:
        cvs = {r["job_id"]: dict(r) for r in con.execute(
            "SELECT c.job_id, c.status, c.sent_to, c.sent_at, j.title, j.company FROM cvs c LEFT JOIN jobs j ON j.id = c.job_id")}
    out, seen = [], set()
    if os.path.isdir(DOCS_ROOT):
        for co in sorted(os.listdir(DOCS_ROOT), key=str.lower):
            cdir = os.path.join(DOCS_ROOT, co)
            if not os.path.isdir(cdir):
                continue
            for jd in sorted(os.listdir(cdir)):
                d = os.path.join(cdir, jd)
                if not os.path.isdir(d):
                    continue
                try:
                    with open(os.path.join(d, "info.json"), encoding="utf-8") as fh:
                        info = json.load(fh)
                except Exception:
                    info = {}
                jid = info.get("job_id") or ""
                cv = cvs.get(jid) or {}
                seen.add(jid)
                out.append({"folder": co, "company": co, "title": info.get("title") or jd, "jid": jid, "dir": d, "info": info,
                            "state": cv.get("status") if cv.get("status") in ("running", "error") else "done",
                            "sent_at": cv.get("sent_at"), "sent_to": cv.get("sent_to")})
    for jid, cv in cvs.items():
        if jid not in seen and cv["status"] in ("running", "error", "done") and cv["title"]:
            out.append({"folder": None, "company": cv["company"] or "?", "title": cv["title"], "jid": jid, "dir": None, "info": {},
                        "state": cv["status"], "sent_at": cv["sent_at"], "sent_to": cv["sent_to"]})
    out.sort(key=lambda x: (x["company"].lower(), x["title"].lower()))
    return out


def older_versions(d):
    old = os.path.join(d, "korabbi")
    if not os.path.isdir(old):
        return []
    return [(v, sorted(f for f in os.listdir(os.path.join(old, v)) if f.endswith(".pdf")))
            for v in sorted(os.listdir(old), reverse=True)]


def file_link(d, fn, label, cls="btn"):
    rel = os.path.relpath(os.path.join(d, fn), DOCS_ROOT)
    return '<a class="%s" href="/docs/file?p=%s" target="_blank">%s</a>' % (cls, qq(rel), e(label))


def older_fold(d):
    versions = older_versions(d) if d else []
    if not d:
        return ""
    inner = "".join('<div class="record"><div class="grow"><b>%s</b></div><div class="bar">%s</div></div>' % (
        e(v), "".join(file_link(os.path.join(d, "korabbi", v), f, f) for f in files) or _('<span class="muted">Nincs PDF</span>'))
        for v, files in versions)
    return _('<details class="fold"><summary>Korábbi változatok · %d</summary>%s</details>') % (
        len(versions), inner or _('<p class="muted">Ez az első változat.</p>'))


def deck_list(entries, current="", links=True):
    """The left column: search, company groups, one item per posting."""
    items, co = [], None
    for i, x in enumerate(entries):
        if x["company"] != co:
            if co is not None:
                items.append("</div>")
            co = x["company"]
            zip_ = (_('<a class="btn" href="/docs/package.zip?company=%s">Cég · ZIP</a>') % qq(x["folder"])) if x["folder"] else ""
            items.append('<div class="co-group"><div class="deck-group"><span>%s</span>%s</div>' % (e(co), zip_))
        label = _(STATE_TAG.get(x["state"], STATE_TAG[""])[0]) + (_(" · elküldve") if x["sent_at"] else "")
        inner = '<span class="grow"><b>%s</b><small>%s · %s</small></span>' % (e(x["title"]), e(x["company"]), label)
        on = x["jid"] == current
        if links and x["jid"]:
            items.append('<a class="pick%s" href="/cv/%s"%s>%s</a>' % (
                " on" if on else "", qq(x["jid"]), ' aria-current="true"' if on else "", inner))
        else:
            items.append('<button type="button" class="pick" data-pick="doc%d">%s</button>' % (i, inner))
    if co is not None:
        items.append("</div>")
    return (_('<div class="deck-list"><div class="deck-search js-only"><input class="input" type="search" data-search=".deck-items .pick" '
            'data-group=".co-group" placeholder="Keresés: cég, pozíció" aria-label="Keresés a dokumentumok között">'
            '<p id="search_none" class="muted" role="status" hidden>Nincs találat.</p></div>'
            '<div class="deck-items">%s</div><button type="button" class="btn deck-more" aria-expanded="false">Lista megnyitása</button>'
            '</div>')) % "".join(items)


def docs_page():
    entries = docs_index()
    if not entries:
        return page(_("Dokumentumok"), _('<div class="panel empty"><p>Még nincs dokumentum. Egy állás részleteinél az „Önéletrajz '
                                    'készítése” gombbal készítheted el az elsőt.</p><a class="btn" href="/">Állások</a></div>'))
    panels = []
    for i, x in enumerate(entries):
        d, info = x["dir"], x["info"]
        files, post = "", ""
        if d:
            files = "".join(
                '<div class="record"><div class="grow"><b>%s</b><small>PDF</small></div>%s</div>' % (
                    _(DOC_NAME[k]), file_link(d, fn, "PDF ↓"))
                for k, fn in doc_names().items() if os.path.exists(os.path.join(d, fn)))
            if os.path.exists(os.path.join(d, "hirdetes.txt")):
                post = file_link(d, "hirdetes.txt", _("Hirdetés szövege"), "btn")
        zip_ = _('<a class="btn btn-primary" href="/cv/%s/package.zip">Csomag · ZIP</a>') % qq(x["jid"]) if x["jid"] and d else ""
        opened = _('<a class="btn" href="/cv/%s">Megnyitás és szerkesztés</a>') % qq(x["jid"]) if x["jid"] else ""
        meta = []
        if info.get("generated"):
            meta.append(_("Készült: %s") % e(fmt_dt(info["generated"])))
        if info.get("work_mode"):
            meta.append(wm_html(info["work_mode"]))
        if info.get("url"):
            meta.append(_('<a href="%s" target="_blank" rel="noopener">Eredeti hirdetés %s</a>') % (e(safe_url(info["url"])), ic("open_in_new")))
        sent = (_('<div class="notice">Elküldve: %s → %s</div>') % (e(fmt_dt(x["sent_at"])), e(x["sent_to"]))) if x["sent_at"] else ""
        panels.append('<article class="panel" data-panel="doc%d">%s<h2>%s</h2><p class="muted">%s</p><p class="muted">%s</p>%s'
                      '<div class="bar">%s%s%s</div><div>%s</div>%s</article>' % (
                          i, state_tag(x["state"]), e(x["title"]), e(x["company"]), " · ".join(meta), sent, zip_, opened, post,
                          files, older_fold(d)))
    foot = (_('<p class="muted" style="margin-top:16px">Újrageneráláskor a régi változat a <code>korabbi/</code> mappába kerül. '
            'Mappa: <code>%s</code></p>')) % e(smb_path(DOCS_ROOT))
    body = '<div class="deck" data-deck>%s<div class="deck-panels">%s</div></div>%s' % (
        deck_list(entries, links=False), "".join(panels), foot)
    return page(_("Dokumentumok"), body, actions=_('<a class="btn" href="/docs/package.zip">Összes letöltése · ZIP</a>'))


# ---- a posting's documents

def send_section(qid, to, subject, body, note, generated, opened=False):
    """The e-mail form: with the generated documents, the uploaded CV, or both to choose from."""
    radio = lambda v, label, on=False: ('<label class="check"><input type="radio" class="radio" name="attach" value="%s"%s> %s'
                                        '</label>' % (v, " checked" if on else "", label))
    choices = (radio("cv", _("Önéletrajz"), True) + radio("resume", _("Rövid önéletrajz")) + radio("both", _("Mindkettő"))) if generated else ""
    if os.path.isfile(OWN_CV_PATH):
        choices += radio("own", _("Saját PDF"), not generated)
    if generated:
        choices += (_('<label class="check"><input type="checkbox" class="checkbox" name="attach_letter"> Kísérőlevél PDF-ben is</label>'))
    ok = can_mail()
    return (_('<details class="fold" id="send"%s><summary>Küldés e-mailben</summary><p class="muted">%s Semmi nem megy ki, amíg a gombbal '
            'és a megerősítéssel el nem küldöd. A Beállításokban megadott e-mail-fiókról küldjük.</p>'
            '<form method="post" action="/cv/%s/send" class="form" data-confirm="Elküldöd ezt a jelentkezést?" data-summary="mail" '
            'data-ok="Küldés" data-once>'
            '<div class="field"><label for="to">Címzett</label><input class="input" id="to" name="to" value="%s" required type="email"></div>'
            '<div class="field"><label for="subject">Tárgy</label><input class="input" id="subject" name="subject" value="%s"></div>'
            '<div class="field wide"><label for="body">Üzenet</label><textarea class="textarea" id="body" name="body" rows="12">%s</textarea></div>'
            '<fieldset class="wide"><legend><b>Csatolmány</b></legend><div class="checks">%s</div></fieldset>'
            '<div class="wide"><button class="btn btn-primary"%s>Ellenőrzés és küldés…</button>%s</div></form></details>')) % (
        " open" if opened else "", note, qid, e(to), e(subject), e(body), choices, "" if ok else " disabled",
        "" if ok else _('<span class="help">A küldéshez állítsd be az e-mail-fiókot: <a href="/settings#notify">Beállítások → Értesítések</a>.</span>'))


def gen_form(qid, cv, desc, done, ai):
    error = (_('<div role="alert" class="notice bad">%s <a href="/settings#ai">AI-modellek beállítása</a></div>') % e(cv["error"])) \
        if cv and cv["status"] == "error" else ""
    label = (_("Új változat készítése") if done else _("Újrapróbálás") if error else
             _("Dokumentumok készítése") if ai else _("Dokumentumok készítése a profilból"))
    help_ = (_("A Claude ebből a hirdetésszövegből dolgozik: javítsd vagy egészítsd ki, ha hiányzik valami. Csak a profilodban szereplő "
             "tények kerülnek bele; az elérhetőségeidet nem küldjük el az API-nak. Kb. 5–15 cent.") if ai else
             _("Nincs AI-kulcs, ezért a dokumentumok a profilodból készülnek, rövid, szerkeszthető kísérőlevéllel. Ingyenes. "
             'A hirdetéshez igazításhoz <a href="/settings#ai">AI-kulcs</a> kell.'))
    return (_('%s<form method="post" action="/cv/%s/generate" data-once><div class="field"><label for="description">Hirdetés szövege</label>'
            '<textarea class="textarea" id="description" name="description" rows="10">%s</textarea><span class="help">%s</span></div>'
            '<button class="btn%s" style="margin-top:12px">%s</button></form>')) % (
        error, qid, e(desc), help_, "" if done else " btn-primary", label)


def edit_forms(qid, data):
    main = {k: v for k, v in data.items() if not k.startswith("_") and k not in ("resume", "cover_letter")}
    dump = lambda v: e(json.dumps(v, ensure_ascii=False, indent=2))
    area = lambda name, label, text, rows, attr="": ('<div class="field"><label for="%s">%s</label><textarea class="textarea ui-mono" '
                                                     'id="%s" name="%s" rows="%d"%s>%s</textarea></div>') % (name, label, name, name, rows, attr, text)
    resume = area("data_resume", _("Rövid önéletrajz (JSON)"), dump(data["resume"]), 12, " data-json") if "resume" in data else ""
    return (_('<details class="fold" id="edit"><summary>Kézi szerkesztés</summary><p class="muted">Mentéskor a PDF-ek újraépülnek, '
            'API-hívás nélkül.</p><form method="post" action="/cv/%s/save" class="col" data-once>%s%s%s'
            '<div><button class="btn">Mentés és PDF-ek újraépítése</button></div></form></details>')) % (
        qid, area("data_letter", _("Kísérőlevél"), e(data.get("cover_letter", "")), 12),
        resume, area("data_cv", _("Önéletrajz (JSON)"), dump(main), 16, " data-json"))


def cv_page(jid, flash=""):
    with database.connect() as con:
        r = con.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if not r:
            return page(_("Nincs ilyen hirdetés"), _('<div class="panel empty">Nincs ilyen hirdetés. <a href="/docs">Dokumentumok</a></div>'))
        job = dict(r)
        cv = con.execute("SELECT * FROM cvs WHERE job_id=?", (jid,)).fetchone()
    qid = qq(jid)
    status = cv["status"] if cv and cv["status"] in ("done", "running", "error") else ""
    done = status == "done"
    entries = docs_index()
    if not any(x["jid"] == jid for x in entries):
        entries.insert(0, {"folder": None, "company": job["company"] or "?", "title": job["title"], "jid": jid, "dir": None,
                           "info": {}, "state": status, "sent_at": None, "sent_to": None})
    head = (_('%s<div class="bar">%s<div class="grow"><h2>%s</h2><p class="muted">%s · %s · %s · <b>%d pont</b> · '
            '<a href="%s" target="_blank" rel="noopener">Eredeti hirdetés %s</a></p></div></div>')) % (
        state_tag(status), logo_html(job["company"], logo_files()), e(job["title"]), e(job["company"] or "?"), e(job["location"] or "-"),
        wm_html(job.get("work_mode") or "unknown"), job["score"], e(safe_url(job["url"])), ic("open_in_new"))
    links = (_('<a class="btn btn-link" href="/job/%s">Állás</a><a class="btn btn-link" href="/outreach?job=%s">Üzenet toborzónak</a>')) % (qid, qid)
    sent = (_('<div role="status" class="notice">Elküldve: %s → %s</div>') % (e(fmt_dt(cv["sent_at"])), e(cv["sent_to"]))) \
        if cv and cv["sent_at"] else ""

    if status == "running":
        body = (_('%s<div class="notice warn" role="status"><span class="loading loading-spinner loading-sm"></span> A CV, a rövid '
                'önéletrajz és a kísérőlevél készül (kb. 1–2 perc). Az oldal magától frissül, közben nyugodtan dolgozz tovább.</div>'
                '<div class="bar"><button class="btn" disabled>Készül…</button>%s</div>')) % (head, links)
        refresh = 5
    else:
        refresh = 0
        desc = cv["description"] if cv and cv["description"] else cvgen.fetch_description(http.get, strip_tags, job)
        ai = has_ai()
        emails = cvgen.find_emails(desc)
        found = ((_("E-mail-cím a hirdetésben: ") + e(", ".join(emails)) + ".") if emails else
                 _("A hirdetésben nincs e-mail-cím; a legtöbb cég a saját jelentkezési űrlapján várja a PDF-et."))
        if not done:
            own = send_section(qid, emails[0] if emails else "", "Application: %s" % job["title"], "", found, False) \
                if os.path.isfile(OWN_CV_PATH) else ""
            body = "%s%s<div class=\"bar\">%s</div>%s%s" % (head, sent, links, gen_form(qid, cv, desc, False, ai), own)
        else:
            data = json.loads(cv["data"])
            paths = cv_paths(jid)
            folder = smb_path(os.path.dirname(paths["cv"])) if paths["cv"] else ""
            photo = data.get("_photo", True)
            records = "".join(
                _('<div class="record"><div class="grow"><b>%s</b><small>PDF</small></div><div class="bar">'
                '<a class="btn" href="#edit" data-open>Szerkesztés</a><a class="btn" href="/cv/%s/%s.pdf" target="_blank">PDF ↓</a></div></div>')
                % (_(DOC_NAME[k]), qid, k) for k in ("cv", "resume", "letter"))
            records += (_('<div class="record"><div class="grow"><b>Portré az önéletrajzon</b><small>%s. Alapból nincs fénykép az amerikai, '
                        'brit, kanadai és ausztrál hirdetéseknél.</small></div><form method="post" action="/cv/%s/photo" data-once>'
                        '<button class="btn" name="photo" value="%s">%s</button></form></div>')) % (
                _("Látható") if photo else _("Kikapcsolva"), qid, "off" if photo else "on", _("Eltávolítás") if photo else _("Hozzáadás"))
            notes = "".join("<li>%s</li>" % e(n) for n in data.get("match_notes", []))
            d = os.path.dirname(paths["cv"]) if paths["cv"] else None
            body = (_('%s%s<div class="bar"><a class="btn btn-primary" href="/cv/%s/package.zip">Csomag · ZIP</a>'
                    '<a class="btn" href="#send" data-open>E-mail…</a>%s</div><div>%s</div>'
                    '<details class="fold"><summary>Összefoglaló és megjegyzések</summary><h3>%s</h3><p>%s</p>%s'
                    '<p class="muted">Készítette: %s, %s. Mappa: <code>%s</code></p></details>%s%s'
                    '<details class="fold"><summary>Újragenerálás</summary>%s</details>%s')) % (
                head, sent, qid, links, records, e(data.get("headline", "")), e(data.get("summary", "")),
                '<ul class="plain-list">%s</ul>' % notes if notes else "", e(data.get("_model", "") or "Claude"),
                e(fmt_dt(cv["created"])), e(folder),
                send_section(qid, emails[0] if emails else "", data.get("email_subject", ""), data.get("cover_letter", ""), found, True),
                older_fold(d), gen_form(qid, cv, desc, True, ai), edit_forms(qid, data))
    content = ('<div class="deck">%s<div class="deck-panels" style="display:block"><article class="panel" id="cv_main"%s>%s</article></div></div>') % (
        deck_list(entries, jid), " data-live" if status == "running" else "", body)
    return page(_("Dokumentumok"), content + script("documents"), flash, refresh=refresh)


# ---- the CV profile

def profile_page(flash="", prefill=None):
    current = prefill if prefill is not None else json.dumps(load_profile(), ensure_ascii=False, indent=2)
    own = os.path.isfile(OWN_CV_PATH)
    own_card = (_('<section class="panel"><h2>Saját önéletrajz</h2><div class="record"><div class="grow"><b>Feltöltött eredeti PDF</b>'
                '<small>Változtatás nélkül küldhető.</small></div><div class="bar"><a class="btn" href="/own-cv.pdf" target="_blank">PDF ↓</a>'
                '<form method="post" action="/profile/own-cv/delete" data-confirm="Törlöd a feltöltött eredeti PDF-et? A profil adatai '
                'megmaradnak." data-ok="Törlés" data-danger><button class="btn btn-danger">Törlés</button></form></div></div></section>')) if own else ""
    reader = (_("A Claude elolvassa az önéletrajzot (az elérhetőségekkel együtt), és előkészíti a mezőket.") if has_ai() else
              _("A mezőket egyszerű szabályok töltik ki a szövegből, AI nélkül, ezért minden mezőt ellenőrizz."))
    importer = (_('<section class="panel"><h2>Adatok beolvasása</h2><p class="muted">%s A beolvasott adatok csak a jóváhagyásod és a '
                'Mentés után kerülnek a profilba. A feltöltött PDF eredetiben is megmarad, hogy küldhesd.</p>'
                '<form method="post" action="/profile/import-pdf" enctype="multipart/form-data" class="field">'
                '<label for="pdf">PDF fájlból (legfeljebb 10 MB)</label><input class="file-input" type="file" id="pdf" name="pdf" '
                'accept="application/pdf"><button class="btn" style="margin-top:8px">PDF beolvasása</button></form>'
                '<form method="post" action="/profile/import" class="field"><label for="cv_text">…vagy beillesztett szövegből</label>'
                '<textarea class="textarea" id="cv_text" name="cv_text" rows="6" placeholder="Illeszd be ide az önéletrajz szövegét"></textarea>'
                '<button class="btn" style="margin-top:8px">Szöveg beolvasása</button></form>'
                '<p class="muted" id="import_note" role="status" aria-live="polite"></p><div id="import_review" class="notice" hidden></div>'
                '</section>')) % reader
    body = (_('<div data-tabs><div class="seg js-only" role="tablist" aria-label="Önéletrajz nézetei">'
            '<button type="button" role="tab" data-tab="tab_form" aria-selected="true">Profil</button>'
            '<button type="button" role="tab" data-tab="tab_import">Import és PDF</button>'
            '<button type="button" role="tab" data-tab="tab_json">JSON</button></div>'
            '<div id="tab_form" class="col js-only"><section class="panel"><h2>Szakmai profil</h2><div id="profile_form" class="col"></div>'
            '<div class="bar"><button type="button" class="btn btn-primary" id="profile_save">Mentés</button>'
            '<span class="muted" id="profile_state" role="status">Csak a Mentés gombbal mentődik.</span></div></section></div>'
            '<div id="tab_import" class="col">%s%s</div>'
            '<div id="tab_json" class="col"><section class="panel"><h2>Strukturált profil</h2><p class="muted">Mezők: name, headline, '
            'contact, summary, skills, experience, languages, objective. Az egyéb mezők is megmaradnak.</p>'
            '<form method="post" action="/profile" id="profile_json"><textarea class="textarea ui-mono" name="profile" rows="28" '
            'aria-label="Önéletrajzprofil (JSON)"%s>%s</textarea><button class="btn btn-primary" style="margin-top:12px">Ellenőrzés és mentés'
            '</button></form></section></div></div>')) % (
        importer, own_card, ' data-preview="1"' if prefill is not None else "", e(current))
    actions = (_('<a class="btn" href="/base-cv.pdf?photo=1" target="_blank">Alap CV fotóval</a>'
               '<a class="btn" href="/base-cv.pdf?photo=0" target="_blank">Alap CV fotó nélkül</a>'))
    return page(_("Önéletrajzom"), body + script("profile"), flash, actions=actions,
                lead=_("Ebből készülnek a dokumentumaid: csak az kerülhet CV-be, kísérőlevélbe vagy üzenetbe, ami itt szerepel. "
                     "Az elérhetőségek nem kerülnek AI-hoz, csak a PDF fejlécébe."))
