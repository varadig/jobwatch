"""The gateway's own pages (login, code entry, account). Self-contained: inline CSS, no worker assets."""
import html

from jobwatch.i18n import _, language
from jobwatch.gateway import settings

# the same tokens and theme key as the app (static/css/app.css): the gateway is one origin with it
CSS = """
:root{color-scheme:light;--bg:#f4f5f2;--paper:#fff;--ink:#202e2c;--sub:#52645f;--line:#d6dfda;--soft:#edf2ef;--accent:#086755;--cta:#086755;--btn:#fff;--bad:#a42e38;--focus:#bc5700}
:root[data-theme=dark]{color-scheme:dark;--bg:#101716;--paper:#192321;--ink:#edf5f1;--sub:#adc0ba;--line:#354944;--soft:#22312e;--accent:#83dec1;--cta:#83dec1;--btn:#102d25;--bad:#ffacb0;--focus:#ffb65c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/23px "Segoe UI",system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;padding:16px}
main{width:100%;max-width:440px;background:var(--paper);border:1px solid var(--line);border-radius:14px;padding:24px;overflow-wrap:anywhere}
h1{font-size:25px;line-height:31px;margin:0 0 8px}p{margin:8px 0}.sub{color:var(--sub)}
label.field{display:block;font-weight:600;margin-top:12px}
input[type=email],input[type=text]{width:100%;min-height:44px;padding:10px 12px;border:1px solid var(--sub);border-radius:9px;background:var(--paper);color:var(--ink);font:inherit;margin-top:6px}
input[type=checkbox]{width:20px;height:20px;flex:none;accent-color:var(--accent)}
button,.btn{display:flex;align-items:center;justify-content:center;width:100%;min-height:44px;padding:10px;border-radius:9px;border:1px solid var(--line);background:var(--paper);color:var(--ink);font:inherit;font-weight:600;cursor:pointer;text-decoration:none;margin:12px 0 0}
button:hover,.btn:hover{background:var(--soft)}button.primary{background:var(--cta);border-color:var(--cta);color:var(--btn)}
button.danger,.err{color:var(--bad)}hr{border:0;border-top:1px solid var(--line);margin:20px 0}
label.check{display:flex;gap:10px;align-items:center;min-height:44px;margin-top:8px}a{color:var(--accent)}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
"""

THEME = """<script>(function(){var t,r=document.documentElement;try{t=localStorage.getItem("jw-theme")}catch(x){}
if(t!=="light"&&t!=="dark")t=window.matchMedia&&matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";
r.dataset.theme=t;addEventListener("storage",function(v){if(v.key==="jw-theme"&&(v.newValue==="light"||v.newValue==="dark"))r.dataset.theme=v.newValue})})()</script>"""


def e(x):
    return html.escape(str(x), quote=True)


def page(title, body, status_note=""):
    note = '<p class="err" role="alert">%s</p>' % e(status_note) if status_note else ""
    return ('<!doctype html><html lang="%s"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '%s<title>%s</title><style>%s</style></head><body><main>%s%s</main></body></html>' % (language(), THEME, e(title), CSS, note, body))


def login(note=""):
    buttons = "".join(_('<a class="btn" href="/auth/%s">Folytatás ezzel: %s</a>') % (k, e(settings.PROVIDERS[k]["label"]))
                      for k in settings.enabled_providers())
    return page(_("jobwatch belépés"),
                _('<h1>jobwatch</h1><p class="sub">Belépés e-mailben küldött, egyszer használható kóddal.</p>'
                '<form method="post" action="/login/email"><label class="field">E-mail-cím<input type="email" name="email" '
                'placeholder="te@pelda.hu" autocomplete="email" required autofocus></label><button class="primary">Kód kérése</button></form>')
                + ("<hr>" + buttons if buttons else ""), note)


def code_form(pid, email, note=""):
    return page(_("Kód megadása"),
                _('<h1>Ellenőrizd a leveleidet</h1><p class="sub">Hatjegyű kódot küldtünk ide: %s. 10 percig érvényes.</p>'
                '<form method="post" action="/login/verify"><input type="hidden" name="pid" value="%s">'
                '<label class="field">Kód<input type="text" name="code" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" '
                'maxlength="6" placeholder="123456" required autofocus></label><button class="primary">Belépés</button></form>'
                '<p><a href="/login">Vissza, új kód kérése</a></p>') % (e(email), e(pid)), note)


def account(user, note=""):
    return page(_("Fiók"),
                _('<h1>Fiókbeállítások</h1><p class="sub">%s</p>'
                '<form method="post" action="/account/mfa"><label class="check"><input type="checkbox" name="mfa" value="1"%s> '
                '<span>Google vagy Facebook után is kérek e-mailes kódot</span></label>'
                '<button>Mentés</button></form>'
                '<form method="post" action="/logout"><button>Kijelentkezés</button></form><hr>'
                '<form method="post" action="/account/delete" onsubmit="return confirm(\'Végleg törlöd a fiókot és minden adatát?\')">'
                '<label class="check"><input type="checkbox" required> <span>Értem, hogy a fiók és minden adatom véglegesen törlődik.</span></label>'
                '<button class="danger">Fiók és adatok törlése</button></form><p><a href="/">← Vissza a munkához</a></p>')
                % (e(user["email"]), " checked" if user["mfa"] else ""), note)


# the "Fiók" menu item, put into the app's navigation (components.ACCOUNT_SLOT)
NAV_ITEM = '<a href="/account" title="%s">Fiók</a>'
