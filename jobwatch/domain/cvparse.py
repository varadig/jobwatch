"""A CV's plain text to the profile structure without a language model. It is a best guess: the user checks the
result in the editor before saving."""
import re

SECTIONS = {
    "summary": ("summary", "profile", "about me", "about", "professional summary", "összefoglaló", "profil",
                "bemutatkozás", "rólam", "zusammenfassung"),
    "experience": ("experience", "work experience", "professional experience", "employment", "employment history",
                   "work history", "tapasztalat", "szakmai tapasztalat", "munkatapasztalat", "munkahelyek", "berufserfahrung"),
    "education": ("education", "tanulmányok", "iskolai végzettség", "végzettség", "képzettség", "ausbildung"),
    "skills": ("skills", "technical skills", "core skills", "competencies", "készségek", "szakmai ismeretek",
               "kompetenciák", "ismeretek", "kenntnisse"),
    "languages": ("languages", "language skills", "nyelvek", "nyelvismeret", "nyelvtudás", "sprachen"),
    "objective": ("objective", "career objective", "célkitűzés", "célok"),
}
_HEADINGS = {name: key for key, names in SECTIONS.items() for name in names}

_MONTH = r"(?:(?:jan|feb|már|mar|ápr|apr|máj|may|jún|jun|júl|jul|aug|szep|sep|okt|oct|nov|dec)[a-záéíóöőúüű]*\.?\s*)?"
_DATE = _MONTH + r"(?:\d{1,2}[./])?(?:19|20)\d\d(?:[./]\s?\d{1,2}\.?)?\.?"
_END = r"(?:%s|present|current|now|today|jelenleg|napjainkig|folyamatban|heute)" % _DATE
PERIOD_RE = re.compile(r"(?<!\d)%s\s*(?:[-–—]|\bto\b)\s*%s" % (_DATE, _END), re.I)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<![\w.])\+?\d[\d ()/.-]{7,}\d")
LINKEDIN_RE = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[^\s|,;]+", re.I)
URL_RE = re.compile(r"(?:https?://|www\.)[^\s|,;]+", re.I)
BULLET_RE = re.compile(r"^\s*(?:[•●▪◦‣*·]|[-–]\s|\d{1,2}[.)]\s)\s*")


def _heading(line):
    return _HEADINGS.get(line.strip().rstrip(":").strip().lower())


def _url(value):
    return value if value.lower().startswith("http") else "https://" + value


def _contact(text):
    email, linkedin = EMAIL_RE.search(text), LINKEDIN_RE.search(text)
    phone = next((m.group(0).strip() for m in PHONE_RE.finditer(text)
                  if not PERIOD_RE.search(m.group(0)) and 8 <= len(re.sub(r"\D", "", m.group(0))) <= 15), "")
    site = next((m.group(0) for m in URL_RE.finditer(text) if "linkedin.com" not in m.group(0).lower()), "")
    return {"phone": phone, "email": email.group(0) if email else "", "location": "",
            "linkedin": _url(linkedin.group(0)) if linkedin else "", "portfolio": _url(site) if site else ""}


def _split(lines):
    """(the lines above the first section heading, {section: its lines})."""
    head, sections, cur = [], {}, None
    for line in lines:
        key = _heading(line)
        if key:
            cur = key
            sections.setdefault(cur, [])
        elif cur:
            sections[cur].append(line)
        else:
            head.append(line)
    return head, sections


def _rest(line):
    return PERIOD_RE.sub("", line).strip(" |,·()-–—")


def _entries(lines):
    """A date range starts an entry; the rest of its line, or the short lines right before it, name it."""
    dated = [i for i, line in enumerate(lines) if PERIOD_RE.search(line)]
    if not dated:
        items = [BULLET_RE.sub("", x) for x in lines]
        return [_entry("Experience", "", "", items)] if items else []
    starts = []
    for n, i in enumerate(dated):
        floor = dated[n - 1] + 1 if n else 0
        first = i
        for j in range(i - 1, max(i - 1 - (0 if _rest(lines[i]) else 2), floor - 1), -1):
            if BULLET_RE.match(lines[j]) or len(lines[j]) > 80 or lines[j].endswith("."):
                break
            first = j
        starts.append(first)
    out = []
    for n, (start, i) in enumerate(zip(starts, dated)):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        names = list(lines[start:i])
        if _rest(lines[i]):
            names += [p.strip() for p in re.split(r"\s+[–—·]\s+|\s+-\s+", _rest(lines[i])) if p.strip()]
        body = lines[i + 1:end]
        if not names and body:
            names, body = [body[0]], body[1:]
        out.append(_entry(names[0] if names else "Experience", ", ".join(names[1:]), PERIOD_RE.search(lines[i]).group(0),
                          [BULLET_RE.sub("", x) for x in body]))
    return out


def _entry(heading, role, period, bullets):
    return {"heading": heading, "role": role, "period": period, "intro": "", "bullets": bullets,
            "projects": [], "links": []}


def _skills(lines):
    groups, loose = [], []
    for line in lines:
        line = BULLET_RE.sub("", line)
        name, colon, rest = line.partition(":")
        items = [x.strip() for x in re.split(r"[,;|•·]", rest if colon else line) if x.strip()]
        if colon and items:
            groups.append({"group": name.strip(), "items": items})
        else:
            loose += items
    if loose:
        groups.append({"group": "Skills", "items": loose})
    return groups


def parse_profile(text):
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    head, sections = _split(lines)
    plain = [x for x in head if not (EMAIL_RE.search(x) or URL_RE.search(x) or LINKEDIN_RE.search(x) or PHONE_RE.search(x))
             and x.lower() not in ("cv", "resume", "curriculum vitae", "önéletrajz", "lebenslauf")]
    name = plain[0] if plain else ""
    after = plain[1:]
    if not sections:   # no headings at all: keep every line, as experience
        sections = {"experience": after[1:]}
        after = after[:1]
    experience = _entries(sections.get("experience", []))
    education = sections.get("education", [])
    if education:
        entries = _entries(education)
        if not any(PERIOD_RE.search(x) for x in education):
            entries[0]["heading"] = "Education"
        experience += entries
    return {"name": name, "headline": after[0] if after else "", "contact": _contact("\n".join(lines)),
            "summary": " ".join(sections.get("summary") or after[1:]), "skills": _skills(sections.get("skills", [])),
            "experience": experience, "languages": ", ".join(BULLET_RE.sub("", x) for x in sections.get("languages", [])),
            "objective": " ".join(sections.get("objective", []))}
