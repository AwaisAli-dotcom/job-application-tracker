# Job Application Tracker

[![CI](https://github.com/AwaisAli-dotcom/job-application-tracker/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/AwaisAli-dotcom/job-application-tracker/actions/workflows/ci.yml)

A private Django web app for tracking job applications from saved roles through interviews, offers, rejections, and withdrawals. Each user's applications and related records are protected by server-side ownership checks.

See [Operations and maintenance](docs/OPERATIONS.md) for CI, dependency updates,
deployment protection, service troubleshooting, backup/recovery and rollback.

## Features

- Public home, About, and Privacy pages
- Email-aware registration, login, POST logout, account editing, password change, and email password reset
- User-owned job applications with create, list, detail, edit, and delete workflows
- Import public job listing details into the Add form for review before saving
- Search by company, title, and location
- Filters by status, employment type, and application date range
- Sorting and pagination with query parameter preservation
- User-scoped CSV export with spreadsheet-formula protection
- Dashboard metrics, response/interview/offer rates, monthly activity, recent applications, deadlines, interviews, and reminders
- Kanban board with secure drag-and-drop status updates and an accessible dropdown fallback
- Status history timeline
- Interview rounds with schedule, mode, interviewer, location/link, outcome, and notes
- Private document uploads (up to 4 MiB total per save, including CV and cover letter together), document links, and in-app reminders with overdue visibility
- Work mode, source, structured salary range, currency, and deadline fields
- Friendly form validation and compact inline errors
- Friendly 403, 404, and 500 pages
- Automated Django and Playwright browser tests for the main user journeys and ownership checks
- Public sitemap and robots.txt, public search metadata, and noindex metadata on private pages

## Dashboard metric definitions

All metrics include only the signed-in user's records. "Submitted" means the
current status is anything other than Saved; moving a record back to Saved removes
it from submitted counts and rate denominators. Definitions are also available
under "How these metrics work" on the dashboard.

| Metric | Definition |
| --- | --- |
| Total Applications | All applications, including Saved. |
| Active Applications | Current status is Saved, Applied, Interview, Technical Test or Offer. |
| Interview stage | Current status is Interview or Technical Test; counts applications, not appointments. |
| Offers received | Submitted applications currently at Offer or with an Offer status-history entry. |
| Submitted this month | Submitted applications with an application date in the current Europe/Vilnius calendar month. |
| Submitted | All applications whose current status is not Saved. |
| Response rate | Submitted applications with a current/historical Interview, Technical Test, Offer or Rejected status, or any interview record, divided by Submitted. |
| Interview rate | Submitted applications with a current/historical Interview or Technical Test status, or any interview record, divided by Submitted. |
| Offer rate | Offers received divided by Submitted. |

Rates count each application once, are rounded to whole percentages, and are zero
when Submitted is zero. History refers to changes recorded by the normal edit and
Kanban workflows; it is not an immutable record of every administrative change.
The monthly chart includes Saved records, groups by application date and displays
the last six calendar months. Recent Activity lists the five most recently updated
application records; editing a related interview or reminder does not necessarily
update the parent application's timestamp.

CSV export always includes **all** the user's applications, regardless of current
list filters. Kanban confirms changes with the server before moving a card. After
an interrupted request it reads the saved status; if that cannot be confirmed, the
card stays locked until "Check saved status" succeeds.

## Tech Stack

- Python
- Django
- SQLite for local development
- Neon PostgreSQL in production
- HTML, CSS, and small vanilla JavaScript
- WhiteNoise for production static files
- Cloudflare R2 for private production uploads
- Brevo SMTP for production password-reset email (configured externally)
- django-axes and database-backed request throttling for sign-in and account recovery
- Gunicorn for production WSGI serving
- Vercel deployment from GitHub

## Job URL Import

On Add Application, paste the URL of a specific job posting and select **Import details**.
Review or edit the detected fields, then use **Save Application**. Importing creates no
application or document, preserves entered values, and keeps the pasted URL.
Imported optional fields stay inside the collapsed More details section until you
open it. New application forms start with a blank currency rather than assuming EUR.

The importer prefers schema.org `JobPosting` JSON-LD (including arrays and `@graph`).
A conservative metadata/title fallback recognizes explicit "Role at Company" titles.
It can detect company, title, location, employment type, work mode, structured salary,
currency, and source. Salary amounts retain their original period; review the inline
period warning because the tracker currently has no salary-period field.

Greenhouse listing URLs on `job-boards.greenhouse.io`, `job-boards.eu.greenhouse.io`,
and `boards.greenhouse.io` use the shared public Job Board API first, including
published pay-transparency ranges.
Company, title, and location come from the API. Explicit role/location statements
can refine generic locations and supply work mode or employment type when metadata
is missing. Explicit Hybrid/Remote/On-site and office-based wording is recognized;
combined location labels keep geography separate from work mode. If the API has no
pay ranges, explicitly labelled salary/pay/compensation ranges can be imported from
its content, including monthly gross pay. Currency codes and unambiguous euro/pound
symbols are recognized; a dollar sign alone does not imply USD. Arbitrary numbers
are ignored, and currency stays blank when no reliable currency is provided.
Missing values stay blank. Multiple pay ranges are selected only for an exact location
or clearly general range, never merged. The exact pasted URL is retained.
API failures fall back to the generic page importer within the same 8-second budget.
No API key is required and importing never submits a job application to Greenhouse.

Lever URLs on `jobs.lever.co/<site>/<posting-id>` and
`jobs.eu.lever.co/<site>/<posting-id>` use the matching global or EU public
[Postings API](https://github.com/lever/postings-api) first. Only individual published
postings are retrieved; the application-submission API is never used. The API supplies
title, location, commitment, workplace type, and structured salary where present.
Explicitly labelled pay text is a conservative fallback, not arbitrary numbers.
Lever plaintext descriptions and salary sections support monthly/yearly labels,
gross/net notation, spaced thousands, and separate bonus suffixes without annualizing
amounts or adding bonuses to the maximum. Reliable workplace types (including
Lever's `onsite` spelling) take priority; generic perks do not determine work mode.
Geography is separated from explicit work mode; uncertain values stay blank.
Company names come from matching public-page JobPosting metadata or a title that
ends with the exact API job title, never from title-casing the site slug. If the page
cannot be read or has no reliable company name, the available API fields are kept
and Company can be entered manually. Both requests share the existing 8-second
budget and protected fetcher. API failures fall back to the generic importer.

Support depends on the public page's data. LinkedIn, Indeed, and other platforms may
block ordinary requests; login, CAPTCHA, and JavaScript-only pages are not bypassed.
Manual entry remains available after a failed import. No credentials, paid scraping
APIs, or new dependencies are used.

Requests require login and CSRF, with a limit of 10 imports per user per minute.
Only public HTTP/HTTPS destinations on standard ports are accepted. All resolved IPs
and every redirect are checked; connections use the validated IP with normal TLS
hostname verification. Fetching is limited to 8 seconds, 3 redirects, and 1 MB of
uncompressed HTML or API JSON per response. The same protected fetcher handles both;
the generic importer still accepts HTML only. Content is held only in memory and is
not logged or stored.

## Local Setup

Use Python **3.14** (the `.python-version` runtime target). CI also tests Python
3.12. All runtime dependencies are pinned directly in the Vercel-compatible `requirements.txt`;
development adds Playwright with `requirements-dev.txt` and `constraints-dev.txt`.
No production database, storage or email credentials are needed locally.

Create and activate a virtual environment:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
pip install -r requirements.txt
python -m pip check
```

On Linux/macOS, activate with `source .venv/bin/activate` instead.

Create a local `.env` file using `.env.example`:

```powershell
Copy-Item .env.example .env
```

Set a real local `SECRET_KEY` in `.env`.
Keep `DEBUG=True`, `DATABASE_URL` and R2 credentials blank, and the console email
backend from the example. Never copy production credentials into a test environment.

Run migrations:

```powershell
python manage.py migrate
```

Create an admin user if needed:

```powershell
python manage.py createsuperuser
```

Start the development server:

```powershell
python manage.py runserver
```

Open:

```text
http://127.0.0.1:8000/
```

## Environment Variables

- `SECRET_KEY`: Required secret value for Django.
- `DEBUG`: `True` locally, `False` in production.
- `ALLOWED_HOSTS`: Comma-separated hostnames.
- `CSRF_TRUSTED_ORIGINS`: Comma-separated HTTPS origins for production.
- `DATABASE_URL`: PostgreSQL URL for production. Leave blank locally to use SQLite.
- `SECURE_SSL_REDIRECT`: Usually `True` in production.
- `SECURE_HSTS_SECONDS`: HSTS duration for HTTPS production deployments.
- `SECURE_HSTS_INCLUDE_SUBDOMAINS`: Whether HSTS includes subdomains.
- `SECURE_HSTS_PRELOAD`: Whether the domain is eligible for browser preload lists.
- `EMAIL_BACKEND`: SMTP or another production email backend when `DEBUG=False`.
- `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`: SMTP delivery settings.
- `EMAIL_TIMEOUT`: SMTP timeout in seconds (default 10).
- `DEFAULT_FROM_EMAIL`: Verified sender address for password-reset emails.
- `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_ENDPOINT_URL`: Private production document storage.
- `LOG_LEVEL`: Console logging level, such as `INFO` or `WARNING`.

## Running Tests

These commands explicitly use a credential-free isolated profile, even if a local
`.env` exists. They do not connect to Neon, R2 or Brevo:

```powershell
python manage.py check --settings=config.ci_settings
python manage.py test --settings=config.ci_settings
python manage.py makemigrations --check --dry-run --settings=config.ci_settings
```

Browser tests use a separate temporary SQLite database and local server. They never use your normal `db.sqlite3`:

```powershell
pip install -r requirements-dev.txt
python -m playwright install chromium
python scripts/run_browser_tests.py
```

On Linux CI, install Chromium OS dependencies with
`python -m playwright install --with-deps chromium`. Failure evidence and demo
screenshots are saved in ignored `.e2e-artifacts/`; traces/console mail can include
synthetic tokens, so keep them private. CI does not upload those artifacts.
`E2E_BASE_URL` accepts loopback test servers only; CI always creates its own isolated
server. Non-local browser writes are rejected, with no production override.

For deployment-shaped configuration review without production credentials:

```powershell
$env:CI_DEPLOYMENT_CHECK = '1'
python manage.py check --deploy --fail-level WARNING --settings=config.ci_settings
Remove-Item Env:CI_DEPLOYMENT_CHECK
```

For the dependency audits, workflow lint and synthetic recovery drill, use the
[local CI instructions](docs/OPERATIONS.md#local-equivalent). Install
`requirements-ci.txt` into a separate `.venv-ci` if you need auditing tools.

## Continuous integration

GitHub Actions runs Django checks/tests on Python 3.12 and 3.14, migration drift,
an isolated production-shaped check, Chromium journeys, dependency audits and
workflow validation. Dependabot proposes weekly Python/Actions updates; nothing
auto-merges. Review parent and transitive pins together when updating packages.

**Main is protected:** changes require an up-to-date pull request and a passing
`CI gate` from GitHub Actions, including for administrators. Peer approval is not
required for the sole maintainer. A blocking Vercel GitHub check also requires
`CI gate` before production promotion on the current Hobby plan.
See the [branch and deployment workflow](docs/OPERATIONS.md#branch-and-production-deployment-gates).
Use feature branches and PRs; do not push directly to main or bypass the gates.

## Production Notes

The app is deployed on Vercel at
`https://job-application-tracker-six-ecru.vercel.app/`, with Neon PostgreSQL,
Cloudflare R2 uploads, and SMTP settings supplied through Vercel environment variables.

Production should use:

- `DEBUG=False`
- A strong `SECRET_KEY`
- PostgreSQL through `DATABASE_URL`
- Correct `ALLOWED_HOSTS`
- Correct `CSRF_TRUSTED_ORIGINS`
- HTTPS
- Secure cookies
- Collected static files
- Console logging connected to the host's log collector

Collect static files:

```powershell
python manage.py collectstatic --noinput
```

Typical production command:

```text
gunicorn config.wsgi:application
```

A production build runs database migrations and collects static files through `vercel.json`.
Migrations run only on production builds. Do not point preview environments at the
production database. For another host, a normal release should run:

```text
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy
```

The host must provide HTTPS, database and R2 credentials, SMTP credentials, the
deployed host name, and the trusted HTTPS origin. Never commit these values.

## Security Model

- Private views require authentication.
- Every application lookup includes the current user.
- Interview, document, reminder, history, dashboard, Kanban, and export queries are user-scoped.
- Delete and status-changing actions require POST and Django CSRF protection.
- Passwords use Django's authentication system and are never stored as raw text.
- Failed sign-ins have a temporary cooldown; registration and password-reset requests are rate limited.
- Uploaded files are validated by type and size; only owners can request a short-lived download URL.
- Secrets, SQLite data, virtual environments, collected static files, and uploads are ignored by Git.

## Project Structure

```text
config/          Django project settings and URL configuration
application/     Models, forms, views, tests, migrations, templates, and static CSS
requirements.txt Python dependencies
requirements-dev.txt Playwright browser-test dependencies
requirements-ci.txt Isolated dependency-audit tooling
constraints-dev.txt Verified Playwright transitive dependency pins
scripts/         Audit, workflow lint, browser safety and synthetic recovery tools
.github/         CI workflow and Dependabot configuration
docs/OPERATIONS.md Maintenance, service recovery and release runbook
.env.example     Safe environment variable template
Procfile         Provider-neutral Gunicorn web process command
vercel.json      Production build and migration command
```

## Main URLs

- `/` - public home
- `/accounts/register/` - registration
- `/accounts/login/` - login
- `/dashboard/` - private dashboard
- `/applications/` - searchable application list and CSV export
- `/applications/kanban/` - status workflow board
- `/interviews/` - upcoming and past interview rounds
- `/admin/` - Django administration
- `/sitemap.xml` and `/robots.txt` - public search-engine discovery

## Screenshots

Add repository screenshots or a short demo GIF after the final visual review, using only demo data. Do not capture real job-search notes, private links, or credentials.

## External Checks

- Production email delivery and R2 upload/download need a real account-level smoke test; local tests use a console email backend and temporary file storage.
- Google Search Console needs your Google account and site verification before the public sitemap can be submitted.
- Email reminders, OAuth, AI features, and a separate API are outside the current project scope.
