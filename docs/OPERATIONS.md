# Operations and maintenance

This is a small, single-region portfolio application, not a highly available
service. Keep this runbook with the code. Provider quotas and interfaces change;
check the linked documentation and the owner's actual plan before relying on them.
Never paste credentials, reset links, private documents or provider log dumps into
issues, screenshots or chat.

## Environment separation

| Environment | Database / files / email |
| --- | --- |
| Local development | SQLite, local ignored `media/`, console email. No cloud credentials needed. |
| Django CI | Fresh temporary SQLite, in-memory test files/mail; no `.env` loading. |
| Browser CI | Own loopback server, temporary SQLite/media, console mail, mocked import responses. |
| Production-shaped check | `DEBUG=False`, secure cookies/HTTPS, WhiteNoise and R2/SMTP configuration using synthetic `.invalid` endpoints. No external connection is made. |
| Vercel preview | Must have its own disposable database/bucket or no private service access. Never share production data with untrusted PR builds. |
| Production | Vercel, Neon PostgreSQL, private Cloudflare R2, Brevo SMTP. Credentials belong only in the provider's environment settings. |

`config.ci_settings` overrides inherited service settings and skips `.env`. Use it
only for verification, never for a running user-facing deployment. Browser journeys
reject non-loopback `E2E_BASE_URL` values; GitHub Actions rejects **any** override
and always starts its own server. The old external-write override is removed.

## CI and release process

`.github/workflows/ci.yml` runs for pushes to `main` and pull requests into `main`:

- Django on Python 3.12 and 3.14: compatibility, full tests, system/migration checks,
  production-shaped deployment check; synthetic recovery drill on 3.14.
- Chromium: all existing Playwright methods against a separate local test server.
- Security: installed runtime, browser-only and CI-tool dependency graphs audited
  separately; a vulnerability causes failure.
- Workflow validation: checksum-verified actionlint checks YAML and expressions.
- **CI gate**: succeeds only if every job succeeds, including both Python versions.

Actions are pinned by commit SHA, the token has read-only contents permission,
checkout does not persist credentials, jobs have timeouts and pip downloads are
cached. No production secrets are configured or required. Raw browser traces,
screenshots and console mail logs are deliberately not uploaded to public CI.
Test failures still fail CI and report exception type and source locations; full
assertion/HTML payloads are suppressed because they can contain synthetic tokens.
Reproduce locally for detailed failures. Do not disable checks to fix a red build.

### Branch and production deployment gates

With the owner's authorization, both account-level protections were configured
on December 16, 2026, separately from the CI workflow in the repository:

| Protection | Configuration |
| --- | --- |
| GitHub classic branch rule | Exact branch `main`; pull requests required. |
| Required status check | **CI gate**, accepted from **GitHub Actions** (app ID 15368). |
| Up-to-date requirement | Enabled: test against the latest base before merging. |
| Peer approvals | Not required; no Code Owner or last-push approval requirement. The sole maintainer can merge their own passing PR. |
| Administrator bypass | Disabled for normal pushes/merges; rules apply to administrators and bypass roles. No PR bypass list added. |
| Force pushes / branch deletion | Both disallowed on `main`. |
| Vercel Deployment Check | **CI gate**, GitHub provider, **blocking Production** promotion. Available and saved on this project's **Hobby** plan without an upgrade. |

Inspect these in GitHub **Settings → Branches → main**, and Vercel **Settings →
Build and Deployment → Deployment Checks**. In the Vercel GitHub check selector,
enter a successful main commit SHA and enable **Show All Checks** to select the
existing `CI gate`. The normal push/PR workflow needs no new notification action,
API token or environment variable. These checks are separate from Vercel
Authentication/Deployment Protection; the site's existing access controls remain
unchanged.

