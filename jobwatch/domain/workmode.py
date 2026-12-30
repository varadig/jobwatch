"""Remote, hybrid or on-site: the rules that read it from a posting, and why it is unknown."""
import re

from jobwatch.i18n import _
from jobwatch.models import SOURCES_INFO

WT_LINKEDIN = {"2": "remote", "3": "hybrid", "1": "onsite"}


# Work-mode wording in the languages the postings come in (en, hu, de, fr, es, it, pl, sv, nl).
RE_HYB = re.compile(
    r"\bhybrid\w*|\bhibrid\w*|\bhybride\b|\bhíbrid[oa]\b|\bibrid[oa]\b|\bhybrydow\w*|teilweise remote|"
    r"\b\d\s*(?:-\s*\d\s*)?days?\s*(?:a|per|each)\s*week\s*(?:in|at|from)\s*(?:the|our)?\s*(?:office|studio)|"
    r"(?:in|at|from)\s*(?:the|our)\s*(?:office|studio)\s*\d\s*(?:-\s*\d\s*)?days|"
    r"\d\s*(?:-\s*\d\s*)?(?:jours?|days?)\s*(?:de\s*)?(?:télétravail|remote|home ?office)|télétravail\s*(?:partiel|possible|\d)|"
    r"possibilité de télétravail|\d\s*tage?\s*(?:pro woche\s*)?(?:im büro|vor ort|homeoffice|home office)|homeoffice[- ]möglichkeit|"
    r"home office lehetőség|heti\s*\d\s*nap|teletrabajo parcial|smart working|flexible (?:office|home) (?:days|working)", re.I)


RE_ONS = re.compile(
    r"\bon-?site\b|\bonsite\b|\bin-office\b|office-based|studio-based|fully in[- ]office|"
    r"\birodai\b|irodában|helyszíni munka|vor ort|präsenz\w*|\bsur site\b|\ben présentiel\b|présentiel|"
    r"\bpresencial\b|in sede|stacjonarn\w*|w biurze|på plats|på kontoret|op kantoor|"
    r"work(?:ing)? from (?:our|the) (?:office|studio)|relocat(?:e|ion) to|"
    r"\b(?:no|not a|not)[- ]remote\b|remote (?:work )?(?:is )?not (?:possible|available|an option|offered)|"
    r"this (?:role|position) is not remote", re.I)


RE_REM_STRONG = re.compile(
    r"fully remote|full[- ]remote|100\s*%\s*remote|remote[- ]first|\bfully distributed|work from anywhere|"
    r"remote work is possible|remote (?:position|role|job|opportunity)|work(?:ing)? remotely|"
    r"távmunka|teljesen remote|100\s*%\s*(?:télétravail|homeoffice|home office)|full télétravail|télétravail complet|"
    r"vollständig remote|komplett remote|praca zdalna|w pełni zdaln\w*|totalmente remoto|en remoto|100\s*%\s*remoto|"
    r"helt på distans|distansarbete", re.I)


RE_REM_TL = re.compile(r"\bremote\b|anywhere|home office|\bwfh\b|télétravail|zdaln\w*|remoto", re.I)


RE_NOT_REMOTE = re.compile(r"\b(?:no|not a|not)[- ]remote\b|remote (?:work )?(?:is )?not (?:possible|available|an option|offered)|"
                           r"this (?:role|position) is not remote", re.I)


def _evidence(text, m):
    a, b = max(0, m.start() - 50), min(len(text), m.end() + 50)
    return ("…" if a else "") + re.sub(r"\s+", " ", text[a:b]).strip() + ("…" if b < len(text) else "")


def classify_mode_ex(title="", location="", description=""):
    """(work mode, evidence quote). Title/location are strong signals; in the description only unambiguous
    phrases count; "no remote" style negations mean on-site."""
    tl = " ".join(x or "" for x in (title, location))
    for rx, mode in ((RE_HYB, "hybrid"), (RE_NOT_REMOTE, "onsite"), (re.compile(r"\bon-?site\b|in-office|\bonsite\b", re.I), "onsite"),
                     (RE_REM_TL, "remote")):
        m = rx.search(tl)
        if m:
            return mode, _evidence(tl, m)
    d = description or ""
    neg = RE_NOT_REMOTE.search(d)
    if neg:
        return "onsite", _evidence(d, neg)
    rem, hyb, ons = RE_REM_STRONG.search(d), RE_HYB.search(d), RE_ONS.search(d)
    if rem and not hyb:
        return "remote", _evidence(d, rem)
    if hyb:
        return "hybrid", _evidence(d, hyb)
    if ons:
        return "onsite", _evidence(d, ons)
    return "unknown", ""


