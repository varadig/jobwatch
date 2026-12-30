"""The Settings page."""
import json

from jobwatch.i18n import _
from jobwatch.config import config_store
from jobwatch.domain.scoring import DESC_MAX, SCORING_KINDS
from jobwatch.llm import claude_executable, subscription_allowed
from jobwatch.models import FETCHED_SOURCES, SOURCES_INFO, WORK_MODES
from jobwatch.services.presets import active_set, preset_label, template_presets
from jobwatch.services.refresh import search_pending
from jobwatch.sources.registry import OPTIONAL_BOARDS, SEARCH_FILTERABLE
from jobwatch.util.text import e
from jobwatch.web.components import page, script, search_box, ui_field, ui_sec, ui_toggle, wm_html
from jobwatch.web.views.sources import custom_sources_card

SETTINGS_NAV = (("presets", "Keresési profilok"), ("notify", "Értesítések"), ("search", "Álláskeresés"), ("own", "Saját források"),
                ("mail", "E-mailes állások"), ("scoring", "Pontozás"), ("ai", "AI-modellek"), ("general", "Általános"),
                ("danger", "Karbantartás"))


def preset_rows(cfg, active):
    """One line per saved or active preset: which one is edited, whether it is searched, and its actions."""
    mine = sorted(cfg.get("presets") or {})
    act_set = active_set(cfg)
    shown = act_set + [n for n in mine if n not in act_set]

    def pb(name, key, label, title, cls="btn", extra=""):
        return ('<button type="submit" class="%s" formaction="/preset" formnovalidate name="%s" value="%s" aria-label="%s"%s>%s</button>'
                % (cls, name, e(key), e(title), extra, label))
    rows = []
    for k in shown:
        label = e(preset_label(k))
        on = k in act_set
        state = []
        if k == active:
            state.append(_("Szerkesztés alatt"))
        state.append(_("aktív keresés") if on else _("mentett keresés"))
        btns = []
        if on:
            btns.append(pb("preset_remove", k, _("✓ Aktív"), _("Kikapcsolás: %s") % preset_label(k), "btn btn-primary",
                           ' aria-pressed="true"') if len(act_set) > 1 else _('<span class="tag">Aktív</span>'))
        else:
            btns.append(pb("preset_add", k, _("Aktiválás"), _("Aktiválás: %s") % preset_label(k), "btn", ' aria-pressed="false" data-add'))
        if len(act_set) > 1 or not on:
            btns.append(pb("preset_only", k, _("Csak ez"), _("Csak ezzel keressen: %s") % preset_label(k)))
        if k != active:
            btns.append(pb("preset_edit", k, _("Szerkesztés"), _("Szerkesztés: %s") % preset_label(k)))
            if k in mine:
                btns.append(pb("preset_del", k, _("Törlés"), _("Törlés: %s") % preset_label(k), "btn btn-danger",
                               _(' data-confirm="Végleg törlöd a(z) „%s” keresési profilt?" data-ok="Törlés" data-danger') % label))
        rows.append('<div class="record"><div class="grow"><b>%s</b><small>%s</small></div><div class="bar">%s</div></div>' % (
            label, " · ".join(state), "".join(btns)))
    return "".join(rows) or _('<p class="muted">Még nincs mentett profil.</p>')