Preview limitation observed during verification: its build currently fails closed
because `EMAIL_HOST`, `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD` are incomplete.
Do not copy production SMTP credentials into previews. A future preview-only
console-email/isolated-service configuration needs owner approval. The optional
Vercel preview status is not the required `CI gate`; browser CI runs against its
own isolated local server, and production retains its separate configured email.

#### Every future change

1. Update local main without rewriting history: `git switch main`, then
   `git pull --ff-only origin main`.
2. Create a named branch, such as `git switch -c fix/short-description`.
3. Implement, run relevant isolated tests, review the diff and commit on that branch.
4. Push the branch with `git push -u origin HEAD` and open a PR targeting `main`.
5. Wait for **CI gate** to pass. If main advances, merge `origin/main` into the
   branch, resolve conflicts and push normally so CI runs again. Do not force-push.
   A missing, pending or failed required check blocks merging.
6. Review the final diff and merge the PR normally. No second person's approval is
   needed; do not bypass the checks or edit protection settings to merge early.
7. The main push runs CI again for the merged commit. Vercel builds in parallel,
   but its blocking check must pass for that exact production commit before the
   production domain is promoted. The previous working deployment remains live
   while promotion waits. Confirm the new deployment is **Ready / Current**, its
   commit matches main, and read-only public smoke checks pass.
8. Synchronize local main with `git pull --ff-only origin main`. Branch cleanup is
   optional; never delete or reset main.

`vercel.json` is unchanged: production builds migrate first and then collect
static files; previews skip migrations. The promotion gate is **not a database
transaction or migration rollback**. Future schema changes still need review for
compatibility with the currently live version before a build applies them.

#### Safe protection verification and limits

Use a documentation-only branch and PR, not deliberately broken application code.
Inspect the PR's disabled merge action while **CI gate** is pending, then merge
only after it passes. On the resulting production deployment, observe the check
pending/holding promotion and subsequently passing for the exact merged SHA.
Do not test force-push/deletion protections with destructive Git operations or
manufacture a failed production deployment. Follow the PR path even for this
verification; do not push directly to main.

GitHub Free enforces this rule because the repository is public; making it private
requires checking plan eligibility again. This Hobby project exposes GitHub
Deployment Checks for free; no subscription was purchased. Normal build/usage
quotas still apply, and a passing gate does not guarantee external service health.
If native deployment checks become unavailable, keep the protected-main PR gate
as the free baseline and do not replace it with an unreviewed deployment service.

