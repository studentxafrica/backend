# Deployment

## Where each part runs

| Repository | Production branch | Served from | How it gets there |
| --- | --- | --- | --- |
| `studentxafrica/backend` | `master` | VPS `161.97.72.130` (`api.studentx.co.ke`) | GitHub Actions over SSH (see below) |
| `studentxafrica/frontend` | `master` | web host `46.62.173.211` | GitHub Actions build, upload over FTP |
| `studentxafrica/merchant-portal` | `master` | web host `46.62.173.211` | GitHub Actions build, upload over FTP |
| `studentxafrica/admin-portal` | `master` | web host `46.62.173.211` | GitHub Actions build, upload over FTP |

In every repository except the merchant portal, `staging` deploys the staging
copy instead. See [staging.md](staging.md).

```
                    ┌──────────── web host 46.62.173.211 ────────────┐
 browser ──HTTPS──▶ │ studentx.co.ke · admin. · merchant. (static)    │
    │               └─────────────────────────────────────────────────┘
    │               ┌──────────── VPS 161.97.72.130 (Ubuntu 24.04) ───┐
    └──HTTPS──────▶ │ nginx (TLS, api.studentx.co.ke)                  │
                    │   └─▶ gunicorn 127.0.0.1:6060, 3 sync workers    │
                    │        systemd: studentx-backend.service         │
                    │        user studentx, /home/studentx/backend     │
                    │        ├─▶ MariaDB 10.11 127.0.0.1:3306          │
                    │        └─▶ Redis 127.0.0.1:6379 (rate limits)    │
                    │   studentx-api-healthcheck.timer (every 5 min)   │
                    │   other unrelated apps share this server         │
                    └──────────────────────────────────────────────────┘
```

The checkout's `.env` sets `APP_ENV=production`, so the service, its timers
and any command run in `~/backend` use the production settings (see
"Settings and environments" below). No Celery worker runs for StudentX, so
background tasks (such as coupon CSV uploads) are queued but never processed.

### Settings and environments

Each checkout keeps its settings in `~/backend/.env` (mode 600, never
committed); `.env.example` lists every setting. `APP_ENV` picks the
environment:

| `APP_ENV` | Used by | Differences |
|---|---|---|
| `production` | `/home/studentx/backend` | Refuses to start without its database, Cloudinary and signing secrets |
| `staging` | `/home/studentx-staging/backend` | Production's settings, and also requires the Mailtrap test inbox and staging's own addresses, so nothing reaches real people or links to the live sites |
| `development` | developers' machines (the default) | Debug on; a local database if none is set |
| `test` | the test suite | A throwaway database; no outside services |

A setting in the process environment wins over `.env`. When one that an
environment needs is missing, the app stops at startup and names it.
`/healthz` reports the environment, and each deploy checks the new code starts
in the one expected for its branch, so a `.env` without the right `APP_ENV`
stops the deploy before the running service is touched.

Older service files set `FLASK_ENV=production`; it is still read when
`APP_ENV` isn't set, with a warning in the log, and can be removed from them.

### Logs

The API, its timers and commands log to standard error, which systemd keeps
in the journal, rotated and searchable:

```sh
journalctl -u studentx-backend -f                  # follow the API
journalctl -u studentx-backend -p warning --since today   # warnings and errors
journalctl -u studentx-jobs-collect -n 50          # the last collection run
```

`LOG_LEVEL` sets how much is logged (`INFO` by default; `DEBUG` also shows
each request to outside services). To keep a file as well, set `LOG_FILE` to
an absolute path and rotate it with logrotate (`copytruncate` isn't needed:
the app reopens the file when it is moved). Older versions wrote
`~/backend/app_prod.log`; it is no longer written and can be archived or
deleted.

### Backend deploys

`.github/workflows/deploy.yml` runs the tests on every pull request to
`master` or `staging`. On every push to `master` it runs the tests and, if
they pass, logs in to the backend server as `studentx` over SSH and runs
`deploy/remote-deploy.sh` for that commit. A push to `staging` does the same
as `studentx-staging`, for the staging API. The script:

