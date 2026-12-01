"""Google and Facebook sign-in (authorization code flow with authlib). The state (and Google's PKCE verifier) is kept
in memory for ten minutes; the e-mail and name come from the provider's userinfo endpoint."""
import secrets
import threading
import time

from authlib.integrations.requests_client import OAuth2Session

from jobwatch.gateway import settings

_states = {}
_lock = threading.Lock()


def _session(name):
    p = settings.PROVIDERS[name]
    return OAuth2Session(p["id"], p["secret"], scope=p["scope"], redirect_uri="%s/auth/%s/callback" % (settings.BASE_URL, name),
                         code_challenge_method="S256" if name == "google" else None)


def start(name):
    """The provider's authorize URL; remembers the state for the callback."""
    p = settings.PROVIDERS[name]
    verifier = secrets.token_urlsafe(48) if name == "google" else None
    url, state = _session(name).create_authorization_url(p["authorize"], code_verifier=verifier)
    with _lock:
        now = time.time()
        for k in [k for k, v in _states.items() if v[1] < now]:
            del _states[k]
        _states[state] = (name, now + 600, verifier)
    return url


def finish(name, query):
    """(subject, email, name, email_verified) from the callback's query, or None if it does not check out."""
    with _lock:
        entry = _states.pop(query.get("state", ""), None)
    if not entry or entry[0] != name or entry[1] < time.time() or not query.get("code"):
        return None
    p = settings.PROVIDERS[name]
    try:
        sess = _session(name)
        sess.fetch_token(p["token"], code=query["code"], code_verifier=entry[2])
        info = sess.get(p["userinfo"], timeout=15).json()
    except Exception:
        return None
    subject = str(info.get("sub") or info.get("id") or "")
    if not subject:
        return None
    verified = bool(info.get("email_verified")) if name == "google" else False
    return subject, (info.get("email") or "").lower(), info.get("name") or "", verified
