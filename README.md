# jobwatch

A self-hosted job watcher. It collects job postings from several sources, scores them against your
keywords, sends a push or e-mail when a strong match appears, and can generate a CV and cover letter
tailored to a posting with the Claude API. The web interface is in English and uses daisyUI.

## Preview of the new Hungarian interface

These demos use sample data from the development version. The current main branch still has the English interface.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/tour-dark.gif">
    <img src="docs/tour.gif" width="100%" alt="Filter jobs, review a match, save it and check upcoming interviews">
  </picture>
</p>

**Desktop** · [Light](docs/tour.gif) · [Dark](docs/tour-dark.gif) &nbsp; **Mobile** · [Light](docs/mobile-tour.gif) · [Dark](docs/mobile-tour-dark.gif)

| Ranked jobs | Filters | Posting details | Interviews |
| :---: | :---: | :---: | :---: |
| [![Ranked jobs](docs/jobs.png)](docs/jobs.png) | [![Source and date filters](docs/filters.png)](docs/filters.png) | [![Match details](docs/detail.png)](docs/detail.png) | [![Interview schedule](docs/interviews.png)](docs/interviews.png) |

<details>
<summary><strong>Mobile tour and screenshots</strong></summary>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/mobile-tour-dark.gif">
    <img src="docs/mobile-tour.gif" width="320" alt="Browse jobs, save a posting and check interviews on a phone">
  </picture>
</p>

| Job list | Posting details | Interviews |
| :---: | :---: | :---: |
| [![Mobile job list](docs/mobile-jobs.png)](docs/mobile-jobs.png) | [![Mobile posting in dark mode](docs/mobile-detail.png)](docs/mobile-detail.png) | [![Mobile interview schedule](docs/mobile-interviews.png)](docs/mobile-interviews.png) |

</details>

It is built on the Python standard library. CV PDFs need `reportlab`.

> **Status:** works for its author daily. Shared as-is for others who want to run it for their own
> search. Expect rough edges.

## What it does

- **Sources:** LinkedIn search pages, MeetFrank, 4dayweek.io, Flexa, Remotive, company job boards
  (Ashby, Greenhouse, Lever, BambooHR, SmartRecruiters), and your own RSS feeds. Each source can be
  switched off in the Settings page.
- **Interviews:** add an interview by hand (or from a posting: "Interview" on its page), or let jobwatch find it in
  your mailbox: calendar invitations are read directly, other e-mails (a recruiter confirming a time) by Claude; moved and
  cancelled interviews are followed. Reminders go to ntfy on the day (from 08:00) and 60 minutes before (both adjustable).
  On request ("Research the company" on an interview; automatic only if you turn it on) Claude researches the
  company and the interviewers on the web (news, products, likely questions, questions to ask), with your API key.
  Each interview has "Add to Google Calendar" and an .ics file; all of them are also a calendar feed (a secret address).
- **AI models:** DeepSeek and Claude (Settings → AI models). Whichever has a key is used; DeepSeek answers first
  (cheap: a tailored CV costs about a cent), Claude is the fallback, or the other way round. If the first one fails
  (no balance, a malformed answer), the other is asked. The company research for interviews needs web search, which
  only Claude has. "Save and test the AI connection" checks the keys at once.
- **Log:** the Log tab shows what jobwatch did and why, kept for 90 days: every status change of a posting (and what
  caused it), every refresh and source, every model call (which model answered, how long, tokens, errors, fallbacks),
  notifications, interviews and errors. A posting's detail view has its own History. "possible_repeat" lines mark a new
  posting that looks like one you hid but was not recognised as the same. Export gives the matching events as JSON lines;
  `data/logs/jobwatch.log` is the same as plain text.
- **Optional boards** (off until you switch them on in Settings): Remote OK, We Work Remotely, Himalayas,
  Jobicy, Working Nomads, Arbeitnow (EU, mostly Germany), and for games Remote Game Jobs and Work With Indies.
  The boards that list every trade keep only the postings that match a search term (a word of it in the title).
