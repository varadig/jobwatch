# jobwatch hosted (multi-user) mode

Branch `multiuser-auth`. `gateway.py` sits in front of the normal app: users sign in, and each gets **their own
isolated jobwatch process** with its own folder (`gateway-data/users/<id>/`: settings, jobs database, CVs, profile,
API keys). Nothing is shared between users. The self-hosted single-user mode (`app.py`) is unchanged.

## Sign-in

- **E-mail code** (6 digits, 10 minutes, 5 tries, rate limited) through Brevo.
- **Google** and **Facebook** (OAuth). Google's verified e-mail links to the same account as the e-mail login.
  Facebook's e-mail is not trusted: the first Facebook sign-in is confirmed with an e-mail code, then linked.
- Per user option (`/account`): also ask for the e-mail code after Google/Facebook sign-in (second factor).
- Apple is not included (needs the paid developer program).

## Free setup (Oracle Always Free)

1. **VM**: Ampere A1 (ARM, up to 4 OCPU / 24 GB), Ubuntu. Open ports 80 and 443 in the VCN security list and in `iptables`.
2. **Free name with HTTPS**: create a subdomain at duckdns.org (e.g. `jobserver.duckdns.org`) pointing to the VM's public IP.
3. **Caddy** (automatic Let's Encrypt), `/etc/caddy/Caddyfile`:
   ```
   jobserver.duckdns.org {
       reverse_proxy 127.0.0.1:8080
   }
   ```
4. **E-mail sender, free, no domain.** Simplest: a Gmail account with 2-step verification and an *app password*
   (myaccount.google.com/apppasswords; about 500 mails/day). Set `JOBWATCH_SMTP_HOST=smtp.gmail.com`,
   `JOBWATCH_SMTP_USER`, `JOBWATCH_SMTP_PASSWORD`. Any SMTP server works. Alternative: **Brevo** (free, 300 e-mails/day): create an account, add and verify a sender address (no domain needed), create an
   API key (SMTP & API → API keys).
5. **Google**: console.cloud.google.com → OAuth consent screen + Credentials → OAuth client ID (Web). Redirect URI:
   `https://jobserver.duckdns.org/auth/google/callback`.
6. **Facebook**: developers.facebook.com → app → Facebook Login. Valid OAuth redirect URI:
   `https://jobserver.duckdns.org/auth/facebook/callback`. Permission `email`.
7. **Run** (systemd, `/etc/systemd/system/jobwatch-gateway.service`):
   ```
   [Service]
   WorkingDirectory=/opt/jobwatch
   ExecStart=/usr/bin/python3 gateway.py
   Restart=always
   EnvironmentFile=/etc/jobwatch.env
   ```
   `/etc/jobwatch.env` (mode 600):
   ```
   JOBWATCH_BASE_URL=https://jobserver.duckdns.org
   JOBWATCH_GW_DATA=/var/lib/jobwatch
   JOBWATCH_SMTP_HOST=smtp.gmail.com
   JOBWATCH_SMTP_USER=you@gmail.com
   JOBWATCH_SMTP_PASSWORD=<app password>
   # or: BREVO_API_KEY=... and JOBWATCH_MAIL_FROM=...
   GOOGLE_CLIENT_ID=...
   GOOGLE_CLIENT_SECRET=...
   FACEBOOK_APP_ID=...
   FACEBOOK_APP_SECRET=...
   ```

`pip install -r requirements.txt` adds `authlib` and `requests`.

## Settings

| Variable | Default | |
|---|---|---|
| `JOBWATCH_BASE_URL` | `http://localhost:8080` | public address (HTTPS in production: turns on `Secure` cookies) |
| `JOBWATCH_GW_DATA` | `./gateway-data` | users.db and the users' folders; back this up |
| `JOBWATCH_GW_HOST` / `JOBWATCH_GW_PORT` | `127.0.0.1` / `8080` | where the gateway listens (Caddy in front) |
| `JOBWATCH_MAX_USERS` | `20` | sign-ups stop at this many users |
| `JOBWATCH_MAX_WORKERS` | `20` | running workers; the least recently used one stops when full |
| `JOBWATCH_IDLE_MINUTES` | `0` | stop idle workers after this many minutes (0: keep running, so searches and notifications continue) |
| `JOBWATCH_SESSION_DAYS` | `30` | session lifetime |
| `JOBWATCH_DEV_MAIL=1` | off | no Brevo key: the code is written to the log (local testing only) |

Each worker uses roughly 60-100 MB. Workers listen on 127.0.0.1 only and never see the gateway's secrets.

## Local try-out

```
JOBWATCH_DEV_MAIL=1 python3 gateway.py      # http://localhost:8080, the code is in gateway-data/logs/gateway.log
python3 -m unittest tests.test_gateway
```

Not done yet: Facebook/Google flows were not run against the real providers (no credentials yet), and users cannot change
their e-mail address.
