"""Gateway settings, all from environment variables."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("JOBWATCH_GW_DATA", os.path.join(ROOT, "gateway-data"))
HOST = os.environ.get("JOBWATCH_GW_HOST", "127.0.0.1")
PORT = int(os.environ.get("JOBWATCH_GW_PORT", "8080"))
BASE_URL = os.environ.get("JOBWATCH_BASE_URL", "http://localhost:%d" % PORT).rstrip("/")
SECURE = BASE_URL.startswith("https://")

MAX_USERS = int(os.environ.get("JOBWATCH_MAX_USERS", "20"))
MAX_WORKERS = int(os.environ.get("JOBWATCH_MAX_WORKERS", "20"))
IDLE_MINUTES = int(os.environ.get("JOBWATCH_IDLE_MINUTES", "0"))   # 0: workers keep running (searches and notifications go on)
SESSION_DAYS = int(os.environ.get("JOBWATCH_SESSION_DAYS", "30"))

BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "")
MAIL_FROM = os.environ.get("JOBWATCH_MAIL_FROM", "")        # a sender verified in Brevo (no domain needed)
MAIL_FROM_NAME = os.environ.get("JOBWATCH_MAIL_FROM_NAME", "jobwatch")
SMTP_HOST = os.environ.get("JOBWATCH_SMTP_HOST", "")        # any SMTP server, e.g. smtp.gmail.com with an app password
SMTP_PORT = int(os.environ.get("JOBWATCH_SMTP_PORT", "587"))
SMTP_USER = os.environ.get("JOBWATCH_SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("JOBWATCH_SMTP_PASSWORD", "")
DEV_MAIL = os.environ.get("JOBWATCH_DEV_MAIL", "") == "1"   # no Brevo key: the code goes to the log (local testing only)

PROVIDERS = {
    "google": {
        "id": os.environ.get("GOOGLE_CLIENT_ID", ""), "secret": os.environ.get("GOOGLE_CLIENT_SECRET", ""),
        "label": "Google", "scope": "openid email profile",
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token",
        "userinfo": "https://openidconnect.googleapis.com/v1/userinfo",
    },
    "facebook": {
        "id": os.environ.get("FACEBOOK_APP_ID", ""), "secret": os.environ.get("FACEBOOK_APP_SECRET", ""),
        "label": "Facebook", "scope": "email public_profile",
        "authorize": "https://www.facebook.com/v19.0/dialog/oauth", "token": "https://graph.facebook.com/v19.0/oauth/access_token",
        "userinfo": "https://graph.facebook.com/me?fields=id,name,email",
    },
}


def enabled_providers():
    return [k for k, p in PROVIDERS.items() if p["id"] and p["secret"]]
