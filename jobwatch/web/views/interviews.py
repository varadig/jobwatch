"""The Interviews page and an interview's view."""
import json
import urllib.parse
from datetime import datetime, timedelta

from jobwatch.i18n import _
from jobwatch.config import config_store
from jobwatch.db import database
from jobwatch.llm import llm_for, uses_subscription
from jobwatch.models import INTERVIEW_STATUS
from jobwatch.services.interviews.core import calendar_token, fmt_iv_when, interview_cfg, iv_start, rel_when
from jobwatch.services.interviews.ics import google_calendar_link
from jobwatch.services.interviews.mailboxes import APP_PASSWORD_HELP, interview_mailboxes, mailbox_state
from jobwatch.services.logos import logo_files
from jobwatch.tuning import tuning
from jobwatch.util.text import e
from jobwatch.util.timeutil import fmt_dt
from jobwatch.web.components import ic, logo_html, md_html, page, script, ui_field, ui_sec

HELP_HU = {
    "imap.mail.me.com": "iCloudhoz alkalmazásjelszó kell: appleid.apple.com → Bejelentkezés és biztonság → Alkalmazásspecifikus jelszavak.",
    "imap.gmail.com": "Gmailhez alkalmazásjelszó kell (kétlépcsős azonosítással): Google-fiók → Biztonság → Alkalmazásjelszavak.",
    "outlook.office365.com": "Outlook.comhoz is kellhet alkalmazásjelszó: Microsoft-fiók → Biztonság → Speciális beállítások.",
    "imap.mail.yahoo.com": "Yahoohoz alkalmazásjelszó kell: Fiókbiztonság → Alkalmazásjelszó létrehozása.",
}


def utc_offset(st=None):
    z = (st or datetime.now()).astimezone().strftime("%z")
    return "UTC%s:%s" % (z[:3], z[3:5])


def mailboxes_html(cfg):
    rows = []
    for mb in interview_mailboxes(cfg):
        st = mailbox_state(mb["id"])
        status = ('<span class="tag bad">%s</span>' % e(st["error"][:120]) if st.get("error") else
                  _('<span class="tag">ellenőrizve: %s</span>') % e(fmt_dt(st["at"])) if st.get("at") else
                  _('<span class="tag plain">még nem ellenőrizve</span>'))
        btns = (_('<button class="btn" name="act" value="test">Teszt</button>')
                + ('' if mb["id"] == "main" else _('<button class="btn btn-danger" name="act" value="remove" aria-label="Eltávolítás: %s" '
                   'data-confirm="Eltávolítod ezt a postafiókot: %s?" data-ok="Eltávolítás" data-danger>Eltávolítás</button>') % (
                       e(mb["label"]), e(mb["label"]))))
        rows.append('<form method="post" action="/interviews/mailbox" class="record"><input type="hidden" name="mb_id" value="%s">'
                    '<div class="grow"><b>%s %s</b><small>%s%s</small></div>%s<div class="bar">%s</div></form>' % (
                        e(mb["id"]), ic("mail"), e(mb["label"]), e(mb["host"]),
                        _(" · az elsődleges postafiók (Beállítások)") if mb["id"] == "main" else "", status, btns))
    helps = "".join(_('<li>%s <a href="%s" target="_blank" rel="noopener noreferrer">Megnyitás</a></li>') % (e(_(HELP_HU.get(host, t))), e(u))
                    for host, (t, u) in APP_PASSWORD_HELP.items())
    return (("".join(rows) if rows else _('<p class="muted">Még nincs postafiók.</p>'))
            + (_('<details class="fold"%s><summary>Postafiók hozzáadása</summary>') % (" open" if not rows else ""))
            + '<form method="post" action="/interviews/mailbox" class="form" autocomplete="off" data-once>'
              '<input type="hidden" name="act" value="add">'
              + ui_field("mb_user", _("E-mail-cím"), "", "email", _("A kiszolgálót a címből találjuk meg (iCloud, Gmail, Outlook, Yahoo…)."),
                         ' required autocomplete="off"')
              + ui_field("mb_password", _("Alkalmazásjelszó"), "", "password", _("Nem a rendes jelszavad."), ' required autocomplete="new-password"')
              + ui_field("mb_host", _("IMAP-kiszolgáló (nem kötelező)"), "", help_=_("Csak ha a címből nem található meg."))
              + ui_field("mb_folder", _("Mappa (nem kötelező)"), "", help_=_("Alapértelmezés: INBOX."))
              + (_('<div class="wide"><ul class="plain-list muted">%s</ul><button class="btn">Teszt és hozzáadás</button>'
                 '<span class="help">A jelszó a jobwatch beállításfájljában marad ezen a kiszolgálón, mint a többi jelszó. A postafiókot '
                 'csak olvassuk: semmit nem módosítunk, nem mozgatunk, nem jelölünk olvasottnak.</span></div></form></details>') % helps))