- **Scoring:** every posting gets points from title keywords, description keywords, location and
  negative keywords (for example "junior" or "sales"). Postings below *Min. score in list* are hidden,
  and postings at or above *Min. score for notifications* trigger a notification.
- **Work mode:** postings are classified as remote, hybrid, office or unknown from their text, with a
  filter on the list page.
- **Notifications:** [ntfy](https://ntfy.sh) push and/or e-mail (SMTP).
- **Documents:** a CV, a one-page resume and a cover letter per posting, with a PDF renderer and
  Claude-written tailoring. Only the facts in your profile are used.
- **Tracking:** mark postings as saved, applied or hidden, and see what is new since your last visit.

## Without an AI key

Every AI key is optional.

**Not available without one**

| Feature | What happens instead |
| --- | --- |
| Company research for an interview | Nothing; the button is hidden. It needs Claude (API key or subscription), DeepSeek cannot search the web. |
| CV, resume and cover letter tailored to the posting | The documents are built from your profile as it is, with a short template letter. |
| Personalised recruiter message | A template message to edit by hand. |

**Limited**

| Feature | Limit |
| --- | --- |
| CV upload | The text is read by simple rules, so check every field before saving. |
| Work mode (remote / hybrid / on-site) | Postings the rules cannot settle stay "unknown". |
| Job alert e-mails | Only the links that look like postings are taken, so company and location are less accurate. |
| Finding interviews in e-mails | Only e-mails with a calendar invitation that looks like an interview. |

**Fully working:** collecting postings, scoring, filtering and search, notifications (ntfy, e-mail), interviews added by
hand and their reminders, editing, downloading and sending documents.

**Known gaps in the templates:** the cover letter is always English; the recruiter template is Hungarian or English only
("Automatic" means English); for "ask a mutual connection to introduce you" it wrongly addresses the recruiter instead of
the connection; your note for the message is ignored.

## Easy start (no terminal needed)

1. Install **Python 3.10 or newer** from [python.org/downloads](https://www.python.org/downloads/).
   On Windows, tick **"Add python.exe to PATH"** during installation.
2. Download this project (green **Code** button → **Download ZIP**) and unzip it.
3. Start it:
   - **Mac:** double-click `start-mac.command`. The first time, right-click it and choose **Open**.
   - **Windows:** double-click `start-windows.bat`.

The first start installs what it needs (a minute or two), asks which kind of jobs you are looking for,
and opens the app in your browser at `http://localhost:8090`. Later starts open it straight away.
To stop it, press Ctrl+C in its window. Everything it creates stays inside the project folder.

Only you can see the app: it runs on your computer, not on the internet.

## Profiles: one search per instance

A **profile** is one search: its own searches, keywords, job database, CV profile and notification topic.
Run one instance per profile on its own port. A Unity search and a project-manager search then never mix.

```sh
python3 tools/new_profile.py my-pm --template project-manager --port 8091
JOBWATCH_DATA=profiles/my-pm JOBWATCH_PORT=8091 python3 app.py
```

The tool creates `profiles/my-pm/` with:

- `config.json`: the template's searches and keywords, a new ntfy topic, and empty secrets.
- `profile.json`: your CV profile. Edit it: name, contact, experience. Until you do, the CVs say "Your Name".
- `cv/`: generated documents.

Templates live in `templates/`:

| Template | For |
| --- | --- |
| `unity-game` | Unity / game development roles |
| `project-manager` | project, programme and product roles (an example to adapt) |
| `game-designer` | game, systems, level, content and economy design roles |
| `graphic-designer` | graphic, visual and UI design, 2D game art, illustration, motion |
| `haxe-developer` | Haxe / OpenFL / HTML5 game development (TypeScript and HTML5 game roles too) |
| `actionscript-developer` | ActionScript / Flash / Adobe AIR, and the HTML5 game roles that replaced Flash |
| `nodejs-developer` | Node.js / TypeScript backend and full-stack roles |

**Creating the CV profile from your existing CV:** on the CV-profil page, upload a PDF or paste the text.
It is turned into the profile structure and shown in the editor. Check it, fix what is wrong, then press Save.
With an AI key the model reads it (your full CV text, contact details included, is sent to that provider); without one
simple rules do. A scanned PDF with no text layer cannot be read; paste the text instead. An uploaded PDF is also kept,
so it can be e-mailed as it is.

To change what a profile searches for, edit the Settings page (Job search → What to search for: one list for every source; Scoring: ordered chips, the order is the score; Presets: save searches, edit them, combine them), or the `search_terms`,
`search_locations`, `search_filter`, `scoring` and `presets` in its `config.json`. The templates in the table above are also offered as presets. Under Presets the active presets are shown as chips and searched together: click a name to edit that preset (its settings fill Job search and Scoring), ⊙ keeps only that one, × stops searching with it, “Add preset…” adds a saved preset or a template (editing a template saves your own copy). Each posting is scored by every active preset on its own and the best score counts. “Must contain” (Scoring) lists keywords of which at least one has to be in the title or description, otherwise the posting is hidden.

## Running and settings

Fine-tuning (search delay, list lengths, refresh and scan intervals, limits) is in [`tuning.ini`](tuning.ini); a
`tuning.ini` in the data folder overrides it for one instance. Restart after a change.

Environment variables (all optional):

| Variable | Default | Meaning |
| --- | --- | --- |
| `JOBWATCH_DATA` | `./data` | the profile folder (config, database, CVs, profile) |
| `JOBWATCH_PORT` | `8090` | HTTP port |
| `JOBWATCH_DOCS` | `<data>/docs` | where the per-company document folders go |
| `JOBWATCH_SMB_PREFIX`, `JOBWATCH_SMB_BASE` | empty | optional: show a network-share link for the document folder, for example `/srv/share` → `smb://host/share` |
| `ANTHROPIC_API_KEY` | empty | the Claude API key, if not set in Settings |
| `JOBWATCH_PASSWORD` | empty | if set, every page needs HTTP Basic auth with this password |

Tailoring documents to a posting needs an AI model: a DeepSeek or Anthropic API key, or a Claude subscription
(see [Without an AI key](#without-an-ai-key)).

**Claude subscription instead of an API key:** install Claude Code on the machine that runs jobwatch, log in with
`claude auth login`, then set Settings → AI → “Claude is paid by: Subscription” and “Answers first: Claude”. On a
server without a browser, create a token with `claude setup-token` and set it as `CLAUDE_CODE_OAUTH_TOKEN` for the
service. If the program is not on the service's `PATH`, name it in `JOBWATCH_CLAUDE_BIN`. It is for your own use
only, so the hosted multi-user mode does not offer it.

## Database backups

jobwatch copies its database to `<data>/backups/jobs-YYYY-MM-DD.db` once a day and keeps the last 7
(`backup_keep` in `tuning.ini`). The copies are on the same disk: they help against a damaged database, not
against a lost disk.

If the database is damaged, jobwatch sends an ntfy alert and shows an error page instead of restarting over and over.
To restore: stop jobwatch, move `jobs.db`, `jobs.db-wal` and `jobs.db-shm` away, copy a backup to `jobs.db`, start it.

## Hosting a demo instance (Docker, Fly.io)

The image runs one profile. Data lives in `/data` (a volume). The first start seeds an empty volume with
the project-manager template and a blank CV profile, so a demo never contains personal data.

```sh
docker build -t jobwatch .
docker run -p 8080:8080 -v jobwatch-data:/data -e JOBWATCH_PASSWORD='change-me' jobwatch
```

Fly.io (see `fly.toml`; change the app name first):

```sh
fly volumes create jobwatch_data --size 1 --region ams
fly secrets set JOBWATCH_PASSWORD='<long random password>'
fly deploy
```

Notes:

- **Password:** `JOBWATCH_PASSWORD` turns on HTTP Basic auth for every page. The user name is ignored; any
  name with the right password gets in. Without the variable the app is open, as on a home network.
  `/health` stays open for the platform's health check.
- **One machine only.** The refresh scheduler runs inside the app, and the config says `auto_stop_machines = false`.
  Do not scale to two machines on one volume.
- **Container runs as root** on purpose: a freshly mounted Fly volume is root-owned.
- Check the Fly pricing and free allowance before deploying; they change.

## Privacy and secrets

- `config.json` holds the ntfy topic (it acts as a password for push notifications), the e-mail
  password and the API key. It is written with mode `600`. Never commit it.
- `profile.json`, the CVs, the job database and photos are personal. The `.gitignore` excludes
  `profiles/` and `data/`. Keep it that way.
- The source code contains no personal data. The CV renderer uses only what is in `profile.json`.

## License

MIT, see [LICENSE](LICENSE).

## Development

```sh
python3 -m unittest discover -s tests -v
```

About 130 tests: scoring, the sources' parsers (with recorded responses), deduplication and remembered decisions,
the refresh, presets, interviews (iCalendar, reminders, e-mail detection), the routes and the password check.

### Architecture

The code is a layered MVC application in the `jobwatch` package; each layer only uses the ones below it.

| Layer | Package | What is there |
| --- | --- | --- |
| Web: controllers | `web/controllers/` | One controller per area (Jobs, Interviews, Recruiters, Documents, Settings, Assets). It registers its routes on the `Router`, reads the `Request`, calls services and returns a `Response`. |
| Web: views | `web/views/`, `web/components.py`, `static/` | The pages as HTML (layout, form fields, sections); the CSS and the scripts are static files. |
| Web: HTTP | `web/server.py`, `web/router.py`, `web/http.py` | The standard-library server adapter, the password check, routing. |
| Services | `services/` | The work: `Refresher` (fetch, dedupe, score, notify), enrichment of descriptions and work modes, `Applications` (documents), presets, interviews (`Researcher`, `Reminders`, mailbox scan, iCalendar), `Notifier`. |
| Sources | `sources/` | `JobSource` and one subclass per job board; each says how its postings are narrowed to the search and how often it may run. |
| Domain | `domain/`, `search.py`, `models.py` | Scoring, work-mode rules, duplicate keys, search terms: plain logic without storage. |
| Data | `repositories/`, `db.py`, `config.py` | `JobRepository`, `InterviewRepository` on a connection; `Database` (SQLite, WAL, migrations); `ConfigStore`. |
| Infrastructure | `env.py`, `net.py`, `llm.py`, `cvgen.py` | Paths and environment, `HttpClient`, the language models (`Llm`, `DeepSeekProvider`, `AnthropicProvider`), the prompts and the PDF rendering. |

Shared objects (`config_store`, `database`, `http`, `notifier`, `refresher`) are module-level instances, so a test
replaces one in a single place.

## Notes on sources

- LinkedIn is read through its public job-search pages, the same way a browser shows them. LinkedIn's
  terms restrict automated access; whether and how you use this source is your decision. Switch it off
  in Settings if you do not want it.
- Company boards use the public APIs of Ashby, Greenhouse, Lever, BambooHR and SmartRecruiters. Add a
  company in the Studios list as `system | board-id | name`.
- Some sites (Cloudflare-protected or login-only pages) cannot be read automatically. The Sources page
  lists them.

## Layout

| File | Purpose |
| --- | --- |
| `app.py` | starts the server (the code is in `jobwatch/`, see Architecture) |
| `jobwatch/` | the application package |
| `static/` | CSS, JavaScript, icons and the icon font (`tools/make_symbols.py` builds it) |
| `tools/new_profile.py` | creates a profile folder from a template |
| `templates/` | search and keyword templates; `profile.example.json` for a CV profile |
| `tests/` | unit tests |
| `Dockerfile`, `docker-entrypoint.sh`, `fly.toml` | container image and Fly.io config |
| `fonts/` | Inter (SIL OFL 1.1) and DejaVu Sans fonts used by the PDF renderer |
