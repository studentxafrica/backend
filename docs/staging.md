# Staging

Changes are tried on staging before they reach students. A push to `staging`
deploys the staging sites and API; a push to `master` deploys production.

| | Production | Staging |
| --- | --- | --- |
| Branch (all repositories) | `master` | `staging` |
| Student site | `studentx.co.ke` | `staging.studentx.co.ke` |
| Admin portal | `admin.studentx.co.ke` | `staging.admin.studentx.co.ke` |
| API | `api.studentx.co.ke` | `staging.api.studentx.co.ke` |
| Server user and checkout | `studentx`, `~/backend` | `studentx-staging`, `~/backend` |
| gunicorn service and port | `studentx-backend`, 6060 | `studentx-backend-staging`, 6061 |
| Database | production | `studentx_staging`, made-up data only |
| Redis database | 0 | 1 |
| Email | Mailtrap, then Brevo | Mailtrap test inbox only; nobody real is emailed |

The merchant portal has no staging copy yet.

Staging never holds copies of real students' data. Its accounts are made up,
and its emails all land in a Mailtrap test inbox.

## How a change reaches students

1. Open a pull request into `staging`. The tests run.
2. Merge it. The staging sites and API deploy, and new migrations run on the
   staging database.
3. Check it on `staging.studentx.co.ke`.
4. Merge `staging` into `master` (a pull request from `staging` to `master`).
   Production deploys, and the release is published on GitHub. Label pull
   requests `feature` or `breaking` when they are opened; that sets the
   release number (see Releases in deployment.md).

A fix made straight on `master` must also be merged into `staging`, or the
next release from `staging` will undo it.

## One-time setup

Do the steps in this order: DNS first, because the certificates in steps 2
and 3 need it.

### 1. DNS

The zone for `studentx.co.ke` is served by the web host (name servers
`ns3/ns4.sinosoft.guru`), so edit it in cPanel's Zone Editor.

| Name | Type | Value | Now |
| --- | --- | --- | --- |
| `staging.api.studentx.co.ke` | A | `161.97.72.130` | points at the web host (`46.62.173.211`); change it |
| `staging.admin.studentx.co.ke` | A | `46.62.173.211` | missing; cPanel adds it when you create the subdomain in step 2 |
| `staging.studentx.co.ke` | A | `46.62.173.211` | already right |

Check: `dig +short staging.api.studentx.co.ke` prints `161.97.72.130`.

### 2. Web host (cPanel)

1. **Domains**: set the document root of `staging.studentx.co.ke` to
   `public_html/staging.studentx.co.ke`. Create `staging.admin.studentx.co.ke`
   with document root `public_html/staging.admin.studentx.co.ke`. The deploy
   workflows upload to exactly these folders.
   A subdomain can't be created over a DNS record added by hand. Remove the
   record first; creating the subdomain adds it back.
2. **SSL/TLS Status**: this account leaves new subdomains out of AutoSSL.
   Include `staging.admin.studentx.co.ke` and run AutoSSL. `staging.studentx.co.ke`
   is already covered by the `*.studentx.co.ke` certificate.
3. In each of the two folders, add these rules to the top of `.htaccess`,
   keeping the PHP settings cPanel put there. They send every page to the
   app, force https, and keep staging out of search results:

   ```apache
   RewriteEngine On
   RewriteCond %{HTTPS} off
   RewriteRule ^ https://%{HTTP_HOST}%{REQUEST_URI} [L,R=301]
   RewriteRule ^drops/?$ index.html [L]
   RewriteCond %{REQUEST_FILENAME} !-f
   RewriteCond %{REQUEST_FILENAME} !-d
   RewriteRule ^ /index.html [L]
   Header always set X-Robots-Tag "noindex, nofollow"
   ```

   The `/drops` line matches the live site's `.htaccess`; the admin portal
   doesn't need it. Deploys never touch `.htaccess`.
