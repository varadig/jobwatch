"""The Recruiters page."""
import re

from jobwatch.i18n import _
from jobwatch import cvgen
from jobwatch.config import config_store
from jobwatch.db import database
from jobwatch.llm import llm_for
from jobwatch.services.outreach import ROLE_UNREAD, outreach_role_label
from jobwatch.tuning import tuning
from jobwatch.util.text import e, safe_url
from jobwatch.util.timeutil import fmt_dt
from jobwatch.web.components import ic, page, script

CHANNELS = {"linkedin_note": "LinkedIn kapcsolódási kérés", "linkedin_message": "LinkedIn-üzenet / InMail",
            "linkedin_intro": "LinkedIn: bemutatás kérése közös ismerőstől", "email": "E-mail"}


def channel_label(k):
    return _(CHANNELS.get(k) or cvgen.OUTREACH_CHANNELS.get(k, ("?",))[0])


def outreach_initials(name):
    parts = [p for p in re.split(r"\s+", name or "") if p]
    return e("".join(p[0] for p in parts[:2]).upper() or "?")


def compose_form(job_opts, ch_opts, ai):
    return (_('<form method="post" action="/outreach/generate" class="col" id="compose" data-once>'
            '<h3>1. Kinek írsz?</h3><div class="form">'
            '<div class="field wide"><label for="r_contact">LinkedIn-profil hivatkozása vagy e-mail-cím</label>'
            '<input class="input" id="r_contact" placeholder="https://www.linkedin.com/in/…" autocomplete="off">'
            '<span class="help">LinkedIn-hivatkozás beillesztésekor a név és a beosztás magától kitöltődik.</span></div>'
            '<div class="field"><label for="r_name">Név</label><input class="input" id="r_name" placeholder="Kovács Anna" autocomplete="off"></div>'
            '<div class="field"><label for="r_title">Beosztás és cég</label><input class="input" id="r_title" placeholder="Talent Acquisition @ Supercell" autocomplete="off"></div>'
            '<div class="field wide"><label for="r_role">Milyen pozícióra keres? (nem kötelező)</label>'
            '<input class="input" id="r_role" placeholder="LinkedIn-álláshivatkozás, más álláshirdetés vagy néhány szó" autocomplete="off">'
            '<span class="help">Így a megkeresés az adott pozícióról szól. A LinkedIn-hirdetés „Ismerd meg a toborzócsapatot” doboza megmutatja, ki keres rá.</span></div>'
            '<div class="field"><label for="r_kind">A toborzó típusa</label><select class="select" id="r_kind"><option value="">A beosztás alapján</option>'
            '<option value="inhouse">Belső: a saját cégébe keres</option><option value="agency">Ügynökség: ügyfeleknek keres</option></select></div>'
            '<div style="align-self:end"><button type="button" class="btn" id="r_add">Hozzáadás a listához</button></div></div>'
            '<input type="hidden" id="r_about"><p class="muted" id="rhint" role="status" aria-live="polite"></p>'
            '<div id="rlist" class="col"></div><input type="hidden" name="recruiters_json" id="rjson" value="[]">'
            '<h3>2. Az üzenet</h3><div class="form">'
            '<div class="field"><label for="channel">Csatorna</label><select class="select" name="channel" id="channel">%s</select></div>'
            '<div class="field"><label for="language">Nyelv</label><select class="select" name="language" id="language">'
            '<option value="auto">Automatikus</option><option value="en">Angol</option><option value="hu">Magyar</option>'
            '<option value="de">Német</option></select></div>'
            '<div class="field wide"><label for="job_id">Közös kapcsolódó állás</label><select class="select" name="job_id" id="job_id">%s</select></div></div>'
            '<details class="fold" id="rmore"><summary>Haladó beállítások</summary><div class="form">'
            '<div class="field wide" id="viawrap"><label for="via">Közös ismerős, aki bemutat</label>'
            '<input class="input" name="via" id="via" placeholder="Nagy Péter | együtt dolgoztunk 2015–2017 között" autocomplete="off">'
            '<span class="help">A toborzó LinkedIn-profilján a „közös ismerősök” mutatja, ki ismer mindkettőtöket.</span></div>'
            '<div class="field wide"><label for="note">Megjegyzés az AI-nak</label><input class="input" name="note" id="note" '
            'placeholder="pl. a LinkedIn a Product Designer pozícióhoz ajánlotta" autocomplete="off"></div></div></details>'
            '<div class="bar"><button class="btn btn-primary" id="rgo">Üzenetek megírása</button><span class="muted">%s</span></div></form>')) % (
        ch_opts, job_opts, _("Üzenetenként kb. 1–3 cent. Az elérhetőségeidet nem küldjük el az API-nak.") if ai else
        _("Ingyenes, AI nélkül (sablonból)."))