def iv_form(r=None, job=None, action="/interviews"):
    """The add / edit form of an interview."""
    r = r or {}
    st = iv_start(r) if r.get("starts") else None
    company = r.get("company") or (job and job["company"]) or ""
    role = r.get("role") or (job and job["title"]) or ""
    return ('<form method="post" action="' + e(action) + '" class="form" data-once>'
            + (('<input type="hidden" name="job_id" value="%s">' % e(job["id"])) if job else "")
            + ui_field("iv_company", _("Cég"), company, extra=' required maxlength="120"')
            + ui_field("iv_role", _("Pozíció"), role, extra=' maxlength="200"')
            + ui_field("iv_date", _("Dátum"), st.strftime("%Y-%m-%d") if st else "", "date", extra=" required")
            + ui_field("iv_time", _("Helyi idő"), st.strftime("%H:%M") if st else "", "time", _("Időzóna: %s") % utc_offset(st), " required")
            + ui_field("iv_minutes", _("Időtartam (perc)"), r.get("minutes") or 60, "number", extra=' min="5" max="600"')
            + ui_field("iv_place", _("Helyszín vagy link"), r.get("place") or "", help_=_("Meeting-link (Zoom, Teams, Meet…), cím vagy telefonszám."))
            + ui_field("iv_people", _("Résztvevők"), r.get("people") or "", help_=_("Az interjúztatók neve és beosztása, ha ismered."), wide=True)
            + _('<div class="field wide"><label for="iv_notes">Jegyzet</label><textarea class="textarea" id="iv_notes" name="iv_notes" '
              'rows="3">%s</textarea></div>') % e(r.get("notes") or "")
            + '<div class="wide"><button class="btn btn-primary" name="act" value="save">%s</button></div></form>'
            % (_("Módosítások mentése") if r.get("id") else _("Interjú hozzáadása")))


def iv_item(r, logos, now):
    """A line of the list: opens the interview beside the list."""
    st = iv_start(r)
    bits = [fmt_iv_when(r), r["role"] or ""]
    if st and r["status"] == "planned":
        bits.append(rel_when(st, now))
    elif r["status"] != "planned":
        bits.append(_(INTERVIEW_STATUS.get(r["status"], r["status"])))
    if r["research_status"] == "running":
        bits.append(_("cégkutatás folyamatban"))
    return ('<a class="pick iv" href="/interviews/%d" data-href="/interviews/%d">%s<span class="grow"><b>%s</b><small>%s</small></span></a>') % (
        r["id"], r["id"], logo_html(r["company"], logos), e(r["company"] or "?"), e(" · ".join(b for b in bits if b)))


