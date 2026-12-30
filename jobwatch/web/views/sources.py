"""The Sources page."""
from datetime import timedelta

from jobwatch.i18n import _
from jobwatch.config import config_store
from jobwatch.db import database
from jobwatch.models import FETCHED_SOURCES, SOURCES_INFO, UNSUPPORTED
from jobwatch.services.state import STATE
from jobwatch.sources.custom import CUSTOM_TYPES
from jobwatch.tuning import tuning
from jobwatch.util.text import e
from jobwatch.util.timeutil import fmt_dt, parse_dt
from jobwatch.web.components import ic, page, progress_html

CUSTOM_TYPE_HU = {"vmp": "munka.hu VMP (találati lista URL-je)", "page": "Bármely weboldal (mintára illő hivatkozások)",
                  "rss": "RSS / Atom csatorna"}


def type_label(k):
    return _(CUSTOM_TYPE_HU.get(k) or CUSTOM_TYPES.get(k, k))


def next_run(k, s, interval):
    """When the source can be fetched again on its own (Remotive asks for at most one fetch in 6 hours)."""
    last = parse_dt(s["last_run"]) if s else None
    if not last:
        return _("a következő ütemezett frissítéskor")
    minutes = max(interval, 360) if k == "remotive" else interval
    return fmt_dt((last + timedelta(minutes=minutes)).isoformat())


def source_row(k, s, on, count, busy, interval):
    name, url = SOURCES_INFO[k]
    name = _(name)
    failed = bool(on and s and s["error"])
    if not on:
        tag, why = _('<span class="tag plain">Kikapcsolva</span>'), ""
    elif failed:
        tag = _('<span class="tag bad">%s Hiba</span>') % ic("error")
        why = _('<small class="tag bad">%s</small> <a href="/settings#%s">Javítás a beállításokban</a>') % (
            e(s["error"][:200]), {"custom": "own", "mail": "mail"}.get(k, "search"))
    else:
        tag, why = (_('<span class="tag">Működik</span>') if s else _('<span class="tag plain">Még nem futott</span>')), ""
    facts = []
    if s:
        facts.append(_("Utolsó kísérlet: %s") % e(fmt_dt(s["last_run"])))
        facts.append(_("Utolsó siker: %s") % e(fmt_dt(s["last_ok"]) or _("még nem volt")))
        facts.append(_("Lekért: %s · új: %s") % (s["found"], s["new"]))
    facts.append(_("A listában: %d") % count)
    if on:
        facts.append(_("Következő: %s") % e(next_run(k, s, interval)))
    blocked = _("Kikapcsolt forrás") if not on else _("Frissítés folyamatban") if busy else ""
    button = (_('<button class="btn" name="one" value="%s"%s>Frissítés</button>') % (
        k, ' disabled title="%s"' % blocked if blocked else "")) if on else _('<a class="btn" href="/settings#search">Beállítás</a>')
    return (_('<div class="record src"><input type="checkbox" class="checkbox" name="run_%s" aria-label="Kijelölés: %s"%s>'
            '<div class="grow"><b>%s</b><small>%s</small>%s</div><div class="bar">%s%s</div></div>')) % (
        k, e(name), "" if on else " disabled", ('<a href="%s" target="_blank" rel="noopener">%s</a>' % (e(url), e(name))) if url else e(name),
        " · ".join(facts), why, tag, button)


def custom_row(src, on, busy):
    son = on and src.get("enabled", True)
    name = e(src.get("name") or src["url"])
    blocked = _("Kikapcsolt forrás") if not son else _("Frissítés folyamatban") if busy else ""
    return (_('<div class="record src"><input type="checkbox" class="checkbox" name="run_cs_%s" aria-label="Kijelölés: %s"%s>'
            '<div class="grow"><b>%s %s</b><small>Saját forrás · %s</small></div><div class="bar">%s'
            '<button class="btn" name="one" value="cs:%s"%s>Frissítés</button></div></div>')) % (
        e(src["id"]), name, "" if son else " disabled", ic("subdirectory_arrow_right"), name, e(type_label(src.get("type"))),
        "" if son else _('<span class="tag plain">Kikapcsolva</span>'), e(src["id"]), ' disabled title="%s"' % blocked if blocked else "")


