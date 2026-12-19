"""The gateway's own pages (login, code entry, account). Self-contained: inline CSS, no worker assets."""
import html

from jobwatch.gateway import settings

CSS = """
:root{color-scheme:light dark;--bg:#f5f6f8;--fg:#1c1f26;--card:#fff;--line:#d5d9e0;--acc:#2f6fed;--err:#c0392b}
@media(prefers-color-scheme:dark){:root{--bg:#14161a;--fg:#e6e8ec;--card:#1d2026;--line:#333842;--acc:#6b9bff;--err:#ff7b6b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;padding:16px}
main{width:100%;max-width:380px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:24px}
h1{font-size:1.3rem;margin:0 0 4px}p{margin:.5rem 0;color:inherit}.sub{opacity:.7;font-size:.9rem}
input[type=email],input[type=text]{width:100%;padding:10px;border:1px solid var(--line);border-radius:8px;background:transparent;color:inherit;font:inherit;margin:8px 0}
button,.btn{display:block;width:100%;text-align:center;padding:10px;border-radius:8px;border:1px solid var(--line);background:transparent;color:inherit;font:inherit;cursor:pointer;text-decoration:none;margin:8px 0}
button.primary{background:var(--acc);border-color:var(--acc);color:#fff}.err{color:var(--err)}hr{border:0;border-top:1px solid var(--line);margin:16px 0}
label{display:flex;gap:8px;align-items:flex-start;margin:12px 0}a{color:var(--acc)}
"""


def e(x):
    return html.escape(str(x), quote=True)


def page(title, body, status_note=""):
    note = '<p class="err">%s</p>' % e(status_note) if status_note else ""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>%s</title><style>%s</style></head><body><main>%s%s</main></body></html>' % (e(title), CSS, note, body))


def login(note=""):
    buttons = "".join('<a class="btn" href="/auth/%s">Continue with %s</a>' % (k, e(settings.PROVIDERS[k]["label"]))
                      for k in settings.enabled_providers())
    return page("jobwatch sign in",
                '<h1>jobwatch</h1><p class="sub">Sign in. We e-mail you a one-time code.</p>'
                '<form method="post" action="/login/email"><input type="email" name="email" placeholder="you@example.com" '
                'autocomplete="email" required autofocus><button class="primary">Send code</button></form>'
                + ("<hr>" + buttons if buttons else ""), note)


def code_form(pid, email, note=""):
    return page("Enter code",
                '<h1>Check your e-mail</h1><p class="sub">We sent a 6-digit code to %s. It works for 10 minutes.</p>'
                '<form method="post" action="/login/verify"><input type="hidden" name="pid" value="%s">'
                '<input type="text" name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" '
                'maxlength="6" placeholder="123456" required autofocus><button class="primary">Sign in</button></form>'
                '<p><a href="/login">Back</a></p>' % (e(email), e(pid)), note)


def account(user, note=""):
    return page("Account",
                '<h1>Account</h1><p class="sub">%s</p>'
                '<form method="post" action="/account/mfa"><label><input type="checkbox" name="mfa" value="1"%s> '
                '<span>Ask for an e-mail code also when I sign in with Google or Facebook</span></label>'
                '<button>Save</button></form><hr>'
                '<form method="post" action="/logout"><button>Sign out</button></form>'
                '<form method="post" action="/account/delete" onsubmit="return confirm(\'Delete the account and all its data?\')">'
                '<button>Delete my account and data</button></form><p><a href="/">Back to jobwatch</a></p>'
                % (e(user["email"]), " checked" if user["mfa"] else ""), note)


BAR = ('<div style="position:fixed;right:8px;bottom:8px;z-index:99;font:12px system-ui;background:rgba(0,0,0,.65);'
       'padding:4px 10px;border-radius:12px"><a style="color:#fff" href="/account">%s · account</a></div>')