def interviews_page(q, flash=""):
    with config_store.lock:
        cfg = config_store.load()
    ivc = interview_cfg(cfg)
    now = datetime.now().astimezone()
    with database.connect() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM interviews ORDER BY starts")]
        job = con.execute("SELECT * FROM jobs WHERE id=?", (q.get("job"),)).fetchone() if q.get("job") else None
    logos = logo_files()
    soon = [r for r in rows if r["status"] == "planned" and (iv_start(r) or now) >= now - timedelta(hours=2)]
    past = [r for r in reversed(rows) if r not in soon]
    llm = llm_for(cfg)
    key = llm.can_search_web   # the research needs web search: only Claude has it
    ai = bool(llm)
    ntfy_on = cfg["ntfy"].get("enabled") and cfg["ntfy"].get("topic")
    mailbox = bool(interview_mailboxes(cfg))
    feed = "%s/calendar/%s.ics" % ((cfg.get("public_url") or "").rstrip("/"), calendar_token())
    lead = _("Emlékeztető a telefonodra az interjú napján (%s) és %d perccel előtte.%s") % (
        e(ivc["morning"]), int(ivc["before_min"] or 0),
        "" if ntfy_on else _(' <b>A push értesítés ki van kapcsolva:</b> <a href="/settings#notify">Beállítások → Értesítések</a>.'))

    add = (_('<details class="panel" id="add"%s><summary class="btn btn-primary">＋ Interjú</summary><p class="muted">Állásból is indítható: a '
           'részleteknél „Interjú hozzáadása”.%s</p>%s</details>')) % (
        " open" if job else "",
        _(" A Claude ezután utánanéz a cégnek és az interjúztatóknak.") if key and ivc["research"] else "", iv_form(job=job))

    def column(rs, empty):
        if not rs:
            return '<p class="empty">%s</p>' % empty
        return "".join(iv_item(r, logos, now) for r in rs)

    first = (soon or past)[0] if rows else None
    pane = interview_page(first["id"], modal=True) if first else (
        _('<p class="empty">Még nincs interjú. Az állás részleteiből is felvehetsz időpontot.</p>'))
    upcoming_empty = _("Nincs tervezett interjú.") + (
        _(" Ha e-mailben meghívó érkezik, itt jelenik meg.") if mailbox and ivc["from_mail"] else "")
    lists = (_('<div class="deck" id="iv_deck"><div class="deck-list" id="iv_lists">'
             '<div class="deck-items"><div id="iv_up">%s</div><div id="iv_past" hidden>%s</div></div>'
             '<button type="button" class="btn deck-more" aria-expanded="false">Lista megnyitása</button></div>'
             '<div class="deck-panels" style="display:block"><article class="panel" id="iv_pane"%s>%s</article></div></div>')) % (
        column(soon, upcoming_empty), column(past, _("Még nincs korábbi vagy lemondott interjú.")),
        ' data-id="%d"' % first["id"] if first else "", pane)

    chk = lambda b: " checked" if b else ""
    mail_help = ((_("%d percenként átnézzük a postafiókok utolsó %d napjának interjúra utaló tárgyú leveleit (a naptármeghívókat közvetlenül%s). "
                  "Semmit nem jelölünk olvasottnak.") % (tuning.interview_scan_minutes, int(ivc["mail_days"] or 14),
                                                        _(", a többit az AI-modell") if ai else _("; a többihez AI-kulcs kell (Beállítások → AI-modellek)")))
                 if mailbox else _("Postafiók kell hozzá: vedd fel lent."))
    research_help = (_("A Claude keresi a céget, a friss híreket, az interjúztatók szakmai hátterét és a várható kérdéseket (%s). "
                     "Kikapcsolva csak a „Cégkutatás” gombra indul.%s")) % (
        _("a Claude-előfizetéseddel") if uses_subscription(cfg) else _("az Anthropic API-kulcsoddal, alkalmanként kb. 10–50 cent"),
        "" if key else _(' <a href="/settings#ai">Anthropic API-kulcs vagy Claude-előfizetés</a> kell hozzá.'))
    settings = ui_sec("ivset", _("Emlékeztetők és naptár"), "",
        '<form method="post" action="/interviews/settings" class="form">'
        + ui_field("iv_morning", _("Reggeli emlékeztető időpontja"), ivc["morning"], "time", _("Az interjú napján."))
        + ui_field("iv_before", _("Előzetes emlékeztető (perccel előtte)"), ivc["before_min"], "number", _("0: nincs."), ' min="0" max="1440"')
        + _('<div class="wide"><label class="check"><input type="checkbox" class="toggle toggle-primary" name="iv_from_mail"%s> Meghívók '
          'felismerése az e-mailekben</label><span class="help">%s</span></div>') % (chk(ivc["from_mail"]), mail_help)
        + _('<div class="wide"><label class="check"><input type="checkbox" class="toggle toggle-primary" name="iv_research"%s> Automatikus '
          'cégkutatás minden új interjúnál</label><span class="help">%s</span></div>') % (chk(ivc["research"]), research_help)
        + _('<div class="wide bar"><button class="btn btn-primary">Mentés</button></div></form>')
        + _('<form method="post" action="/interviews/scan" class="bar" style="margin-top:12px" data-once><button class="btn"%s>%s Levelek '
          'ellenőrzése most</button></form>') % ("" if mailbox and ivc["from_mail"] else " disabled", ic("mail"))
        + _('<div class="field" style="margin-top:16px"><label for="iv_feed">Privát naptárhivatkozás</label>'
          '<input class="input ui-mono" id="iv_feed" type="password" value="%s" readonly autocomplete="off">'
          '<div class="bar" style="margin-top:8px"><button type="button" class="btn" data-copy-feed>Naptárhivatkozás másolása</button></div>'
          '<span class="help">Iratkozz fel rá a naptáralkalmazásban („naptár hozzáadása URL-ről”). A naptárnak el kell érnie ezt a címet '
          '(a Google Naptárhoz az internetről is). Tartsd titokban: akié a hivatkozás, látja az interjúidat.</span></div>') % e(feed))
    boxes = ui_sec("mailboxes", _("Postafiókok"), _("Ahová interjúmeghívó érkezhet. Vedd fel az összes címet, amit munkáltatóknak vagy "
                   "állásoldalaknak megadtál."), mailboxes_html(cfg))
    body = (_('<div data-tabs><div class="seg js-only" role="tablist" aria-label="Interjúk nézetei">'
            '<button type="button" role="tab" data-tab="iv_main" data-iv="up" aria-selected="true">Közelgő <b>%d</b></button>'
            '<button type="button" role="tab" data-tab="iv_main" data-iv="past">Korábbi és lemondott <b>%d</b></button>'
            '<button type="button" role="tab" data-tab="iv_setup">Naptár és levelek</button></div>'
            '<div id="iv_main" class="col">%s%s</div><div id="iv_setup">%s%s</div></div>'
            '<div id="iv_live" class="sr-only" aria-live="polite"></div>%s')) % (
        len(soon), len(past), add, lists, settings, boxes, script("interviews"))
    return page(_("Interjúk"), body, flash, lead=lead)