def sources_page(flash=""):
    with database.connect() as con:
        st = {r["source"]: r for r in con.execute("SELECT * FROM source_state")}
        cnt = {r["source"]: r["c"] for r in con.execute("SELECT source, COUNT(*) c FROM jobs GROUP BY source")}
    with config_store.lock:
        cfg = config_store.load()
    busy = bool(STATE["running"])
    bad, good, off = [], [], []
    for k in FETCHED_SOURCES:
        s, on = st.get(k), cfg["sources"].get(k)
        row = source_row(k, s, on, cnt.get(k, 0), busy, cfg["interval_minutes"])
        if k == "custom":   # each own source can be refreshed on its own
            row += "".join(custom_row(src, on, busy) for src in cfg.get("custom_sources") or [])
        (off if not on else bad if s and s["error"] else good).append(row)
    group = lambda title, rows, opened: ('<details class="fold"%s><summary>%s · %d</summary>%s</details>' % (
        " open" if opened else "", title, len(rows), "".join(rows))) if rows else ""
    groups = (group(_("Hibás források"), bad, True) + group(_("Működő források"), good, not bad) + group(_("Kikapcsolt források"), off, False))
    disabled = " disabled" if busy else ""
    uns = "".join('<div class="record"><div class="grow"><b>%s</b><small>%s</small></div></div>' % (
        ('<a href="%s" target="_blank" rel="noopener">%s %s</a>' % (e(u), e(n), ic("open_in_new"))) if u else e(n), e(why))
        for n, u, why in ((_(a), b, _(c)) for a, b, c in UNSUPPORTED))
    find = (_('<div class="pg-search js-only"><input class="input" type="search" data-search=".record.src, .uns .record" '
            'data-group="details.fold" placeholder="Keresés: forrás neve" aria-label="Keresés a források között">'
            '<p id="search_none" class="muted" role="status" hidden>Nincs találat.</p></div>'))
    body = (_('%s%s<form method="post" action="/run" class="panel" id="refresh"><div class="bar">'
            '<button class="btn btn-primary" name="all" value="1"%s>Összes frissítése</button>'
            '<button class="btn" name="selected" value="1"%s>Kijelöltek frissítése</button>'
            '<label class="check"><input type="checkbox" class="checkbox" data-select-all> Összes kijelölése</label>'
            '<a class="btn btn-link" href="/settings#search">Források kezelése</a></div>'
            '<p class="muted">Automatikus frissítés %d percenként (a Remotive legfeljebb 6 óránként).%s</p>'
            '<div id="src_rows" data-live>%s</div></form>'
            '<section class="panel"><h2>Kézi keresés</h2><p>Ha egy oldal nem figyelhető automatikusan, másold a hirdetés hivatkozását az '
            '<a href="/">Állások</a> oldalon a „Műveletek → Hirdetés hozzáadása” mezőbe.</p>'
            '<details class="fold"><summary>munka.hu VMP</summary><p>Keress a <a href="https://vmp.munka.hu/allas/egyszeru_kereses" '
            'target="_blank" rel="noopener">vmp.munka.hu</a> oldalon, majd a találati lista címét add meg saját forrásként: '
            '<a href="/settings#own">Saját források</a>.</p></details>'
            '<details class="fold uns"><summary>Nem támogatott oldalak</summary><p class="muted">Ezeket időnként nézd meg kézzel. '
            'Bejelentkezéshez kötött portáloknál állíts be <a href="/settings#mail">e-mailes értesítőt</a>.</p>%s</details></section>')) % (
        progress_html(), find, disabled, disabled, cfg["interval_minutes"], _(" Frissítés folyamatban.") if busy else "", groups, uns)
    select_all = ("<script>document.addEventListener('change',function(ev){if(ev.target.matches('[data-select-all]'))"
                  "document.querySelectorAll('#src_rows input[type=checkbox]:not(:disabled)').forEach(function(c){c.checked=ev.target.checked})})</script>")
    return page(_("Források"), body + select_all, flash, refresh=tuning.busy_refresh_seconds if busy else tuning.refresh_seconds, menu="")