def copy_field(oid, name, label, value, editable, rows=0, extra=""):
    ro = "" if editable else " readonly"
    fid = ("os%d" if name == "subject" else "om%d") % oid
    control = ('<textarea class="textarea" id="%s" name="%s" rows="%d"%s%s>%s</textarea>' % (fid, name, rows, ro, extra, e(value)) if rows else
               '<input class="input" id="%s" name="%s" value="%s"%s>' % (fid, name, e(value), ro))
    return '<div class="field"><label for="%s">%s</label>%s</div>' % (fid, label, control)


def draft_panel(r, mail_ok):
    label = channel_label(r["channel"])
    limit = cvgen.OUTREACH_CHANNELS.get(r["channel"], ("?", 1000, ""))[1]
    oid, role = r["id"], outreach_role_label(r)
    tag = {"running": _('<span class="tag warn">Készül</span>'), "error": _('<span class="tag bad">Hiba</span>'),
           "draft": _('<span class="tag">Piszkozat</span>')}.get(r["status"], _('<span class="tag plain">Elküldve</span>'))
    who = '<div>%s <span class="tag plain">%s</span></div><h2>%s</h2><p class="muted">%s%s</p>' % (
        tag, e(label), e(r["name"]), e(" · ".join(x for x in (r["title"], r["contact"]) if x)), "")
    if r["via"]:
        who += _('<p class="muted">Címzett: <b>%s</b>, aki bemutat.</p>') % e(r["via"])
    if role:
        who += _('<p class="muted">Pozíció: %s</p>') % e(role)
    if r["role_ref"] and ROLE_UNREAD in (r["role_text"] or ""):
        who += (_('<div role="alert" class="notice warn">A hirdetést nem sikerült beolvasni (a LinkedIn korlátozza a kéréseket), ezért az '
                'üzenet nem szól róla. Illeszd a szövegét a „Milyen pozícióra keres?” mezőbe, és írasd meg újra.</div>'))
    wrap = lambda inner, attr="": '<article class="panel" data-panel="m%d"%s>%s%s</article>' % (oid, attr, who, inner)
    delete = (_('<button class="btn btn-danger" name="act" value="delete" data-confirm="Törlöd a(z) %s részére írt üzenetet?" '
              'data-ok="Törlés" data-danger>Törlés</button>')) % e(r["name"])
    if r["status"] == "running":
        return wrap(_('<p class="notice" role="status">Az üzenet készül…</p>'), " data-live id=\"draft%d\"" % oid)
    if r["status"] == "error":
        return wrap(_('<div role="alert" class="notice bad">%s</div><form method="post" action="/outreach/%d" class="bar" data-once>'
                    '<button class="btn btn-primary" name="act" value="regen">Újrapróbálás</button>%s</form>') % (e(r["error"]), oid, delete))
    profile = (_('<a class="btn" href="%s" target="_blank" rel="noopener noreferrer">Profil megnyitása %s</a>') % (
        e(safe_url(r["contact"])), ic("open_in_new")) if (r["contact"] or "").startswith("http") else "")
    copy = (_('<button type="button" class="btn" data-copy="os%d">Tárgy másolása</button>'
            '<button type="button" class="btn" data-copy="om%d">Üzenet másolása</button>')) % (oid, oid)
    if r["status"] == "sent":
        return wrap(_('<p class="muted">Elküldve: %s</p>%s%s<form method="post" action="/outreach/%d" class="bar">%s%s'
                    '<button class="btn" name="act" value="unsent">Vissza a piszkozatok közé</button>%s</form>') % (
                        e(fmt_dt(r["sent_at"])), copy_field(oid, "subject", _("Tárgy"), r["subject"] or "", False),
                        copy_field(oid, "message", _("Üzenet"), r["message"] or "", False, 10), oid, copy, profile, delete))
    is_mail = "@" in (r["contact"] or "") and not (r["contact"] or "").startswith("http") and r["channel"] == "email"
    send = ""
    if is_mail:
        send = (_('<button class="btn btn-primary" name="act" value="send" data-confirm="E-mailt küldesz ide: %s" data-ok="Küldés"%s>'
                'Küldés…</button>')) % (e(r["contact"]), "" if mail_ok else _(' disabled title="Állítsd be az e-mail-fiókot a Beállításokban"'))
    note = (_('<p class="muted">A küldéshez állítsd be az e-mail-fiókot: <a href="/settings#notify">Beállítások</a>.</p>')
            if is_mail and not mail_ok else
            "" if is_mail else _('<p class="muted">Ezt a csatornát más programból nem lehet küldeni: másold ki az üzenetet, küldd el, majd jelöld elküldöttnek.</p>'))
    return wrap(_('<form method="post" action="/outreach/%d" class="col" data-draft data-once>%s%s<div class="count" data-count="om%d" data-limit="%d"></div>'
                '<div class="bar">%s<button class="btn" name="act" value="save">Mentés</button>%s%s'
                '<button class="btn" name="act" value="regen">Újraírás</button>'
                '<button class="btn" name="act" value="sent">Elküldöttnek jelölés</button>%s</div>%s</form>') % (
                    oid, copy_field(oid, "subject", _("Tárgy"), r["subject"] or "", True),
                    copy_field(oid, "message", _("Üzenet"), r["message"] or "", True, 5 if limit <= 300 else 10), oid, limit,
                    send, copy, profile, delete, note))