def interview_page(iid, flash="", modal=False):
    """An interview with its preparation. modal: only the content, for the panel on the Interviews page."""
    with database.connect() as con:
        r = con.execute("SELECT * FROM interviews WHERE id=?", (iid,)).fetchone()
        job = con.execute("SELECT * FROM jobs WHERE id=?", (r["job_id"],)).fetchone() if r and r["job_id"] else None
    gone = _('<p class="empty">Ez az interjú már nincs meg. <a href="/interviews">Összes interjú</a></p>')
    if not r:
        return gone if modal else page(_("Nincs ilyen interjú"), '<div class="panel">%s</div>' % gone, flash)
    r = dict(r)
    now = datetime.now().astimezone()
    with config_store.lock:
        cfg = config_store.load()
    key = llm_for(cfg).can_search_web   # the research needs web search: only Claude has it
    st = iv_start(r)
    planned = r["status"] == "planned"
    act = lambda v, label, cls="": '<button class="btn%s" name="act" value="%s">%s</button>' % (cls, v, label)
    research_btn = act("research", ic("travel_explore") + (_(" Cégkutatás újra") if r["research"] else _(" Cégkutatás"))) \
        if key and r["research_status"] != "running" else ""
    rs = r["research_status"]
    if rs == "done" and r["research"]:
        try:
            srcs = json.loads(r["research_sources"] or "[]")
        except ValueError:
            srcs = []
        research = _('<div class="iv-research">%s</div>%s<p class="muted">Készítette a Claude webes kereséssel, %s: a fontos dolgokat ellenőrizd.</p>') % (
            md_html(r["research"]),
            (_('<details class="fold"><summary>Források · %d</summary><ul class="plain-list">%s</ul></details>') % (len(srcs), "".join(
                '<li><a href="%s" target="_blank" rel="noopener noreferrer">%s</a></li>' % (e(u), e(t[:120])) for t, u in srcs[:40])))
            if srcs else "", e(fmt_dt(r["research_at"])))
    elif rs == "running":
        research = (_('<p class="notice" role="status">%s A Claude utánanéz a cégnek és az interjúztatóknak… Ez egy-két percig tart, '
                    'magától frissül.</p>') % ic("hourglass_top"))
    elif rs == "error":
        research = _('<div class="notice bad" role="alert">A kutatás nem sikerült: %s</div>') % e(r["research_error"] or "")
    else:
        research = _('<p class="muted">Még nincs cégkutatás.%s</p>') % (
            "" if key else _(' <a href="/settings#ai">A Claude beállítása</a> után készíthető.'))
    gcal = google_calendar_link(r)
    join = (_('<a class="btn btn-primary" href="%s" target="_blank" rel="noopener noreferrer">%s Csatlakozás</a>') % (
        e(r["place"]), ic("videocam"))) if (r["place"] or "").startswith("http") and planned else ""
    reminder = (_("emlékeztető elküldve") if r["reminded_soon"] else
                _("reggeli emlékeztető elküldve") if r["reminded_day"] else _("emlékeztető beállítva")) if planned else ""
    head = (_('%s<div><span class="tag%s">%s</span></div><div class="bar">%s<div class="grow"><%s id="iv-title">%s</%s></div></div>'
            '<div class="date-box">%s%s · %d perc · helyi idő (%s)</div>')) % (
        "" if modal else _('<a class="btn btn-link" href="/interviews">%s Interjúk</a>') % ic("arrow_back"),
        "" if planned else " plain", e(_(INTERVIEW_STATUS.get(r["status"], r["status"]))),
        logo_html(r["company"], logo_files()), "h2" if modal else "h1",
        e("%s%s" % (r["company"] or "?", (" – " + r["role"]) if r["role"] else "")), "h2" if modal else "h1",
        e(fmt_iv_when(r)), (" (%s)" % e(rel_when(st, now))) if st and planned else "", r["minutes"] or 60, utc_offset(st))
    facts = "".join('<p>%s %s</p>' % (ic(icn), e(v)) for icn, v in (
        ("location_on", r["place"]), ("person", r["people"]), ("notifications", reminder)) if v)
    calendar = (_('<div class="bar">%s<a class="btn" href="/interviews/%d.ics">%s Naptárfájl (.ics)</a>%s%s</div>')) % (
        join, r["id"], ic("download"),
        (_('<a class="btn" href="%s" target="_blank" rel="noopener noreferrer">%s Google Naptár</a>') % (e(gcal), ic("calendar_month")))
        if gcal else "",
        (_('<a class="btn btn-link" href="/cv/%s">Hirdetés és önéletrajz</a>') % e(urllib.parse.quote(job["id"], safe=""))) if job else "")
    state = ('<form method="post" action="/interviews/%d" class="bar" data-once>%s%s</form>') % (
        r["id"], act("done", ic("task_alt") + _(" Lezárás"), " btn-primary") if planned else act("planned", ic("undo") + _(" Újratervezés")),
        act("cancelled", _("Lemondás")) if planned else "")
    prep = (_('<div id="iv_prep"%s><h3>Felkészülés</h3>%s<form method="post" action="/interviews/%d" class="bar" data-once>%s</form></div>')) % (
        " data-live" if rs == "running" else "", research, r["id"], research_btn)
    notes = _('<div><h3>Jegyzet</h3><p style="white-space:pre-wrap">%s</p></div>') % e(r["notes"]) if r["notes"] else ""
    edit = (_('<details class="fold"><summary>Szerkesztés</summary>%s</details>'
            '<form method="post" action="/interviews/%d"><button class="btn btn-danger" name="act" value="delete" '
            'data-confirm="Végleg törlöd ezt az interjút (%s)?" data-ok="Törlés" data-danger>Interjú törlése…</button></form>')) % (
        iv_form(r, action="/interviews/%d" % r["id"]), r["id"], e(r["company"] or "?"))
    body = head + facts + calendar + state + prep + notes + edit
    if modal:   # while the research runs the panel updates itself (data-running)
        return '<div class="col"%s>%s</div>' % (' data-running="1"' if rs == "running" else "", body)
    return page(_("Interjú: %s") % (r["company"] or "?"), '<div class="panel col">%s</div>' % body, flash,
                refresh=10 if rs == "running" else 0, heading="")