4. Optional: **Directory Privacy** can put a password on both folders, so only
   the team can open staging.

### 3. API server

Log in to `161.97.72.130` as a user with sudo.

**The user.** Staging gets its own Linux user, so its code cannot read
production's settings or signal production's processes.

```sh
sudo adduser --disabled-password --gecos "" studentx-staging
sudo install -d -m 700 -o studentx-staging -g studentx-staging /home/studentx-staging/.ssh
```

Put the GitHub Actions deploy key's public line (the one in
`/home/studentx/.ssh/authorized_keys` that GitHub deploys use) into
`/home/studentx-staging/.ssh/authorized_keys`, owned by `studentx-staging`
with mode 600. Copy only that line, not personal keys.

**The code.** As `studentx-staging` (`sudo -iu studentx-staging`), make a key
for reading the repository:

```sh
ssh-keygen -t ed25519 -N "" -f ~/.ssh/github -C "studentx-staging on the API server"
printf 'Host github.com\n  IdentityFile ~/.ssh/github\n  IdentitiesOnly yes\n' >> ~/.ssh/config
cat ~/.ssh/github.pub
```

Add the printed key in GitHub: backend repository > Settings > Deploy keys,
read-only. Then:

```sh
git clone -b staging git@github.com:studentxafrica/backend.git ~/backend
cd ~/backend
/home/studentx/backend/.venv/bin/python --version   # use the same Python version as production
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

**The database.** As the sudo user:

```sh
sudo mariadb <<'SQL'
CREATE DATABASE studentx_staging CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
CREATE USER 'studentx_staging'@'localhost' IDENTIFIED BY '<a new password>';
GRANT ALL PRIVILEGES ON studentx_staging.* TO 'studentx_staging'@'localhost';
SQL
```

This user can reach only the staging database.

**The settings.** As `studentx-staging`, create `~/backend/.env` with mode 600.
Generate every secret fresh, with
`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`. Never reuse
production's, or production sign-ins would work on staging.

```sh
DB_HOST=localhost
DB_PORT=3306
DB_NAME=studentx_staging
DB_USER=studentx_staging
DB_PASSWORD=<the password above>

# Redis is shared with production. Database 1 keeps staging's rate limits apart.
REDIS_DB=1
# If production's .env sets REDIS_HOST, REDIS_PORT or REDIS_PASSWORD, copy them.

SECRET_KEY=<new>
JWT_SECRET_KEY=<new>
SECURITY_PASSWORD_SALT=<new>

# Links in emails
FRONTEND_URL=https://staging.studentx.co.ke
FRONTEND_BASE_URL=https://staging.studentx.co.ke
BACKEND_URL=https://staging.api.studentx.co.ke

# Every email goes to the Mailtrap test inbox (Mailtrap > Email Testing > Inboxes:
# the number in the inbox's address is its id). The token needs access to that inbox.
MAILTRAP_API_TOKEN=<token>
MAILTRAP_SANDBOX_INBOX_ID=<inbox id>
EMAIL_PROVIDERS=mailtrap
# No BREVO_ settings: staging must not reach the members list or send through Brevo.

# A separate free Cloudinary account keeps test uploads out of production's media.
# Production's keys also work, but then staging's uploads sit alongside real ones.
CLOUDINARY_CLOUD_NAME=<name>
CLOUDINARY_API_KEY=<key>
CLOUDINARY_API_SECRET=<secret>
```

**The tables and accounts.** Production's earliest migrations alter tables
that already existed, so they can't build a database from empty. Create the
tables from the models, then record that they are up to date:

```sh
cd ~/backend
STAGING_ADMIN_PASSWORD='<choose one>' STAGING_MERCHANT_PASSWORD='<choose one>' \
  FLASK_ENV=production .venv/bin/python staging-env/scripts/seed.py