def deck(rows, mail_ok, empty):
    if not rows:
        return '<div class="panel empty">%s</div>' % empty
    picks = "".join(
        '<button type="button" class="pick" data-pick="m%d"><span class="mark" aria-hidden="true">%s</span><span class="grow"><b>%s</b>'
        '<small>%s</small></span></button>' % (
            r["id"], outreach_initials(r["name"]), e(r["name"]),
            e(" · ".join(x for x in (r["title"], channel_label(r["channel"]), outreach_role_label(r),
                                     fmt_dt(r["sent_at"]) if r["status"] == "sent" else "") if x))) for r in rows)
    return (_('<div class="deck" data-deck><div class="deck-list"><div class="deck-items">%s</div><button type="button" '
            'class="btn deck-more" aria-expanded="false">Lista megnyitása</button></div><div class="deck-panels">%s</div></div>')) % (
        picks, "".join(draft_panel(r, mail_ok) for r in rows))


def outreach_page(q, flash=""):
    with config_store.lock:
        cfg = config_store.load()
    with database.connect() as con:
        jobs = con.execute("SELECT id, title, company FROM jobs WHERE status != 'hidden' AND score >= ? "
                           "ORDER BY first_seen DESC LIMIT ?", (cfg["min_score"], tuning.outreach_postings)).fetchall()
        rows = con.execute("SELECT o.*, j.title AS job_title, j.company AS job_company FROM outreach o "
                           "LEFT JOIN jobs j ON j.id = o.job_id ORDER BY o.id DESC LIMIT ?", (tuning.outreach_messages,)).fetchall()
        picked = q.get("job", "")
        if picked and not any(j["id"] == picked for j in jobs):
            extra = con.execute("SELECT id, title, company FROM jobs WHERE id=?", (picked,)).fetchone()
            jobs = ([extra] if extra else []) + list(jobs)
    job_opts = _('<option value="">Nincs: általános megkeresés</option>') + "".join(
        '<option value="%s"%s>%s – %s</option>' % (e(j["id"]), " selected" if j["id"] == picked else "",
                                                   e(j["title"]), e(j["company"] or "?")) for j in jobs)
    ch_opts = "".join('<option value="%s">%s</option>' % (k, e(channel_label(k))) for k in cvgen.OUTREACH_CHANNELS)
    drafts = [r for r in rows if r["status"] != "sent"]
    sent = [r for r in rows if r["status"] == "sent"]
    ai = bool(llm_for(cfg))
    mail_ok = bool(cfg["email"].get("username") and cfg["email"].get("password"))

    compose = (_('<details class="panel" id="new"%s><summary class="btn btn-primary">＋ Új megkeresés</summary>%s</details>')) % (
        " open" if picked or not rows else "", compose_form(job_opts, ch_opts, ai))
    find = (_('<div class="pg-search js-only"><input class="input" type="search" data-search=".deck-items .pick" '
            'placeholder="Keresés: toborzó, cég, pozíció" aria-label="Keresés a megkeresések között">'
            '<p id="search_none" class="muted" role="status" hidden>Nincs találat.</p></div>')) if rows else ""
    lists = (_('<div data-tabs style="margin-top:16px">%s<div class="seg js-only" role="tablist" aria-label="Üzenetek állapota">'
             '<button type="button" role="tab" data-tab="drafts" aria-selected="true">Piszkozatok <b>%d</b></button>'
             '<button type="button" role="tab" data-tab="sent">Elküldve <b>%d</b></button></div>'
             '<section id="drafts" aria-label="Piszkozatok">%s</section><section id="sent" aria-label="Elküldve">%s</section></div>')) % (
        find, len(drafts), len(sent), deck(drafts, mail_ok, _("Nincs piszkozat. Az „Új megkeresés” gombbal készíthetsz.")),
        deck(sent, mail_ok, _("Még nem küldtél megkeresést.")))
    busy = any(r["status"] == "running" for r in rows)
    lead = (_("Rövid, személyes első üzenet minden toborzónak a profilod és a keresett pozíció alapján. ") if ai else
            _("Első üzenet sablonból, kézzel szerkeszthető (AI-kulccsal személyre szabott). ")) + \
        _("A LinkedIn nem enged más programból küldeni: másold ki az üzenetet és nyisd meg a profilt.")
    return page(_("Kapcsolatok"), compose + lists + script("outreach"), flash, refresh=3 if busy else 0, lead=lead)
