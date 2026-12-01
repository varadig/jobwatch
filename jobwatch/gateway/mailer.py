"""Sends the sign-in code through the Brevo HTTP API (free tier; a verified sender address is enough, no domain)."""
import json
import urllib.request

from jobwatch.env import log
from jobwatch.gateway import settings


def send_code(email, code):
    if not settings.BREVO_API_KEY:
        if settings.DEV_MAIL:
            log.warning("DEV_MAIL: sign-in code for %s is %s", email, code)
            return True
        log.error("No BREVO_API_KEY: cannot send the sign-in code")
        return False
    body = {"sender": {"name": settings.MAIL_FROM_NAME, "email": settings.MAIL_FROM}, "to": [{"email": email}],
            "subject": "Your jobwatch sign-in code: %s" % code,
            "textContent": "Your jobwatch sign-in code is %s\nIt works for 10 minutes. If you did not ask for it, ignore this e-mail." % code}
    req = urllib.request.Request("https://api.brevo.com/v3/smtp/email", json.dumps(body).encode(), method="POST",
                                 headers={"api-key": settings.BREVO_API_KEY, "content-type": "application/json", "accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15):
            return True
    except Exception as ex:
        log.error("Brevo send failed: %s", ex)
        return False
