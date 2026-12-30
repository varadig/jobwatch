"""Fine-tuning values from tuning.ini: the one next to the code, then the one in the data folder (which wins).
Read once at start."""
import configparser
import os

from jobwatch.env import BASE, DATA, log

# name: (section, built-in default, smallest allowed)
SETTINGS = {
    "delay_ms": ("search", 800, 100),
    "toast_seconds": ("interface", 5, 1),
    "scroll_boost": ("interface", 0.3, 0.0),
    "scroll_friction": ("interface", 0.88, 0.0),
    "refresh_seconds": ("interface", 30, 5),
    "busy_refresh_seconds": ("interface", 3, 1),
    "jobs_shown": ("lists", 300, 1),
    "log_page": ("lists", 150, 1),
    "outreach_messages": ("lists", 200, 1),
    "outreach_postings": ("lists", 100, 1),
    "fresh_days": ("lists", 2, 0),
    "old_days": ("lists", 30, 1),
    "mail_per_run": ("background", 15, 1),
    "mail_workers": ("background", 4, 1),
    "work_mode_ai_per_run": ("background", 40, 0),
    "interview_scan_minutes": ("background", 30, 1),
    "log_retention_days": ("background", 90, 1),
    "backup_keep": ("background", 7, 1),
    "max_pdf_mb": ("limits", 10, 1),
    "max_cv_chars": ("limits", 60000, 1000),
}
LARGEST = {"scroll_friction": 0.98}   # at 1 the glide would never stop


class Tuning:
    def __init__(self, paths):
        ini = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
        for path in paths:
            try:
                ini.read(path, encoding="utf-8-sig")
            except (configparser.Error, UnicodeDecodeError) as ex:
                log.warning("%s cannot be read: %s", path, ex)
        for name, (section, default, smallest) in SETTINGS.items():
            raw = ini.get(section, name, fallback=None)
            value = default
            if raw is not None:
                try:
                    value = type(default)(raw)
                    if not smallest <= value <= LARGEST.get(name, float("inf")):
                        raise ValueError
                except ValueError:
                    log.warning("tuning.ini: %s = %r is not usable, %s is used", name, raw, default)
                    value = default
            setattr(self, name, value)


tuning = Tuning((os.path.join(BASE, "tuning.ini"), os.path.join(DATA, "tuning.ini")))