1. stops if the server checkout has uncommitted changes, or commits that are
   not in the commit being deployed;
2. fast-forwards `/home/studentx/backend` and installs `requirements.txt` if it
   changed;
3. checks the new code starts (settings and imports) before touching the
   running service, and stops without changing anything if it does not;
4. reloads gunicorn gracefully (`kill -HUP` on the master process, which
   `studentx` owns, so no sudo is needed) and waits until `/healthz` reports
   the new commit;
5. rolls back to the previous commit if it never does.

Database migrations are not run by the deploy. They are in
`migrations/versions/` and are applied by hand (see Database migrations
below).

(The old FTP workflow uploaded to the frontend web host, since
`ftp.studentx.co.ke` is `46.62.173.211`, not to the backend server, which runs
no FTP service.)

#### One-time setup

1. Create a key pair for deploys only. Add the public key to
   `/home/studentx/.ssh/authorized_keys` on the backend server.
2. In GitHub (Settings → Secrets and variables → Actions), add:
   - secret `DEPLOY_SSH_KEY`: the private key;
   - secret `DEPLOY_KNOWN_HOSTS`: the output of
     `ssh-keyscan -t ed25519 161.97.72.130`. Its fingerprint must be
     `SHA256:pnbP5USeFyJBudvxuiKJAYk5Ftn4bL0yGR7AxGR0oB0`; check with
     `ssh-keygen -lf <file>`;
   - variable `DEPLOY_HOST`: `161.97.72.130`;
   - variable `DEPLOY_USER`: `studentx`.
3. The workflow runs in a GitHub environment named `production`. Add required
   reviewers to it if deploys should wait for approval.

#### Deploying by hand

Run the same script from your machine:

```sh
ssh studentx@161.97.72.130 "bash -s -- $(git rev-parse origin/master)" < deploy/remote-deploy.sh
```

## Releases

Every production deploy is a release, numbered `vMAJOR.MINOR.PATCH`. The
backend, the student site and the admin portal each count their own. After
the deploy succeeds, the workflow publishes the release on GitHub (Releases),
listing the pull requests it contains.

The number is worked out from the labels on those pull requests, so nobody
types it:

| Label on any pull request in the release | Example |
| --- | --- |
| none | `v1.4.2` → `v1.4.3` |
| `feature`: something new for students, merchants or admins | `v1.4.2` → `v1.5.0` |
| `breaking`: something that stops working as before, such as an API change the sites must follow | `v1.4.2` → `v2.0.0` |

Label pull requests when they are opened. The release notes group them under
the same labels (`.github/release.yml`). The first release is `v1.0.0`.
Re-running a deploy for a commit that was already released keeps its number.

`/healthz` reports the release (`"version": "v1.4.2"`) as well as the commit.
On staging and on a local checkout `version` is `null`.

To go back to an earlier release, deploy its commit by hand (see Deploying by
hand above); the release keeps its number.

## Knowing what is running

`GET /healthz` returns the commit the running process was started from:

```json
{"status": "ok", "revision": "3f2c1a9..."}
```

The commit is taken from a `REVISION` file next to `run.py` if one exists,
otherwise from the git checkout. It is read once at startup, so the value only
changes after a restart. `unknown` means neither was available. If the code is
copied rather than checked out, write the commit to `REVISION` when deploying.

### Rollback point

Recorded on 2026-11-16, before the first automated deploy: production was a
git checkout of `staging` at `c5d9e91`, plus an uncommitted change to
`app/models/offer.py` (longer offer titles and descriptions).

`c5d9e91` and the two commits under it (`f09956b`, `f31903f fix: Cloudinary
upload issue`) existed only on the server, not on GitHub. The release branch
is built on `c5d9e91` and includes the `offer.py` change, so merging it into
`staging` puts all of that on GitHub.

To go back, run the deploy script with the earlier commit on a branch that
contains it, or on the server run `git reset --hard <commit>` and then
`kill -HUP $(systemctl show -p MainPID --value studentx-backend)`.