def classify_mode(title="", location="", description=""):
    return classify_mode_ex(title, location, description)[0]


def norm_mode(v):
    v = (v or "").lower().replace("-", "").replace("_", "").replace(" ", "")
    return {"remote": "remote", "fully": "remote", "hybrid": "hybrid", "partially": "hybrid",
            "onsite": "onsite", "office": "onsite", "inoffice": "onsite"}.get(v)


FLEXA_MODE = {"On-site": "onsite", "Hybrid": "hybrid", "Remote-first": "remote", "Remote": "remote", "Field-based": "onsite",
              "Work from anywhere": "remote"}


FOURDAY_MODE = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on-site": "onsite", "on site": "onsite",
                "office": "onsite", "in-office": "onsite", "in office": "onsite"}


# Why a posting's work mode is not known: code -> (short text on the card, full explanation in the menu)
UNKNOWN_WHY = {
    "pending": ("még nincs ellenőrizve",
                "Még nincs ellenőrizve: a frissítés után a háttérben történik meg."),
    "li_wait": ("a LinkedIn elrejti, a szöveg még nincs letöltve",
                "A LinkedIn csak bejelentkezve mutatja a munkarendet, ezért a jobwatch számára nem olvasható. "
                "A hirdetés szövege még letöltés alatt van (a LinkedIn korlátozza a sebességet); megérkezése után ellenőrizzük."),
    "li_hidden": ("a LinkedIn elrejti, a szöveg nem írja",
                  "A LinkedIn csak bejelentkezve mutatja a munkarendet, és a hirdetés szövege sem írja "
                  "(a szabályok%s ellenőrizték). Állítsd be itt, vagy egy LinkedIn állásértesítő e-mail is hozhatja: abban szerepel."),
    "board_none": ("%s nem adja meg",
                   "%s nem adja meg a munkarendet ennél a hirdetésnél, és a szöveg sem írja (a szabályok%s ellenőrizték)."),
    "mail_none": ("az e-mail nem írja",
                  "Az értesítő e-mail nem adta meg a munkarendet, és nincs ellenőrizhető hirdetésszöveg."),
    "no_text": ("nincs hirdetésszöveg",
                "A forrás nem ad hirdetésszöveget, így nincs mit ellenőrizni."),
    "text_none": ("a szöveg nem írja",
                  "A hirdetés szövege nem adja meg a munkarendet (a szabályok%s ellenőrizték)."),
}


def unknown_reason(r):
    """(short, long) reason why the work mode of r is unknown."""
    note = r.get("mode_note") or ""
    code, _sep, extra = note[1:].partition("|") if note.startswith("?") else ("", "", "")
    linkedin = (r.get("urlkey") or "").startswith("li:") or r.get("source") == "linkedin"
    if not code:  # not checked yet: say what it is waiting for
        code = "li_wait" if linkedin and not (r.get("description") or "") else "pending"
    by = {"claude": _(" és a Claude"), "claude_off": _("; a Claude ki van kapcsolva a Beállításokban"), "no_key": _("; nincs AI-kulcs"),
          "claude_error": _("; a Claude nem volt elérhető"), "": ""}.get(extra, "")
    board = SOURCES_INFO.get(r.get("source"), (r.get("source") or "",))[0]
    short, long_ = (_(x) for x in UNKNOWN_WHY.get(code, UNKNOWN_WHY["pending"]))
    if code == "board_none":
        return short % board, long_ % (board, by)
    return short, (long_ % by) if "%s" in long_ else long_


def mode_why(r):
    src, note = r.get("mode_src") or "", r.get("mode_note") or ""
    if src == "manual":
        return _("Te állítottad be.")
    if src in ("source", "page"):
        return "Pontos adat: %s." % (note or _("a forrásból"))
    if src == "text":
        return _("A hirdetés szövegéből: %s") % note
    if src == "claude":
        return _("A Claude olvasta ki a hirdetésből: %s") % note
    if (r.get("work_mode") or "unknown") == "unknown":
        long_ = unknown_reason(r)[1]
        return long_ if _("Állítsd be itt") in long_ else long_ + _(" Itt beállíthatod.")
    return _("A hirdetés szövegéből.")