def settings_page(flash=""):
    with config_store.lock:
        cfg = config_store.load()
    n, m = cfg["ntfy"], cfg["email"]
    active = cfg.get("active_preset") or ""
    editing = (_('<b>Szerkesztett keresés: %s</b>%s. ') % (e(preset_label(active)), _(" (sablon: mentéskor saját másolat készül)")
                                                        if active.startswith("tpl:") else "")) if active else ""
    chk = lambda b: " checked" if b else ""
    sub = "%s/%s" % (n["server"].rstrip("/"), n["topic"])
    check = lambda name, on, label: '<label class="check"><input type="checkbox" class="checkbox" name="%s"%s> %s</label>' % (
        name, chk(on), label)
    box = lambda k: check("src_%s" % k, cfg["sources"].get(k), e(_(SOURCES_INFO[k][0])))
    src_boxes = "".join(box(k) for k in FETCHED_SOURCES if k not in OPTIONAL_BOARDS)
    board_boxes = "".join(box(k) for k in OPTIONAL_BOARDS)
    modes = "".join(check("nwm_%s" % k, k in cfg.get("notify_work_modes", ["remote", "unknown"]), wm_html(k)) for k in WORK_MODES)
    filt = "".join('<option value="%s"%s>%s</option>' % (k, " selected" if k == cfg.get("default_work_filter", "remote_unknown") else "", l)
                   for k, l in (("remote", _("Távmunka")), ("remote_unknown", _("Távmunka + ismeretlen")),
                                ("remote_hybrid", _("Távmunka + hibrid")), ("all", _("Minden munkarend"))))
    filt_boxes = "".join(check("sf_%s" % k, (cfg.get("search_filter") or {}).get(k), e(_(SOURCES_INFO[k][0]))) for k in SEARCH_FILTERABLE)
    set_badge = lambda on: _('<span class="tag">beállítva</span>') if on else ""
    secret = lambda name, label, on, holder, help_="": (
        '<div class="field"><label for="%s">%s %s</label><input class="input" id="%s" type="password" name="%s" placeholder="%s" '
        'autocomplete="new-password">%s</div>') % (name, label, set_badge(on), name, name, holder,
                                                   '<span class="help">%s</span>' % help_ if help_ else "")

    def ta(name, label, val, rows, help_="", wide=True):
        return '<div class="field%s"><label for="%s">%s</label><textarea class="textarea ui-mono" id="%s" name="%s" rows="%d">%s</textarea>%s</div>' % (
            " wide" if wide else "", name, label, name, name, rows, e(val),
            ('<span class="help">%s</span>' % help_) if help_ else "")

    def test(what, label):
        return '<button class="btn" formaction="/test" name="what" value="%s">%s</button>' % (what, label)

    notify = ui_sec("notify", _("Értesítések"), _("Ide érkeznek az új, releváns hirdetések. A próbagombok előbb mentik az oldalt."),
        _('<h3 class="ui-h3">Push értesítés (ntfy)</h3><div class="form">')
        + ui_toggle("ntfy_enabled", _("Push értesítések küldése"), n.get("enabled"))
        + _('<div class="wide"><ol class="ui-steps"><li>Telepítsd az <b>ntfy</b> alkalmazást a telefonodra (App Store / Play Áruház).</li>'
          '<li>Az alkalmazásban: „+” → Feliratkozás a témára → <code>%s</code> (kiszolgáló: %s).</li>'
          '<li>Nyomd meg lent a „Mentés és próba push” gombot.</li></ol>'
          '<span class="help">A téma neve jelszóként működik: aki ismeri, olvashatja az értesítéseket. '
          'Feliratkozás: <a href="%s" target="_blank" rel="noopener">%s</a></span></div>') % (e(n["topic"]), e(n["server"]), e(sub), e(sub))
        + ui_field("ntfy_server", _("ntfy kiszolgáló"), n["server"]) + ui_field("ntfy_topic", _("Téma neve"), n["topic"])
        + '</div><h3 class="ui-h3">E-mail</h3><div class="form">'
        + ui_toggle("email_enabled", _("E-mail értesítések küldése"), m.get("enabled"),
                    _("Gmailhez <b>alkalmazásjelszó</b> kell (Google-fiók → Biztonság → Kétlépcsős azonosítás → Alkalmazásjelszavak), "
                    "nem a rendes jelszavad."))
        + ui_field("smtp_host", _("SMTP-kiszolgáló"), m["smtp_host"]) + ui_field("smtp_port", "Port", m["smtp_port"], "number")
        + ui_field("smtp_user", _("Felhasználó (e-mail-cím)"), m["username"], "email")
        + secret("smtp_pass", _("Jelszó"), m.get("password"), _("Üresen megmarad"))
        + ui_field("email_to", _("Címzett"), m["to"], "email", _("Üresen: a feladó saját címe."))
        + _('</div><h3 class="ui-h3">Mikor értesítsen</h3><div class="form">')
        + ui_field("notify_min_score", _("Értesítési ponthatár"), cfg["notify_min_score"], "number",
                   _("Legalább ennyi pontos hirdetésről jön értesítés."))
        + _('<fieldset><legend><b>Munkarendek</b></legend><div class="checks">%s</div>'
          '<span class="help">A be nem jelöltekről nem jön értesítés.</span></fieldset></div>') % modes,
        test("ntfy", _("Mentés és próba push")) + test("email", _("Mentés és próbalevél")))

    search = ui_sec("search", _("Álláskeresés"), editing + _("Mely oldalakon keressen, és milyen gyakran."),
        _('<div class="form"><fieldset class="wide"><legend><b>Források</b></legend><div class="checks">%s</div></fieldset>') % src_boxes
        + (_('<fieldset class="wide"><legend><b>Opcionális állásportálok</b></legend><div class="checks">%s</div><span class="help">Ingyenes, '
           'nyilvános portálok, kapcsold be, amelyik kell. A minden szakmát listázók csak a keresőkifejezésre illő hirdetéseket tartják '
           'meg. A Remote Game Jobs és a Work With Indies játékipari állásokhoz való.</span></fieldset>') % board_boxes)
        + ui_field("interval", _("Frissítés (percenként)"), cfg["interval_minutes"], "number", _("Legalább 15."), ' min="15"')
        + _('<div class="field"><label class="check"><input type="checkbox" class="toggle toggle-primary" name="mode_claude"%s> Munkarend '
          'felismerése AI-val, ha a szabályok nem döntenek</label><span class="help">Először az állásoldal adatai és a hirdetés szövege '
          'döntenek; az AI csak a még ismeretleneket olvassa, hirdetésenként kb. ¼ cent. Kézzel mindig beállítható.</span></div>')
          % chk(cfg.get("mode_claude", True))
        + ta("search_terms", _("Mit keressen"), "\n".join(cfg.get("search_terms") or []), 7,
             _("Soronként egy: kulcsszavak, opcionálisan <code>| helyszín</code> (pl. <code>unity | Hungary</code>). Minden forrás ezt "
             "használja: a LinkedIn, a Remotive és a Flexa ezzel keres, a lent bejelölt oldalak pedig csak azt tartják meg, amiben a "
             "sor minden szava szerepel. LinkedIn: az utolsó 7 nap hirdetései."))
        + ta("search_locations", _("Alaphelyek (LinkedIn)"), "\n".join(cfg.get("search_locations") or []), 3,
             _("A helyszín nélküli sorokhoz, soronként egy: pl. <code>European Union</code>, <code>Hungary</code>, "
             "<code>Worldwide</code>. Minden ilyen sort mindegyikben megkeresünk, ezért legyen rövid a lista."), wide=False)
        + _('<fieldset><legend><b>Forrásonkénti szűrés</b></legend><div class="checks">%s</div><span class="help">Ezek az oldalak minden '
          'állásukat listázzák. Vedd ki a pipát egy kézzel válogatott listánál (pl. játékstúdiók), ahol a pozíciónevek változatosak; a '
          'pontozás így is rangsorolja őket.</span></fieldset>') % filt_boxes
        + ta("studios", _("Céges állásoldalak"), "\n".join(cfg.get("studios") or []), 6,
             _("Soronként egy: <code>ashby|lever|greenhouse|bamboohr|smartrecruiters | azonosító | név</code>."))
        + ta("rss_feeds", _("RSS-csatornák"), "\n".join(cfg.get("rss_feeds") or []), 3, _("Soronként egy URL.")) + '</div>')

    own = ui_sec("own", _("Saját források"), _("Bármely más állásoldal, ha kell, belépéssel."),
                 custom_sources_card(cfg), test("custom", _("Mentés és saját források tesztje")))

    ms = cfg.get("mail_source") or {}
    mail = ui_sec("mail", _("E-mailes állások"), _("Azokhoz az oldalakhoz, amelyek csak e-mailben küldik az állásokat, vagy nem "
                  "automatizálható belépést kérnek (Jack &amp; Jill, LinkedIn állásértesítő, Indeed, Glassdoor…): a jobwatch ezeket a "
                  "leveleket olvassa a postafiókodból. Csak olvas: semmit nem jelöl olvasottnak, nem mozgat és nem töröl. A forrást az "
                  "Álláskeresés → Források alatt kapcsold be."),
        '<div class="form">'
        + ta("mail_senders", _("Figyelt feladók"), "\n".join(ms.get("senders") or []), 4,
             _("Soronként egy: cím vagy csak a domain, pl. <code>jackandjill.ai</code> vagy <code>jobalerts-noreply@linkedin.com</code>."))
        + ui_field("mail_days", _("Visszamenőleg (nap)"), ms.get("days", 7), "number", _("Csak az utolsó napok levelei."), ' min="1" max="60"')
        + _('<div class="field"><label class="check"><input type="checkbox" class="toggle toggle-primary" name="mail_use_claude"%s> Az '
          'e-maileket AI-modell olvassa</label><span class="help">Pontosabb (pozíció, cég, hely) bármilyen formátumban; levelenként kb. '
          '1 cent, minden levél egyszer. Kikapcsolva csak a hirdetésnek látszó hivatkozások, ingyen.</span></div>')
          % chk(ms.get("use_claude", True))
        + _('<p class="muted wide">Postafiók: alapból az Értesítések alatti e-mail-fiók (Gmailnél ugyanaz az alkalmazásjelszó jó; az IMAP '
          'alapból be van kapcsolva). Csak más postafiókhoz töltsd ki.</p>')
        + ui_field("mail_imap_host", _("IMAP-kiszolgáló"), ms.get("imap_host", "imap.gmail.com"))
        + ui_field("mail_imap_port", _("IMAP-port"), ms.get("imap_port", 993), "number")
        + ui_field("mail_folder", _("Mappa"), ms.get("folder", "INBOX"), help_=_("Gmail-címkénél a címke neve."))
        + ui_field("mail_user", _("Fiók (üres: az e-mail-fiók)"), ms.get("username", ""), "email")
        + secret("mail_pass", _("Alkalmazásjelszó"), ms.get("password"), _("Üresen: az e-mail-fióké")) + '</div>',
        test("mail", _("Mentés és e-mailes források tesztje")))
    own += mail

    tpls = template_presets()
    every = sorted(cfg.get("presets") or {}) + ["tpl:" + name for name in tpls]
    act_set = active_set(cfg)
    add_opts = "".join('<option value="%s">%s</option>' % (e(k), e(preset_label(k))) for k in every if k not in act_set)
    presets = ui_sec("presets", _("Keresési profilok"), _("A profil egy mentett keresés: kifejezések, helyek, szűrők, pontozási címkék és "
                     "ponthatár. Az aktív profilok együtt keresnek és pontoznak: minden hirdetést mindegyik külön pontoz, a legjobb "
                     "számít (a lista mutatja, melyik). Az itt lévő gombok előbb mentik az oldalt."),
        _('<div>%s</div><div class="form" style="margin-top:16px">'
        '<div class="field wide"><label for="combo_add">Sablon vagy mentett profil bekapcsolása</label><div class="bar">'
        '<select class="select grow" id="combo_add" name="preset_add"><option value="">Válassz…</option>%s</select>'
        '<button type="submit" class="btn" id="combo_add_btn" formaction="/preset" formnovalidate name="preset_do" value="add">'
        'Aktiválás</button></div></div>'
        '<div class="field wide"><label for="preset_name">A jelenlegi beállítások mentése új profilként</label><div class="bar">'
        '<input class="input grow" id="preset_name" name="preset_name" maxlength="60" placeholder="Név">'
        '<button class="btn" formaction="/preset" name="preset_do" value="save" formnovalidate>Mentés újként</button></div>'
        '<span class="help">Ez lesz a szerkesztett profil; az előző az utolsó mentett beállításaival marad. Létező név felülíródik.'
        '</span></div></div>') % (preset_rows(cfg, active), add_opts))

    sc = cfg.get("scoring") or {}
    chips = lambda kind, label, help_: (
        '<div class="field wide"><label for="sc_%s">%s</label><textarea class="textarea ui-mono chips-src" id="sc_%s" name="sc_%s" '
        'rows="4" data-kind="%s">%s</textarea><span class="help">%s</span></div>' % (
            kind, label, kind, kind, kind, e("\n".join(sc.get(kind) or [])), help_))
    scoring = ui_sec("scoring", _("Pontozás"), editing + _("Mondd meg, mi érdekel, a legfontosabbal kezdve: a sorrend adja a pontot. Húzd a "
                     "címkét vagy használd a nyilakat; Enterrel adhatsz hozzá. A <code>unity / unity3d</code> egynek számít (azonos "
                     "jelentésű szavak). Mentéskor minden hirdetést újrapontozunk."),
        '<div class="form">'
        + chips("must", _("Kötelező kifejezések (cím vagy leírás)"), _("Legalább egynek szerepelnie kell a címben vagy a leírásban, "
                "különben a hirdetés rejtve marad. Üresen nincs követelmény."))
        + chips("interests", _("Ami érdekel (pozíciónév)"), _("Helyezés szerint: +6, +5, +4, +4, +3, +3, +2, +2, +2, utána +1."))
        + chips("desc", _("Plusz pont, ha a leírás említi"), _("+3, +2, utána +1; összesen legfeljebb +%d. Nem számít újra, ha a címben "
                "már szerepel.") % DESC_MAX)
        + chips("less", _("Kevésbé releváns (pozíciónév)"), _("Egyenként &minus;3: még listázzuk, ha a többi illik."))
        + chips("never", _("Nem nekem való (pozíciónév)"), _("Egyenként &minus;8: elrejti a hirdetést."))
        + chips("loc_good", _("Előnyben részesített helyek"), _("+3, +2, utána +1; csak ahol a pozíciónév illik (4+ pont)."))
        + chips("loc_bad", _("Kerülendő helyek"), _("Egyenként &minus;5."))
        + _('<div class="field wide"><label for="score_try">Próba pozíciónév</label><input class="input" id="score_try" type="text" '
          'placeholder="pl. Senior Product Designer" autocomplete="off"><span class="help" id="score_try_out" aria-live="polite">'
          'A pontszám címre eső része a fenti címkékkel (mentés előtt is).</span></div>')
        + ui_field("min_score", _("Lista alsó ponthatára"), cfg["min_score"], "number", _("Az ez alattiak alapból rejtve."))
        + _('<div class="field"><label for="default_work_filter">Alapértelmezett munkarend-szűrő</label><select class="select" '
          'id="default_work_filter" name="default_work_filter">%s</select></div></div>') % filt)

    ai = cfg.get("llm") or {}
    pick = lambda value, current, label: '<option value="%s"%s>%s</option>' % (value, " selected" if value == current else "", label)
    primary = ai.get("primary") if ai.get("primary") in ("deepseek", "anthropic") else "deepseek"
    claude_access = ""
    if subscription_allowed():
        claude_access = (
            _('<div class="field"><label for="llm_claude">A Claude fizetési módja</label><select class="select" id="llm_claude" name="llm_claude">%s%s</select>'
            '<span class="help">Előfizetés: a Claude Pro vagy Max csomagod, az ezen a gépen telepített és bejelentkezett Claude Code-on át '
            '(<span class="ui-mono">claude auth login</span>). Ekkor az Anthropic API-kulcsot nem használjuk; „Elsőként: Claude” mellett a '
            'DeepSeeket sem. A csomag használati korlátait osztja.%s</span></div>') % (
                pick("api", ai.get("claude", "api"), _("API-kulcs")), pick("subscription", ai.get("claude", "api"), _("Előfizetés")),
                "" if claude_executable() else _(" <b>A „claude” parancs nem található.</b>")))
    ai_sec = ui_sec("ai", _("AI-modellek"), _("Ez írja a személyre szabott önéletrajzokat, kísérőleveleket és toborzói üzeneteket, és olvassa "
                    "az állásértesítő és interjús e-maileket, hirdetéseket. Nem kötelező: kulcs nélkül is gyűjt, pontoz, értesít, és a "
                    "profilodból meg sablonokból készít dokumentumot. Ha van DeepSeek-kulcs, elsőként azt használjuk, a Claude a tartalék "
                    "(vagy fordítva: lent választható). A kulcsok ezen a gépen maradnak."),
        '<div class="form">'
        + secret("deepseek_api_key", _("DeepSeek API-kulcs"), cfg.get("deepseek_api_key"), _("Üresen megmarad"),
                 _('Olcsó és gyors; egy önéletrajz kb. 1 cent. Kulcs: <a href="https://platform.deepseek.com/api_keys" target="_blank" '
                 'rel="noopener">platform.deepseek.com → API keys</a>, és tölts fel kevés egyenleget.'))
        + secret("anthropic_api_key", _("Anthropic (Claude) API-kulcs"), cfg.get("anthropic_api_key"), _("Üresen megmarad"),
                 _('A tartalék, és az egyetlen, amely tud keresni a weben (cégkutatás interjúhoz). Egy önéletrajz kb. 5–15 cent. '
                 '<a href="https://console.anthropic.com/settings/keys" target="_blank" rel="noopener">console.anthropic.com → API Keys</a>.'))
        + _('%s<div class="field"><label for="llm_primary">Elsőként válaszol</label><select class="select" id="llm_primary" name="llm_primary">%s%s</select>'
          '<span class="help">Ha hibázik (nincs egyenleg, rossz válasz), a másikat kérdezzük.</span></div>'
          '<div class="field"><label for="deepseek_model">DeepSeek-modell</label><select class="select" id="deepseek_model" name="deepseek_model">%s%s</select>'
          '<span class="help">A deepseek-chat a mindennapos; a deepseek-reasoner tovább gondolkodik, lassabb és drágább.</span></div></div>') % (
              claude_access, pick("deepseek", primary, "DeepSeek"), pick("anthropic", primary, "Claude"),
              pick("deepseek-chat", ai.get("deepseek_model", "deepseek-chat"), "deepseek-chat"),
              pick("deepseek-reasoner", ai.get("deepseek_model", "deepseek-chat"), "deepseek-reasoner")),
        test("llm", _("Mentés és AI-kapcsolat tesztje")))

    general = ui_sec("general", _("Általános"), "",
        '<div class="form">' + ui_field("public_url", _("Az alkalmazás webcíme"), cfg.get("public_url", ""), "url",
                                        _("Az értesítésekben lévő hivatkozáshoz."), wide=True) + _('</div>'
        '<h3 class="ui-h3">Megjelenés</h3><div class="bar js-only" role="group" aria-label="Téma">'
        '<button type="button" class="btn" data-theme-set="light">☀ Világos</button>'
        '<button type="button" class="btn" data-theme-set="dark">☾ Sötét</button></div>'
        '<p class="muted">A böngésző megjegyzi a választást. A nyomtatott PDF színei ettől függetlenek.</p>'))

    danger = ui_sec("danger", _("Karbantartás"), "",
        _('<div class="record"><div class="grow"><b>Gyorsítótár ürítése</b><small>Törli a talált hirdetéseket; a beállítások, a profil, az '
        'önéletrajzok és a dokumentumok megmaradnak, és amelyik állásra készült önéletrajz, „Jelentkeztem” állapotban a listán marad. '
        'A következő frissítés nulláról indul.</small></div>'
        '<button type="button" class="btn btn-danger" onclick="document.getElementById(\'clear_dlg\').showModal()">'
        'Gyorsítótár ürítése…</button></div>'))

    nav = "".join('<a class="pick" href="#%s">%s</a>' % (a, _(l)) for a, l in SETTINGS_NAV)
    body = (_('%s<div class="ui-layout tabbed"><nav class="ui-side" aria-label="Beállításcsoportok">%s</nav><div>'
            '<form method="post" action="/settings" id="settings">%s%s%s%s%s%s%s'
            '<input type="hidden" name="next" id="settings_next" value="">'
            '<div class="ui-savebar"><span class="muted" id="savebar_note" aria-live="polite">A mentés újrapontozza az állásokat.</span>'
            '<div class="bar"><button type="button" class="btn" id="settings_reset">Elvetés</button>'
            '<button class="btn btn-primary" id="settings_save">Mentés</button></div></div></form>%s</div></div>'
            '<dialog id="leave_dlg" class="modal" aria-labelledby="leave_h"><div class="modal-box"><h2 id="leave_h">Mented a '
            'módosításokat?</h2><p id="leave_what"></p><p id="leave_search" class="muted" hidden>A keresés megváltozott: mentéskor az '
            'eddig talált hirdetések törlődnek, és az új beállításokkal újra keresünk (megmarad: a mentett, jelentkezett és rejtett '
            'hirdetések, a CV-vel vagy megkereséssel rendelkezők, az e-mailes és a kézzel hozzáadottak).</p><div class="bar">'
            '<button type="button" class="btn" id="leave_stay">Maradok</button><button type="button" class="btn" id="leave_discard">'
            'Nem mentem</button><button type="button" class="btn btn-primary" id="leave_save">Mentés</button></div></div>'
            '<form method="dialog" class="modal-backdrop"><button aria-label="Bezárás" tabindex="-1"></button></form></dialog>')) % (
        search_box(".ui-layout section.ui-section", "", _("Keresés a beállításokban"), ".form > .field, .form > fieldset, .record"),
        nav, presets, notify, search, own, scoring, ai_sec, general, danger)
    return page(_("Beállítások"), body + '<script type="application/json" id="jw_scoring">%s</script>' % json.dumps(
        {k: {"t": list(t), "rest": r} for k, (t, r) in SCORING_KINDS.items()}) + script("scoring-chips") + script("settings"),
        flash if not search_pending(cfg) or _("Ment") in flash else
        (flash + " " if flash else "") + _("A keresési beállítások változtak: a Mentés gombig semmit nem kérünk le."))