def custom_source_fields(i, src):
    """One editable own-source block of the Settings form (i = index, "new" for the empty one)."""
    src = src or {}
    opts = "".join('<option value="%s"%s>%s</option>' % (k, " selected" if src.get("type", "vmp") == k else "", e(type_label(k)))
                   for k in CUSTOM_TYPES)
    f = lambda name, label, val, extra="", wide=False: (
        '<div class="field%s"><label for="cs_%s_%s">%s</label><input class="input" id="cs_%s_%s" name="cs_%s_%s" value="%s"%s></div>'
        % (" wide" if wide else "", i, name, label, i, name, i, name, e(val), extra))
    if i == "new":
        head = _('<h3>Új forrás</h3><p class="muted">Az URL kitöltésével veszed fel; az oldallal együtt mentődik.</p>')
    else:
        head = (_('<div class="bar between"><h3>%s</h3><div class="checks">'
                '<label class="check"><input type="checkbox" class="toggle toggle-primary" name="cs_%s_enabled"%s> Bekapcsolva</label>'
                '<label class="check"><input type="checkbox" class="checkbox" name="cs_%s_delete"> Törlés mentéskor</label></div></div>')
                % (e(src.get("name") or src.get("url", "")), i, " checked" if src.get("enabled", True) else "", i))
    return (_('<div class="sub-card">%s<input type="hidden" name="cs_%s_id" value="%s"><div class="form">'
            '<div class="field"><label for="cs_%s_type">Típus</label><select class="select" id="cs_%s_type" name="cs_%s_type">%s</select></div>'
            '%s%s%s<p class="muted wide">Belépési adatok (csak ha az oldal kéri):</p>%s%s'
            '<div class="field"><label for="cs_%s_password">Jelszó %s</label><input class="input" type="password" id="cs_%s_password" '
            'name="cs_%s_password" autocomplete="new-password" placeholder="Üresen megmarad"></div></div></div>')) % (
        head, i, e(src.get("id", "")), i, i, i, opts,
        f("name", _("Név"), src.get("name", ""), _(' placeholder="pl. munka.hu"')),
        f("url", _("URL: találati lista, weboldal vagy csatorna"), src.get("url", ""),
          ' placeholder="https://vmp.munka.hu/allas/talalatok?kulcsszo=…"', wide=True),
        f("pattern", _("Hivatkozásminta (csak „bármely weboldal” esetén)"), src.get("pattern", ""), ' placeholder="/job/"'),
        f("login_url", _("Belépési oldal (üres: a VMP alapértelmezése)"), src.get("login_url", "")),
        f("username", _("Felhasználónév"), src.get("username", ""), ' autocomplete="off"'),
        i, _('<span class="tag">beállítva</span>') if src.get("password") else "", i, i)


def custom_sources_card(cfg):
    blocks = "".join(custom_source_fields(i, s) for i, s in enumerate(cfg.get("custom_sources") or []))
    return (_('<p><b>munka.hu VMP</b>: keress a <a href="https://vmp.munka.hu/allas/egyszeru_kereses" target="_blank" '
            'rel="noopener">vmp.munka.hu</a> oldalon, és illeszd be a találati lista címét; VMP-belépéssel a munkáltató is látszik. '
            '<b>Bármely weboldal</b>: minden hivatkozás hirdetés lesz, amelynek a címe tartalmazza a mintát. A jelszavak ezen a '
            'gépen maradnak.</p><div class="col">%s%s</div><input type="hidden" name="cs_count" value="%d">')) % (
        blocks, custom_source_fields("new", None), len(cfg.get("custom_sources") or []))