FLASK_ENV=production .venv/bin/alembic stamp head
```

This creates the admin `staging-admin` and an approved merchant
`shopzetu@staging.invalid`, with the passwords given. Keep them in the team's
password manager. Students sign up on the staging site as usual. Their
confirmation emails arrive in the Mailtrap test inbox.

**The service.** As the sudo user, first check that port 6061 is free
(`ss -ltn | grep 6061` prints nothing), since other apps share this server.
Look at production's unit with `systemctl cat studentx-backend`, then create
`/etc/systemd/system/studentx-backend-staging.service` the same way, with
these differences: the user, the paths, the port and fewer workers.

```ini
[Unit]
Description=StudentX API (staging)
After=network.target mariadb.service redis-server.service

[Service]
User=studentx-staging
Group=studentx-staging
WorkingDirectory=/home/studentx-staging/backend
Environment=FLASK_ENV=production
ExecStart=/home/studentx-staging/backend/.venv/bin/gunicorn --workers 2 --bind 127.0.0.1:6061 wsgi:app
Restart=always

[Install]
WantedBy=multi-user.target
```

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now studentx-backend-staging
curl -s http://127.0.0.1:6061/healthz
```

`FLASK_ENV=production` selects the production settings class, which reads
this checkout's `.env`. That is what makes it staging.

**The address.** As the sudo user, create
`/etc/nginx/sites-available/studentx-backend-staging`:

```nginx
server {
    listen 80;
    server_name staging.api.studentx.co.ke;
    client_max_body_size 10M;

    location / {
        proxy_pass http://127.0.0.1:6061;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

```sh
sudo ln -s /etc/nginx/sites-available/studentx-backend-staging /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d staging.api.studentx.co.ke
curl -s https://staging.api.studentx.co.ke/healthz
```

**Job adverts (optional).** To try collecting job adverts on staging, add the
sample employers and set up the daily timer as in "Collecting job adverts" in
deployment.md, with the `studentx-staging` user and paths:

```sh
FLASK_ENV=production .venv/bin/flask --app wsgi jobs add-sample-sources
FLASK_ENV=production .venv/bin/flask --app wsgi jobs collect
```

The sample command only runs where email goes to the Mailtrap test inbox
(`MAILTRAP_SANDBOX_INBOX_ID` is set), so it can't be run on production by
mistake.

To try the AI check too, add `ANTHROPIC_API_KEY` (and `OPENAI_API_KEY` for
the fallback) to staging's `.env` and set up its hourly timer ("The AI check"
in deployment.md). Without a key, adverts that pass the keyword check go
straight to review, as before.

### 4. GitHub

Nothing needs adding. The backend workflow uses the existing
`DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS` and `DEPLOY_HOST` for both, and GitHub
creates the `staging` environment on its first deploy. Optional: under
Settings > Environments > production, add required reviewers so that
production deploys wait for approval.

### 5. Switching production to `master`

Until now `staging` has been production's branch in the backend and the
admin portal. Switch in this order, after steps 1 to 4 work. Merge nothing
else into `staging` until the switch is done, or it would go straight to
production in step 5c.

1. **Backend**: merge the pull request that adds this file into `staging`.
   The push deploys the staging API, not production.
2. **Backend server**: as `studentx`, rename the checked-out branch. The code
   does not change:

   ```sh
   cd ~/backend && git branch -m staging master
   ```

3. **Backend**: fast-forward `master` to `staging`:

   ```sh
   git fetch origin && git push origin origin/staging:refs/heads/master
   ```

   This deploys the same code to production through the new workflow.
   `/healthz` on `api.studentx.co.ke` should show that commit.
4. **Admin portal**: merge its pull request into `staging` (the staging admin
   portal deploys), then `git push origin origin/staging:refs/heads/master`
   (the live admin portal deploys from `master`, same code).
5. **Student site**: merge its pull request into `master` (the live site
   redeploys, same code), then `git push origin origin/master:refs/heads/staging`
   (the staging site deploys).

Each push is a fast-forward. If git refuses one, stop and check rather than
forcing it.
