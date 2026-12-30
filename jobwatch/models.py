"""Domain constants shared by the layers: statuses, work modes, source catalogue."""

SOURCES_INFO = {
    "linkedin": ("LinkedIn", "https://www.linkedin.com/jobs/"),
    "meetfrank": ("MeetFrank", "https://meetfrank.com/latest-remote-jobs-in-meetfrankcom"),
    "4dayweek": ("4dayweek.io", "https://4dayweek.io/"),
    "flexa": ("Flexa", "https://flexa.careers/"),
    "remotive": ("Remotive (kiegészítő)", "https://remotive.com/"),
    # optional boards (off until switched on in Settings)
    "remoteok": ("Remote OK", "https://remoteok.com/"),
    "weworkremotely": ("We Work Remotely", "https://weworkremotely.com/"),
    "himalayas": ("Himalayas", "https://himalayas.app/jobs"),
    "jobicy": ("Jobicy", "https://jobicy.com/"),
    "builtin": ("Built In", "https://builtin.com/jobs/remote"),
    "workingnomads": ("Working Nomads", "https://www.workingnomads.com/jobs"),
    "arbeitnow": ("Arbeitnow (EU, főleg Németország)", "https://www.arbeitnow.com/"),
    "remotegamejobs": ("Remote Game Jobs", "https://remotegamejobs.com/"),
    "workwithindies": ("Work With Indies", "https://www.workwithindies.com/"),
    "studios": ("Céges állásoldalak", ""),
    "rss": ("Saját RSS-csatornák", ""),
    "custom": ("Saját források", ""),
    "mail": ("E-mailes értesítők", ""),
    "manual": ("Kézzel hozzáadott", ""),
}

FETCHED_SOURCES = [k for k in SOURCES_INFO if k != "manual"]

UNSUPPORTED = [
    ("HiringCafe", "https://hiringcafe.com/", "A Cloudflare blokkolja az automatikus lekérést (403)"),
    ("JobLeads", "https://www.jobleads.com/", "A Cloudflare blokkolja az automatikus lekérést (403)"),
    ("Cord", "https://cord.com/", "JavaScript-alkalmazás, böngésző nélkül nem olvasható"),
    ("Jack & Jill", "https://app.jackandjill.ai/", "Bejelentkezéshez kötött"),
    ("Céges karrieroldalak", "", "Nincs nyilvános API: nézd meg kézzel, vagy vedd fel a céges állásoldalt a listára"),
]

# Your decisions on postings (hidden, saved, applied, seen) are kept apart from the job cache, keyed by the posting's id,
# link and title + company: after a cache reset or a new search the same posting, from any source, gets them back.
KEPT_STATUSES = ("hidden", "saved", "applied", "seen")

WORK_MODES = {"remote": "Távmunka", "hybrid": "Hibrid", "onsite": "Iroda", "unknown": "Ismeretlen munkarend"}

INTERVIEW_STATUS = {"planned": "Tervezett", "done": "Lezárt", "cancelled": "Lemondott"}

STATUS_LABEL = {"new": "Új", "seen": "Megnézett", "saved": "Mentett", "applied": "Jelentkeztem", "hidden": "Rejtett"}