An owner can still deliberately edit repository rules or use Vercel **Force
Promote**/manual deployment overrides. Neither protection is an immutable barrier
against the account owner. Keep overrides exceptional and separately authorized;
never treat them as the routine release path. See [GitHub branch rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/managing-a-branch-protection-rule)
and [Vercel Deployment Checks](https://vercel.com/docs/deployment-checks).

### Local equivalent

In a fresh Python 3.14 environment (PowerShell activation as in the README):

```text
python -m pip install -r requirements-ci.txt
python -m pip check
python manage.py check --settings=config.ci_settings
python manage.py test --settings=config.ci_settings
python manage.py makemigrations --check --dry-run --settings=config.ci_settings
python scripts/recovery_drill.py
python -m playwright install chromium
python scripts/run_browser_tests.py
python scripts/audit_dependencies.py runtime
python scripts/audit_dependencies.py development
python scripts/audit_dependencies.py ci
python scripts/check_workflows.py
```

For the production-shaped check, set `CI_DEPLOYMENT_CHECK=1` **for that command**:

```powershell
$env:CI_DEPLOYMENT_CHECK = '1'
python manage.py check --deploy --fail-level WARNING --settings=config.ci_settings
Remove-Item Env:CI_DEPLOYMENT_CHECK
```

This verifies configuration, not real PostgreSQL, R2 or SMTP connectivity. The
normal `manage.py` commands use your chosen local `.env`; do not run tests with a
production connection string. Python 3.14 is the Vercel/runtime target in
`.python-version`; CI also exercises 3.12. Playwright on Linux needs
`python -m playwright install --with-deps chromium` (OS package permissions needed).

## Dependencies and security maintenance

Keep pip and the existing requirements approach:

| File | Purpose |
| --- | --- |
| `requirements.txt` | Flat manifest containing pinned runtime roots and transitive versions, compatible with the Vercel build parser. |
| `requirements-dev.txt` / `constraints-dev.txt` | Same runtime plus pinned Playwright and its dependencies. |
| `requirements-ci.txt` | Development plus pip-audit and patched audit-tool dependencies. Use a separate CI venv. |

The pins improve repeatability; they are not a hash-locked supply-chain
guarantee. Audit-tool transitives may change within their declared compatibility
ranges. Cached packages are still subject to the pinned requirements, not trusted
simply because a cache exists. Chromium must be reinstalled after a Playwright pin
changes.

Keep the runtime manifest flat: Vercel CLI 69.2.0 failed before dependency installation
when it tried to resolve `-c constraints.txt`. Runtime pins now live directly in
`requirements.txt`; the separate runtime constraints file is no longer needed.
The audit script rejects runtime includes/unpinned entries and verifies that the
manifest lists the complete installed runtime dependency graph. Development-only
includes and `constraints-dev.txt` remain supported by pip.

Dependabot checks Python and GitHub Actions weekly on Monday, groups ordinary
minor/patch maintenance and security updates separately, and limits open PRs.
There is **no automatic merging**. The owner should enable Dependabot alerts and
security updates in GitHub **Settings → Advanced Security / Code security** if
not already enabled (account state has not been verified). Review changelogs,
direct and transitive pins together, audit, run the full CI, then merge through a
PR. Major updates should be considered individually. Refresh the actionlint
version/checksum in `scripts/check_workflows.py` manually when appropriate.

`scripts/audit_dependencies.py` audits the installed closure of each requirements
file, subtracting runtime from development and development from CI. This avoids
mislabeling unrelated local packages as production vulnerabilities. It uses public
package-advisory data, not application secrets. It does not update packages.

The December 16 local inventory still had **76 advisory entries across five
packages**: certifi (2), filelock (41), msgpack (1), pip (8), pypdf (24). These are
absent from the runtime/browser graphs. The isolated CI environment uses patched
certifi 2026.11.20, filelock 4.6.1, msgpack 1.2.4 and pip 26.3.1, and does not need
pypdf. The original local environment is unchanged; updating its unrelated tools
requires separate owner approval. Do not interpret 76 advisory entries as 76
independent production vulnerabilities.

## Services, configuration and failure behavior

Environment **names** only; store actual values outside Git. `.env.example` is a
local template, not a production configuration to copy unchanged.

| Service | Configuration names | Failure, health check and recovery |
| --- | --- | --- |
| Vercel | `VERCEL`, `VERCEL_ENV` (provider), `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `SECURE_SSL_REDIRECT`, `SECURE_HSTS_SECONDS`, `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD`, `LOG_LEVEL` | Build/function outage can affect the whole app. Check deployment SHA, build/function logs, domains and [Vercel status](https://www.vercel-status.com/); recover via the rollback procedure below. Function duration/body/usage/log-retention limits depend on plan. The app allows 4 MiB **combined** attachments per save, leaving overhead below the documented default 4.5 MB request limit. |
| Neon | `DATABASE_URL` (TLS required in production connection options) | Most private pages and database-backed throttling fail if the DB is unavailable; a public homepage alone is not a DB health check. Check Neon project/branch/compute status, usage, connection limit and [Neon status](https://neonstatus.com/). Verify the intended branch and connection settings, allow suspended compute to wake, then investigate logs. Never reset data as a connectivity fix. |
| Cloudflare R2 | `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_ENDPOINT_URL` | Upload/download/cleanup can fail while other features work. Check bucket, token scope, usage, request errors and [Cloudflare status](https://www.cloudflarestatus.com/). Restore connectivity/permissions first; investigate missing objects separately. |
| Brevo | `EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `EMAIL_TIMEOUT`, `DEFAULT_FROM_EMAIL` | Password-reset delivery can fail; normal login/account data still work. Check transactional logs, sender/domain verification, quota, SMTP status and [Brevo status](https://status.brevo.com/). Fix configuration/delivery and have the user request a fresh link. |
| GitHub | No runtime env vars; repository integration uses provider-managed authorization | Source/CI outages block verified releases; the existing deployment may remain available. Check [GitHub status](https://www.githubstatus.com/) and Actions runs. Re-run transient failures only after investigating; never bypass red tests. |
| Greenhouse | No API credentials | Global/EU public Job Board APIs may block, rate-limit or change schema. Adapter falls back to safe generic HTML import; if both fail, manual entry remains available. Check a public posting/API without login or protection bypass. |
| Lever | No API credentials | Global/EU public Postings APIs have the same fallback/manual-entry boundary. An importer failure is not a reason to relax SSRF or bot-protection rules. |

Actual account plans, billing, quotas, backup windows, log retention and credential
permissions cannot be inferred from repository configuration. Check their owner
dashboards. Published free tiers are not uptime guarantees: Brevo currently lists
300 sends/day; Neon Free has a short restore window; R2 includes a usage allowance
but storage/operations above it may cost money. Vercel function/compute and GitHub
Actions/storage allowances vary. Set provider budget/usage alerts where available
only with owner approval; no subscriptions were created here.

References: [Vercel function limits](https://vercel.com/docs/functions/limitations),
[R2 pricing](https://developers.cloudflare.com/r2/pricing/),
[Brevo Free limits](https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan).

## Database backup and recovery

### Owner: verify recovery capability before an incident

1. Open Neon → the production project. Record the **branch**, PostgreSQL version,
   current plan and history/restore window in a private operations note.
2. In **Settings → Postgres**, verify the configured history window and oldest
   restorable time. [Neon's published limits](https://neon.com/docs/postgres/backup-restore/backups)
   currently allow up to 6 hours Free, 7 days Launch or 30 days Scale; these are
   maximums, not proof this project has that retention.
3. Create a **new isolated recovery branch** at a chosen point in time using the
   Neon restore/branch workflow. Never choose an action that overwrites production.
   Inspect any branch-usage cost before creating it. Keep restored private data
   private; disable email and use no writable production R2 credentials.
4. Record the application commit and applied migrations corresponding to the
   recovery point. Check `showmigrations` / `migrate --plan` on that isolated DB.
   Test with compatible code before applying newer forward migrations there.
5. Inspect row counts, owners and relationships without exporting personal values
   into tickets. Verify document metadata against read-only storage access.
6. Agree with the owner on recovery point/data loss before changing any production
   connection. Promotion/connection changes require explicit approval.

### Logical PostgreSQL export option (manual, not performed in this phase)

Use a supported `pg_dump` client at least as new as the server. Configure named
libpq services in a protected service file and credentials in a protected password
file **outside the checkout**. Use `PGSERVICEFILE` / `PGPASSFILE` and restricted file
permissions. Do not put database URLs or passwords in command arguments, history,
workflow logs or repository files. Store encrypted backups in approved private
storage with a chosen retention policy.

```text
pg_dump --dbname=service=tracker_source --format=custom --no-owner --no-acl --file=/PRIVATE_PATH/tracker.dump
pg_restore --dbname=service=tracker_isolated_recovery --no-owner --no-acl --exit-on-error /PRIVATE_PATH/tracker.dump
```

`tracker_isolated_recovery` must identify a **fresh separate database**. Double-check
its host/branch in the private console first. Do not use `--clean`, overwrite an
existing production DB or restore credentials accidentally. Use an owner-approved
read-only/source role where practical. Backups contain personal data and password
hashes; never commit them. After restore, verify migrations, login in isolation,
application ownership, history, interviews, reminders and document metadata.

`python scripts/recovery_drill.py` exercises logical export/import with synthetic
records in two new temporary SQLite databases, then checks related rows, password
hash functionality, migration state and copied file bytes. It neither tests Neon
PITR nor validates PostgreSQL-specific restore behavior. A real isolated Neon
restore remains an owner task. No production backup was exported here.

Database backups contain **document metadata, not R2 file bytes**. A restored DB may
reference an object deleted after the recovery point, or miss a newer object. Keep
storage inventory/recovery expectations separate. Do not delete apparently orphaned
objects during a restore.

## Private document storage reliability

The application requests owner-scoped downloads before issuing a signed R2 URL
(300-second lifetime). The URL itself is a bearer credential until it expires;
never share it or log its query string. A missing object returns 404; service errors
reach the friendly error page/logs. This is not a periodic storage-health probe.

Uploads use the existing private storage and DB transaction. A failed application
save attempts to delete newly uploaded files. Replacement/deletion schedules file
cleanup **after** database commit. R2 is not part of the database transaction:
network failure during cleanup can leave an orphan even when the DB is correct.
Cleanup is best-effort, logs `file_ref` (first 12 SHA-256 characters of the object
key) and exception class, continues with other files and preserves the original
save error. There is no automatic production reconciliation/deletion job.

Owner checks in Cloudflare:

- R2 bucket **Settings**: public `r2.dev` access and public custom domains disabled;
  no public access policy. Private bucket state is not proven by Django settings.
- Token: Object Read & Write scoped to this bucket only; no unnecessary account
  administration. Confirm read/write/delete operations needed by Django. See
  [R2 token permissions](https://developers.cloudflare.com/r2/api/tokens/).
- Review lifecycle rules before enabling any expiry; automatic expiry can break
  saved CV links. Confirm available object-recovery/backup arrangements rather
  than assuming S3-compatible APIs imply versioned backups.
- Review storage bytes, read/write operations and billing/quotas.

For failed cleanup: keep the timestamp and file reference, fix service access,
then privately compare document file keys in a read-only DB query with the bucket
inventory. Hash candidate keys locally to correlate `file_ref`; do not publish
filenames or inventory. Recheck that no live document references a candidate and
that it is outside active transactions/recovery work. Any eventual deletion needs
an approved separate maintenance action and a recovery plan. Do not rerun uploads
blindly or delete whole prefixes. For a missing object, restore from an independently
available copy or ask its owner to re-upload after explaining the loss.

## Password-reset email reliability

Use Brevo's **SMTP credentials**, not the account login password. Verify the sender
and domain, including provider-recommended SPF/DKIM setup. Check transactional
delivery logs, suppression/bounce status and current daily quota in Brevo. The
console backend is correct locally; it is not production email delivery.

Django's password-reset form deliberately gives the same completion page for
unknown accounts and delivery errors to avoid account enumeration. An SMTP error
therefore may not appear in the browser. The production formatter keeps the error
type/source location but removes recipient, credentials and exception payload.
Review Vercel function logs and Brevo delivery events privately. Repeated attempts
can hit the app's rate limit; do not loop reset requests as a health check.

Manual smoke test: on your own account, request **one** reset from the production
Forgot password page. Check inbox/spam and Brevo event status, follow the HTTPS
link on the correct production domain, choose a new password, then log in. Do not
share the link, password or SMTP key. Never send test mail to other users. This
phase does not send production email or verify inbox delivery.

## Logs and troubleshooting

Production console logs use UTC timestamps, severity, logger name, exception
class and source basenames/line numbers. HTTP errors log the route pattern, not
private IDs, query strings or request bodies. SQL payloads and account-email
details are suppressed; URL/email/credential-like values are redacted. SDK debug
logging is disabled. Local debug logging can be more detailed; do not share raw
local logs. Redaction reduces risk, it is not permission to log personal data.

| Symptom | First checks |
| --- | --- |
| Private pages fail but home works | Database connection/compute/limits; safe exception class such as OperationalError. |
| Upload fails, form still displayed | File validation/combined budget first, then R2 permissions/connectivity and application error timestamp. Check for cleanup failures. |
| Download 404 | Correct owner/ID, document metadata and existence of the private object. Do not expose another user's key. |
| Download 500 | R2 connectivity/signing credentials/clock; inspect safe error class in logs. |
| Reset page succeeds but no email | Brevo SMTP/sender/quota/suppression; completion page does not prove delivery. |
| Import fails | Manual entry is safe; provider may block or change. No raw HTML/URL queries are logged. Reproduce with mocked fixtures, never bypass network security. |
| CI audit fails or advisory service times out | Read advisory/package scope. Fix compatible pins or retry a confirmed transient outage; do not ignore vulnerabilities or skip the job. |
| Unexpected 500 | Correlate deployment SHA, timestamp, route and exception location. Reproduce with synthetic data; do not turn production DEBUG on. |

Check provider log retention/access in the owner dashboard. There is no paid error
tracker or permanent audit-log store. Do not add request bodies, raw exception
payloads, SQL or reset tokens to get more diagnostic detail.

## Failed deployment / rollback

1. Stop further releases. Identify the last successful **CI run and production
   deployment SHA** in GitHub Actions and Vercel, not merely the newest Git commit.
2. Inspect the failed job/build/function logs without copying secrets. Decide
   whether the problem is code, environment, provider availability or migration.
3. Compare migrations between those commits and the actual DB migration state.
   Vercel code rollback does **not** roll back the database or R2. If a new schema
   is incompatible with old code, prefer a forward fix; do not reverse/drop data
   or restore over production without a separately approved plan.
4. After owner approval and compatibility review, use Vercel **Project → Production
   Deployment → Instant Rollback**, select the known working deployment and review
   the confirmation. [Hobby currently permits the immediately previous deployment](https://vercel.com/docs/instant-rollback);
   other targets depend on plan/retention. Verify the selected environment/settings.
   Alternatively, review a normal revert commit/forward fix through CI and PRs.
   Never rewrite history, force-push or reset the database.
5. Check the production domain, static CSS, public pages, login availability,
   sitemap and friendly 404 using GET only. Owner-only smoke checks for private
   workflows should use the owner's account, not other users' data.
6. Record outcome and data/schema compatibility. Review whether automatic
   production-domain assignment needs explicitly resuming after rollback before
   the next release. Re-run full CI on the follow-up fix.

No production rollback, restore, R2 inventory/deletion or external settings change
is performed by this runbook or CI.

## Release/operator checklist

- [ ] Exact commit passes all CI jobs; required **CI gate** is genuinely enforced.
- [ ] Vercel Git link, production branch, domain promotion checks and preview
  isolation verified by owner; do not alter deployment protection casually.
- [ ] Environment variable names match README; values remain private; DEBUG is off.
- [ ] Neon configured restore window/oldest point and isolated restore verified.
- [ ] R2 private access, bucket-scoped token, retention and missing-file recovery reviewed.
- [ ] Brevo sender verification, quota and a single own-account reset delivery verified.
- [ ] Usage/cost/log-retention limits reviewed in each actual account.
- [ ] Production GET checks succeed for `/`, `/about/`, `/privacy/`, login/register,
  sitemap, robots, a static asset and an unknown page. Anonymous private URLs
  redirect to login; do not create production test records.
- [ ] New migrations, if any in a future release, reviewed for forward/rollback compatibility.
- [ ] Dependabot PRs reviewed regularly; no auto merge; local-only tool advisories
  handled separately with owner approval.

Public GETs and local mocked tests cannot establish real backup retention, private
bucket settings, SMTP delivery, account quotas or deployment gating. Keep these
items explicitly unverified until the owner completes and records them.