### First deploy of this release

1. Run `docs/merchant-audit.sql` and approve legitimate merchants.
2. Add `SECRET_KEY`, `JWT_SECRET_KEY` and `SECURITY_PASSWORD_SALT` to the
   server's `.env` (see below). The deploy refuses to go ahead without them.
3. On the server, discard the uncommitted `app/models/offer.py` change
   (`git checkout -- app/models/offer.py`); the release contains it.
4. Merge into `staging`. The workflow deploys it.

## Database migrations

Production's schema was created before migrations were kept in git. The
first four files in `migrations/versions/` are copied unchanged from the
production server, whose database is at `8d731acd55df`. Later migrations
build on that.

The deploy applies new migrations itself, after checking the new code
starts and before it takes traffic. If a migration fails, the code is put
back and production keeps running the previous commit. So migrations must
only add (new tables, new columns with defaults): the old code keeps
running until the reload.

Before merging a change that includes a migration, back up the database as
the app user on the server:

```sh
mariadb-dump --single-transaction <database> | gzip > ~/pre-migration-$(date +%F).sql.gz
```

To check or apply migrations by hand:

```sh
cd ~/backend
.venv/bin/alembic current        # expect 8d731acd55df or later
.venv/bin/alembic upgrade head
```

`.venv/bin/alembic downgrade -1` undoes the last one. `f3d1c0a7e2b9`
(Festive Drops) only creates new tables, so undoing it removes them and
their data. `b7e4c2d91f30` adds the promotional email consent to members
and opts in everyone who already has an account.

## Festive Drops picks

An admin picks each drop's winners by hand, from the StudentXmas screen in
the admin portal ("Pick winners"), at or after the drop's pick time. The
pick is random among verified members who joined before that time, and
winners are emailed straight away. The screen flags drops that are ready to
pick. The same pick is available as
`POST /api/v1/drops/admin/drops/<id>/pick` or `flask drops run-due` (which
picks every drop whose time has passed).

Other commands: `flask drops seed-studentxmas` creates the campaign;
`flask drops update-studentxmas-wording [--dry-run]` sets every drop's
title, brand, card badge, subtext and details to the wording in the
promotion tracker (kept in `app/drops/studentxmas.py`) and the terms version
students agree to when they join, overwriting edits
made in the admin portal; `flask drops set-venue-pin <drop-id>` sets the
PIN a venue uses to mark passes as used.

Run every `flask` and `alembic` command on the server as the app user, from
`~/backend`; the checkout's `.env` gives them the right settings:

```sh
.venv/bin/flask --app wsgi drops seed-studentxmas
```

## Collecting job adverts

Every morning `flask jobs collect` reads the job sources. New adverts that
pass a keyword check go to the AI check (below), which adds the suitable ones
to the Jobs review queue in the admin portal with their details and a summary
drafted. Nothing reaches students until an administrator approves it.

**Sources** are managed in the admin portal (Jobs, then Sources): add, pause,
resume, remove, or run one now to try it. Each source is one of:

| Kind | Address to give |
| --- | --- |
| Greenhouse, Lever or Workable job board | the board's name in its address, e.g. `oneacrefund` from `boards.greenhouse.io/oneacrefund` |
| ReliefWeb | a three-letter country code, e.g. `ken` |
| Careers page | the page's full address |
| Job feed (RSS or Atom) | the feed's full address, e.g. `https://www.myjobmag.co.ke/aggregate_feed.xml` |

A careers page gives its structured job data if it has any. Otherwise it gives
links whose text names a student role (internship, attachment, graduate,
trainee and so on). If an employer's adverts are named plainly, set the
source's link pattern to a part of the address all its adverts share, such as
`/vacancies/`. Pages that are built in the browser, or that only link out to
a separate recruitment site, find nothing; add the recruitment site instead.

**Job feeds.** Many job boards publish a feed of their newest adverts, and
any RSS or Atom feed of jobs can be added as a source, with no code needed
for each board. The usual job fields are read whatever the feed calls them
(company or employer, location or city, expiry date or closing date, and
so on), and contact details are left out. Tick "All its jobs are in Kenya"
for a Kenyan board whose adverts don't always name a town, so they aren't
dropped as being outside Kenya. A feed holds only the newest adverts (a few
hours' worth on a busy board), so feeds are read every two hours by their
own timer (below), and an advert dropping out of the feed doesn't close its
listing. Before adding a board's feed, check that the board publishes it
for others to use, and that its terms allow showing its adverts.

**What is passed on.** Only new or changed adverts. A keyword check first
drops senior roles, adverts asking for three or more years' experience,
roles outside Kenya (for job boards and ReliefWeb) and
adverts whose deadline has passed. A changed advert whose listing is still
waiting for review fills in its deadline and location. One that has been
decided on is left alone.

**Closing listings that are no longer open.** Students should never be sent
to a role that has closed. Students stop seeing a listing at midnight
(Nairobi time) on its deadline, even if the daily run fails. The daily run
also does the following:

- **Advert taken down.** When the source's readings on two different days
  no longer have an advert, and none in between did, its listing closes, or
  is rejected if it was still waiting for review. Reading a source again the
  same day doesn't bring that forward. The admin portal gives the reason. If the advert comes back,
  the listing goes back to the review queue. ReliefWeb only counts when it
  sent every matching advert, not just the newest hundred. A careers page
  that shows no adverts at all doesn't count, since that more often means
  the page changed.
- **Deadline passed.** The listing is marked closed, which also deals with
  any reports about it.
- **No deadline.** After 30 days live, the listing goes back to the review
  queue so someone can check it's still open.
- **Apply link not working.** Each live listing's apply link is checked once
  a day. If the page isn't found, has been removed, shows an error, or the
  site can't be reached, the admin portal shows it on the listing. After
  three days in a row the listing goes back to the review queue. A site that
  turns automated visitors away, or whose robots rules ask not to be
  visited, is left alone, as that says nothing about the job.

A listing back in the review queue is off the Jobs tab until it is approved
again. Students who open its link are told it isn't open.

**Being polite.** Each site's robots rules are followed, and requests to the
same site are at least 5 seconds apart (longer if its rules ask). Requests
identify themselves as `StudentXJobs/1.0 (+https://studentx.co.ke/jobs)`.
The ReliefWeb API is the exception: its robots file closes it to all
crawlers, and it is used instead under the app name ReliefWeb approves.

**ReliefWeb app name.** ReliefWeb's API only answers approved app names.
Request one with the short form linked from https://apidoc.reliefweb.int/#appname
(a mix of the organisation's name, the purpose and some random characters);
ReliefWeb replies by email. Then add it to `~/backend/.env` on the server as
`RELIEFWEB_APPNAME=...` and restart the service. Until then, ReliefWeb
sources fail with a message saying so. ReliefWeb's terms limit reusing
content, so check them as part of the employer list (STX-81).

**Failures.** A source that can't be read doesn't stop the others. Its last
error shows in the admin portal, and after 3 failed runs in a row it is
marked as failing, with a count on the Jobs screen.

**The daily timer.** As the sudo user, create
`/etc/systemd/system/studentx-jobs-collect.service`:

```ini
[Unit]
Description=StudentX: collect job adverts
After=network-online.target mariadb.service

[Service]
Type=oneshot
User=studentx
Group=studentx
WorkingDirectory=/home/studentx/backend
ExecStart=/home/studentx/backend/.venv/bin/flask --app wsgi jobs collect
TimeoutStartSec=1h
```

and `/etc/systemd/system/studentx-jobs-collect.timer`:

```ini
[Unit]
Description=StudentX: collect job adverts every morning

[Timer]
# 06:30 in Nairobi
OnCalendar=*-*-* 03:30:00 UTC
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now studentx-jobs-collect.timer
systemctl list-timers studentx-jobs-collect.timer   # when it runs next
sudo systemctl start studentx-jobs-collect.service   # run it now
journalctl -u studentx-jobs-collect.service -n 50    # what the last run printed
```

For staging, make the same two files named `studentx-jobs-collect-staging`,
with the `studentx-staging` user and paths.

**The job feeds timer.** Feeds are read every two hours, without the
tidy-up. Create `/etc/systemd/system/studentx-jobs-feeds.service` like the
collect one, with

```ini
Description=StudentX: read job feeds
ExecStart=/home/studentx/backend/.venv/bin/flask --app wsgi jobs collect --kind feed
TimeoutStartSec=30m
```

and `/etc/systemd/system/studentx-jobs-feeds.timer`:

```ini
[Unit]
Description=StudentX: read job feeds every two hours

[Timer]
OnCalendar=*-*-* 00/2:15:00 UTC
RandomizedDelaySec=5m
Persistent=true

[Install]
WantedBy=timers.target
```

then `sudo systemctl daemon-reload && sudo systemctl enable --now
studentx-jobs-feeds.timer`. A feed source added later in the admin portal
is picked up by the same timer.

**By hand**, as the app user from `~/backend`:

```sh
.venv/bin/flask --app wsgi jobs collect             # every active source, then the tidy-up above
.venv/bin/flask --app wsgi jobs collect --source KRA  # just that source, without the tidy-up
.venv/bin/flask --app wsgi jobs collect --kind feed   # every active job feed, without the tidy-up
.venv/bin/flask --app wsgi jobs sources             # how each source's last run went
```

`flask jobs add-sample-sources` adds a sample of employers for trying
collection out (`app/jobs/samples.py`). It runs on development and staging
only. Production's sources come from the reviewed employer list (STX-81),
whose terms have been checked.

**A presentation set.** `flask jobs demo` adds sample jobs in every state:
live (with views, Apply clicks and two reports), waiting for review (added by
hand, drafted by the AI check, flagged as asking for payment, missing details,
and sent back by the link check or after 30 days), rejected and closed (by the
deadline, by the employer taking it down, and by a reviewer). It also adds
three paused sample sources and some adverts the checks left out. The
employers are made up and apply links go to example.com. Running it again
replaces the set; `--remove` takes it out without touching anything else.
Development and staging only.

```sh
.venv/bin/flask --app wsgi jobs demo --students   # asks for a password for the five sample students
```

The sample students (`wanjiru.kamau@example.com` and four others, listed when
it runs) show best matches first once `JOBS_MATCHING=true`: a computing
student in Nairobi, commerce in Eldoret, nursing in Kisumu, one without a
course, and one who has turned matching off.

### The AI check

`flask jobs check-adverts` sends the adverts that passed the keyword check to
an AI model and uses the answers (`app/jobs/collect/check.py`). Claude
(Anthropic) is used first, and OpenAI if Claude can't take them
(`app/jobs/collect/ai.py`):

- **Only suitable adverts reach the review queue:** internships, attachments,
  graduate programmes and entry-level roles in Kenya, or remote and open to
  people in Kenya. The rest are dropped with the model's reason.
- **Suitable ones arrive with a draft:** type, place, deadline, paid or unpaid,
  courses and years of study, and a short summary in StudentX's words. What
  the advert doesn't say is left blank. The admin portal marks these listings
  as drafted automatically, and flags adverts that ask applicants to pay.
- **Only the advert is sent:** its title, employer, place, deadline and text.
  Nothing about students. Adverts collected with only a title (links on a
  careers page) have their own page read once first, politely as above.
- **Text in an advert can't change how it is handled:** it is marked as
  material to assess, the model has no tools, and its answer is checked
  before use. A summary carrying links or contact details is left out.

Adverts go in one batch per run, at half the usual price. Answers come back
when the service has worked through the batch, which can take up to a day
(Claude's batches often finish within the hour), and are taken in by the
next run after that. Until then the command says how far each batch has got. If the first
model's service can't be reached, refuses the batch, or has reached its
monthly limit, the adverts go to the next model in `JOBS_AI_MODELS`; if none
can take them, they wait for the next run. An advert whose answer can't be
used three times is listed without a draft, as it would be with no AI check.

**Settings** in `~/backend/.env`:

| Setting | Value |
| --- | --- |
| `ANTHROPIC_API_KEY` | Claude Console (platform.claude.com) > API keys |
| `OPENAI_API_KEY` | OpenAI platform > API keys. Optional: without it, OpenAI models are skipped |
| `JOBS_AI_MODELS` | optional, default `claude-haiku-5-5,gpt-6-luna`: the models to use, first choice first. Models whose service has no key are skipped. Others with prices in `app/jobs/collect/ai.py`: `claude-sonnet-5-5`, `claude-opus-5-5` |
| `JOBS_AI_EFFORT` | optional, default `low`; `medium` or `high` think longer and cost more |
| `ANTHROPIC_MONTHLY_LIMIT_USD`, `OPENAI_MONTHLY_LIMIT_USD` | optional, default `5` each. Spending per calendar month (UTC) with each service; once one is reached, its adverts go to the next model or wait for next month |

With no key at all there is no AI check, and adverts that pass the keyword
check go straight to review. Each limit counts a batch at the most it could
cost until its real cost is known, so it is never overshot. As a second
guard, set spending limits on the Claude Console and OpenAI accounts too.

Changing which models are used, or their order, is a settings change. Using a
model not yet listed in `app/jobs/collect/ai.py` means adding its prices
there; using another service means adding a provider there.

**Choosing the model.** Before relying on the drafts, compare models on real
adverts (about 50; billed, under USD 1 for these three together):

```sh
.venv/bin/flask --app wsgi jobs try-models \
    --model claude-haiku-5-5 --model gpt-6-luna --model claude-sonnet-5-5 --sample 50 --out ~/model-trial.csv
```

This asks each model about the same adverts and writes the answers side by
side, with empty columns for marking whether each decision, the details and
the summary are right. It changes no listings. Use `--seed` to pick the same
adverts again later.

**The hourly timer.** Make `studentx-jobs-check.service` like the collect
service above, with

```ini
Description=StudentX: check collected job adverts
ExecStart=/home/studentx/backend/.venv/bin/flask --app wsgi jobs check-adverts
TimeoutStartSec=30m
```

and `studentx-jobs-check.timer` with

```ini
[Unit]
Description=StudentX: check collected job adverts every hour

[Timer]
OnCalendar=hourly
RandomizedDelaySec=5m
Persistent=true

[Install]
WantedBy=timers.target
```

then `sudo systemctl daemon-reload && sudo systemctl enable --now
studentx-jobs-check.timer`. Each run prints what it listed, dropped and sent,
and this month's spending with each service against its limit (`journalctl -u
studentx-jobs-check.service`). For staging, `studentx-jobs-check-staging`
with the staging user and paths; staging can share the key or have its own.

### Best matches first

Signed-in students can see the jobs that suit their profile first: course,
university, expected graduation, year of study and location, compared on this
server (`app/jobs/matching.py`). Nothing is sent to another service, and
employers never see it. It is off until the privacy notice covers it (STX-80).

| Setting | Value |
| --- | --- |
| `JOBS_MATCHING` | `true` to switch it on; off when unset. Separate from the Jobs tab, which works either way, newest first |

Once on, students can turn it off in Settings, and those whose profile lacks a
course or graduation date are asked to add them. Restart the API after
changing it.

## Transactional email (Mailtrap, then Brevo)

Account and verification emails go out through Mailtrap. If Mailtrap
refuses one, the same email is sent through Brevo instead, using the
`BREVO_API_KEY` below. When Mailtrap says its daily limit is reached, the
backend stops asking it until the time Mailtrap gives (an hour if it gives
none), and Brevo sends everything in the meantime.

Brevo's free plan allows 300 emails a day, shared with campaigns. Days
when Brevo takes over use up campaign allowance.

| Setting | Value |
| --- | --- |
| `MAILTRAP_API_TOKEN` | Mailtrap > Sending Domains > API |
| `EMAIL_PROVIDERS` | optional, the order to try them in; default `mailtrap,brevo`. `brevo,mailtrap` makes Brevo first |

Every email is recorded in the `email_deliveries` table: which provider sent
it, whether it fell back, and what failed on the way. For example, emails
per day and provider over the last week:

```sql
SELECT DATE(created_at) AS day, status, provider, fell_back, COUNT(*)
FROM email_deliveries
WHERE created_at >= UTC_TIMESTAMP() - INTERVAL 7 DAY
GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3;
```

On staging, `POST http://fakes:9000/mailtrap/limit?on=1` makes the Mailtrap
stand-in refuse sends as if the limit was reached (`on=0` lifts it), and
`GET /mail` shows which provider each message went through.

## Promotional email (Brevo)

The backend sends transactional email (Mailtrap, with Brevo as backup; see
above). Promotional email is
sent from Brevo, to the members who agreed to it. Members who had an account
before consent was asked are opted in; new members opt in at sign-up, and
anyone can change it on their profile.

The backend keeps one Brevo list in step with that consent. Only consenting
members are sent to Brevo (email, first and last name, member id). Add to
the server's `.env`:

| Setting | Value |
| --- | --- |
| `BREVO_API_KEY` | an API key from Brevo > SMTP & API > API keys |
| `BREVO_LIST_ID` | the id of the members list |
| `BREVO_WEBHOOK_TOKEN` | a random value (as for the signing secrets below) |

Then:

1. Restart the application, and run `.venv/bin/flask --app wsgi brevo sync --dry-run`
   to see what will be sent, then `.venv/bin/flask --app wsgi brevo sync` to add every
   consenting member to the list.
2. In Brevo > Settings > Webhooks, add a marketing webhook to
   `https://api.studentx.co.ke/api/v1/integrations/brevo/webhook` for the
   "Unsubscribed" and "Marked as spam" events, with bearer authentication
   using `BREVO_WEBHOOK_TOKEN`. Members who unsubscribe from a campaign are
   then opted out on StudentX too.

After that, sign-ups and profile changes reach Brevo within seconds. Run
`brevo sync` again before each campaign to pick up anything missed (for
example while Brevo was unreachable); it is safe to run at any time.

## Signing secrets

The backend will not start unless these are set in the environment or `.env`.
Each must be at least 32 characters long.

| Setting | Used for |
| --- | --- |
| `SECRET_KEY` | Flask sessions, email-confirmation and password-reset links |
| `JWT_SECRET_KEY` | login sessions (access-token cookies) |
| `SECURITY_PASSWORD_SALT` | separating email-confirmation and password-reset links |

Generate a value with:

```sh
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Use different values in each environment, and never commit them. Any value
that has ever appeared in git history must be treated as compromised.

For local development, add the three settings to your own `.env`.

### Rotating the secrets

1. Generate three new values and put them in the server's `.env`. Do not paste
   them into tickets, chat or CI logs.
2. Deploy, then restart the application.
3. Check that `/healthz` shows the new revision.
4. Check that an old session no longer works. A browser that was logged in
   before the rotation should be sent back to the login page.

Rotating the keys, and this release itself, signs everyone out once.
Password-reset and email-confirmation links sent before the release stop
working, and users need to request a new one.

## Merchant registration and approval

Only a signed-in administrator can create merchant accounts
(`POST /api/v1/admin/merchants/register`). Students only see offers from
merchants an administrator has approved. Offers from merchants who are not
yet approved stay hidden, but they are not deleted.

**Before deploying**, run `docs/merchant-audit.sql` against production and
approve every legitimate merchant that has live offers. Until a merchant is
approved, its offers disappear from the student site.

The same query lists every merchant with its creation date. Registration did
not require a login before this change, and nothing records who created each
account. Review the list with the founders to confirm each merchant is
genuine.
