"""Run with: python -m unittest discover -s tests/e2e -v"""

import os
import json
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import urlopen
from uuid import uuid4
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / '.e2e-artifacts'
PASSWORD = f'E2eSafePass{secrets.token_urlsafe(12)}!'
CHANGED_PASSWORD = f'ChangedE2ePass{secrets.token_urlsafe(12)}!'
RESET_PASSWORD = f'ResetE2ePass{secrets.token_urlsafe(12)}!'


class BrowserJourneys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.external_url = os.getenv('E2E_BASE_URL', '').rstrip('/')
        cls.temp_dir = tempfile.TemporaryDirectory(prefix='job-tracker-e2e-')
        cls.server = None
        cls.server_log = None
        cls.failed = False

        if cls.external_url:
            host = urlparse(cls.external_url).hostname
            if host not in {'127.0.0.1', 'localhost'} and os.getenv('E2E_ALLOW_EXTERNAL_WRITES') != '1':
                raise RuntimeError('External E2E writes require E2E_ALLOW_EXTERNAL_WRITES=1.')
            cls.base_url = cls.external_url
        else:
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]

            cls.base_url = f'http://127.0.0.1:{port}'
            env = os.environ.copy()
            env.update({
                'DATABASE_URL': '',
                'DEBUG': 'True',
                'SECRET_KEY': secrets.token_urlsafe(60),
                'ALLOWED_HOSTS': '127.0.0.1,localhost',
                'EMAIL_BACKEND': 'django.core.mail.backends.console.EmailBackend',
                'E2E_DATABASE_PATH': str(Path(cls.temp_dir.name) / 'e2e.sqlite3'),
                'E2E_MEDIA_ROOT': str(Path(cls.temp_dir.name) / 'media'),
                'PYTHONUNBUFFERED': '1',
            })
            env.pop('VERCEL', None)
            cls.server_log = open(Path(cls.temp_dir.name) / 'server.log', 'w+', encoding='utf-8')
            subprocess.run(
                [sys.executable, 'manage.py', 'migrate', '--noinput'],
                cwd=ROOT, env=env, check=True, stdout=cls.server_log, stderr=subprocess.STDOUT,
            )
            cls.server = subprocess.Popen(
                [sys.executable, 'manage.py', 'runserver', f'127.0.0.1:{port}', '--noreload'],
                cwd=ROOT, env=env, stdout=cls.server_log, stderr=subprocess.STDOUT,
            )

            for _ in range(60):
                if cls.server.poll() is not None:
                    raise RuntimeError('The isolated Django server exited before browser tests began.')
                try:
                    with urlopen(cls.base_url, timeout=1) as response:
                        if response.status == 200:
                            break
                except (OSError, URLError):
                    time.sleep(0.25)
            else:
                raise RuntimeError('The isolated Django server did not start.')

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'browser'):
            cls.browser.close()
            cls.playwright.stop()
        if cls.server:
            cls.server.terminate()
            try:
                cls.server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                cls.server.kill()
                cls.server.wait(timeout=10)
        if cls.server_log:
            cls.server_log.flush()
            if cls.failed:
                ARTIFACTS.mkdir(exist_ok=True)
                shutil.copyfile(cls.server_log.name, ARTIFACTS / 'server.log')
            cls.server_log.close()
        cls.temp_dir.cleanup()

    def setUp(self):
        self.context = self.browser.new_context(
            base_url=self.base_url,
            viewport={'width': 1440, 'height': 900},
            timezone_id='Europe/Vilnius',
            accept_downloads=True,
        )
        self.context.tracing.start(screenshots=True, snapshots=True, sources=True)
        self.page = self.context.new_page()
        self.page_errors = []
        self.page.on('pageerror', lambda error: self.page_errors.append(str(error)))

    def tearDown(self):
        failures = self._outcome.result.failures + self._outcome.result.errors
        failed = any(test is self for test, _ in failures)
        if failed:
            type(self).failed = True
            ARTIFACTS.mkdir(exist_ok=True)
            self.page.screenshot(path=str(ARTIFACTS / f'{self._testMethodName}.png'), full_page=True)
            self.context.tracing.stop(path=str(ARTIFACTS / f'{self._testMethodName}.zip'))
        else:
            self.context.tracing.stop()
        self.context.close()
        self.assertEqual(self.page_errors, [], 'Unexpected browser JavaScript errors')

    def register(self):
        username = f'e2e_{uuid4().hex[:10]}'
        self.page.goto('/accounts/register/')
        self.page.locator('[name="username"]').fill(username)
        self.page.locator('[name="email"]').fill(f'{username}@example.test')
        self.page.locator('[name="password1"]').fill(PASSWORD)
        self.page.locator('[name="password2"]').fill(PASSWORD)
        self.page.get_by_role('button', name='Create Account').click()
        expect(self.page).to_have_url(re.compile(r'/dashboard/$'))
        return username

    def logout(self):
        self.page.locator('summary[aria-label="Open account menu"]').click()
        self.page.get_by_role('button', name='Log out').click()

    def login_import_user(self):
        username = getattr(type(self), 'import_username', None)
        if username is None:
            type(self).import_username = self.register()
            return
        self.page.goto('/accounts/login/')
        self.page.locator('[name="username"]').fill(username)
        self.page.locator('[name="password"]').fill(PASSWORD)
        self.page.get_by_role('button', name='Log In').click()
        expect(self.page).to_have_url(re.compile(r'/dashboard/$'))

    def add_application(self, company, include_documents=False, include_more_details=False):
        self.page.goto('/add/')
        expect(self.page.locator('details.more-details')).not_to_have_attribute('open', '')
        self.page.locator('[name="company"]').fill(company)
        self.page.locator('[name="job_title"]').fill('Python Developer')
        self.page.locator('[name="location"]').fill('Vilnius')
        self.page.locator('[name="application_date"]').fill(
            datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
        )
        self.page.locator('[name="status"]').select_option('saved')
        if include_more_details:
            self.page.get_by_text('More details', exact=True).click()
            expect(self.page.locator('details.more-details')).to_have_attribute('open', '')
            self.page.locator('[name="work_mode"]').select_option('remote')
            self.page.locator('[name="source"]').fill('E2E referral')
            self.page.locator('[name="recruiter_email"]').fill('recruiter@example.test')
        if include_documents:
            self.page.locator('[name="cv_file"]').set_input_files({
                'name': 'inline-cv.pdf',
                'mimeType': 'application/pdf',
                'buffer': b'%PDF-1.4\nE2E CV\n%%EOF',
            })
            self.page.locator('[name="cover_letter_file"]').set_input_files({
                'name': 'inline-cover-letter.pdf',
                'mimeType': 'application/pdf',
                'buffer': b'%PDF-1.4\nE2E cover letter\n%%EOF',
            })
        self.page.get_by_role('button', name='Save Application').click()
        expect(self.page).to_have_url(re.compile(r'/applications/$'))
        card = self.page.locator('.job-card').filter(has_text=company)
        expect(card).to_be_visible()
        card.get_by_role('link', name=f'View {company} application for Python Developer').click()
        expect(self.page.get_by_role('heading', name=company)).to_be_visible()
        return urlparse(self.page.url).path

    def test_public_pages_and_mobile_layout(self):
        self.page.goto('/')
        self.page.keyboard.press('Tab')
        expect(self.page.locator('.skip-link')).to_be_focused()
        self.page.keyboard.press('Enter')
        expect(self.page.locator('#main-content')).to_be_focused()

        for path, title in (('/', 'Job Application Tracker'), ('/about/', 'About'), ('/privacy/', 'Privacy')):
            self.page.goto(path)
            expect(self.page.get_by_role('heading', name=title, exact=True)).to_be_visible()
            self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth > innerWidth'))
            self.assertEqual(self.page.locator('link[rel="canonical"]').count(), 1)

        self.page.goto('/sitemap.xml')
        self.assertIn('/about/', self.page.locator('body').inner_text())
        self.page.goto('/robots.txt')
        self.assertIn('Disallow: /applications/', self.page.locator('body').inner_text())

        mobile = self.browser.new_context(
            base_url=self.base_url,
            viewport={'width': 390, 'height': 844},
            device_scale_factor=1,
            is_mobile=True,
            has_touch=True,
        )
        try:
            mobile_page = mobile.new_page()
            for path in ('/', '/accounts/login/', '/accounts/register/', '/about/', '/privacy/'):
                mobile_page.goto(path)
                self.assertFalse(
                    mobile_page.evaluate('document.documentElement.scrollWidth > innerWidth'),
                    f'Horizontal overflow on {path}',
                )
        finally:
            mobile.close()

    def test_authentication_account_and_password_recovery(self):
        username = self.register()
        self.page.goto('/accounts/profile/')
        updated_name = f'{username}_new'
        self.page.locator('[name="username"]').fill(updated_name)
        self.page.get_by_role('button', name='Save Changes').click()
        expect(self.page.locator('[name="username"]')).to_have_value(updated_name)

        self.page.get_by_role('link', name='Change Password').click()
        self.page.locator('[name="old_password"]').fill(PASSWORD)
        self.page.locator('[name="new_password1"]').fill(CHANGED_PASSWORD)
        self.page.locator('[name="new_password2"]').fill(CHANGED_PASSWORD)
        self.page.get_by_role('button', name='Change Password').click()
        expect(self.page.get_by_role('heading', name='Password changed')).to_be_visible()

        self.logout()
        expect(self.page).to_have_url(re.compile(r'/accounts/login/$'))
        self.page.locator('[name="username"]').fill(updated_name)
        self.page.locator('[name="password"]').fill('WrongPass123!')
        self.page.get_by_role('button', name='Log In').click()
        expect(self.page.locator('.errorlist')).to_be_visible()
        self.page.locator('[name="password"]').fill(CHANGED_PASSWORD)
        self.page.get_by_role('button', name='Log In').click()
        expect(self.page).to_have_url(re.compile(r'/dashboard/$'))

        self.logout()
        self.page.get_by_role('link', name='Forgot password?').click()
        self.page.locator('[name="email"]').fill(f'{username}@example.test')
        self.page.get_by_role('button', name='Send Reset Link').click()
        expect(self.page.get_by_role('heading', name='Check your email')).to_be_visible()

        if self.server_log is None:
            self.skipTest('External environments do not expose the password-reset test email.')

        reset_path = None
        for _ in range(40):
            self.server_log.flush()
            log = Path(self.server_log.name).read_text(encoding='utf-8')
            log = re.sub(r'=\r?\n', '', log)
            match = re.search(r'/accounts/reset/[\w-]+/[\w-]+/', log)
            if match:
                reset_path = match.group(0)
                break
            time.sleep(0.25)
        self.assertIsNotNone(reset_path, 'Password-reset email was not written to the local console backend.')
        self.page.goto(reset_path)
        expect(self.page.get_by_role('heading', name='Choose a new password')).to_be_visible()
        self.page.locator('[name="new_password1"]').fill(RESET_PASSWORD)
        self.page.locator('[name="new_password2"]').fill(RESET_PASSWORD)
        self.page.get_by_role('button', name='Set New Password').click()
        expect(self.page.get_by_role('heading', name='Password reset complete')).to_be_visible()
        self.page.goto('/accounts/login/')
        self.page.locator('[name="username"]').fill(updated_name)
        self.page.locator('[name="password"]').fill(RESET_PASSWORD)
        self.page.get_by_role('button', name='Log In').click()
        expect(self.page).to_have_url(re.compile(r'/dashboard/$'))

    def test_application_workflow(self):
        self.register()
        expect(self.page.locator('#app-sidebar')).to_be_visible()
        expect(self.page.locator('[data-nav-toggle]')).to_be_hidden()
        expect(self.page.locator('summary[aria-label="Open account menu"]')).to_be_visible()
        self.page.goto('/add/')
        self.page.locator('[name="company"]').fill('Validation preview')
        self.page.locator('[name="job_title"]').fill('Python Developer')
        self.page.locator('[name="location"]').fill('Vilnius')
        self.page.locator('[name="application_date"]').fill(
            datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
        )
        self.page.locator('[name="job_url"]').fill('not a url')
        self.page.get_by_role('button', name='Save Application').click()
        invalid_url = self.page.locator('[name="job_url"]')
        expect(invalid_url).to_have_attribute('aria-invalid', 'true')
        error_id = invalid_url.get_attribute('aria-describedby')
        self.assertIsNotNone(error_id)
        expect(self.page.locator(f'#{error_id}')).to_contain_text('Enter a valid job URL')
        invalid_url.fill('https://example.com/jobs/1')
        expect(invalid_url).not_to_have_attribute('aria-invalid', 'true')
        self.assertNotIn(error_id, invalid_url.get_attribute('aria-describedby') or '')
        expect(self.page.locator(f'#{error_id}')).to_have_count(0)

        company = f'E2E Company {uuid4().hex[:6]}'
        detail_path = self.add_application(
            company,
            include_documents=True,
            include_more_details=True,
        )

        self.page.locator('a.back-link').click()
        expect(self.page).to_have_url(re.compile(r'/applications/$'))
        self.page.locator('[name="search"]').fill(company)
        self.page.get_by_role('button', name='Search').click()
        expect(self.page.locator('.job-card')).to_have_count(1)
        filtered_list_url = self.page.url
        self.page.locator('.job-card').filter(has_text=company).get_by_role(
            'link', name=f'View {company} application for Python Developer'
        ).click()
        self.page.locator('a.back-link').click()
        expect(self.page).to_have_url(filtered_list_url)
        self.page.locator('.job-card').filter(has_text=company).get_by_role(
            'link', name=f'View {company} application for Python Developer'
        ).click()
        filtered_return_path = self.page.locator('a.back-link').get_attribute('href')

        self.page.get_by_role('link', name='Edit', exact=True).first.click()
        expect(self.page.locator('details.more-details')).to_have_attribute('open', '')
        expect(self.page.locator('[name="source"]')).to_have_value('E2E referral')
        expect(self.page.get_by_text('CV - inline-cv', exact=True)).to_be_visible()
        expect(self.page.get_by_text('Cover Letter - inline-cover-letter', exact=True)).to_be_visible()
        ARTIFACTS.mkdir(exist_ok=True)
        self.page.screenshot(path=str(ARTIFACTS / 'application-form-desktop.png'), full_page=True)
        self.page.get_by_role('link', name='Cancel').click()
        expect(self.page).to_have_url(
            re.compile(rf'{re.escape(detail_path)}\?return_to=')
        )
        expect(self.page.locator('a.back-link')).to_have_attribute('href', filtered_return_path)
        self.page.get_by_role('link', name='Edit', exact=True).first.click()
        self.page.locator('[name="job_title"]').fill('Senior Python Developer')
        self.page.get_by_role('button', name='Save Changes').click()
        expect(self.page).to_have_url(
            re.compile(rf'{re.escape(detail_path)}\?return_to=')
        )
        expect(self.page.locator('a.back-link')).to_have_attribute('href', filtered_return_path)
        expect(self.page.locator('.job-card').filter(has_text=company)).to_contain_text('Senior Python Developer')
        self.page.locator('a.back-link').click()
        expect(self.page).to_have_url(filtered_list_url)
        self.page.locator('[name="status"]').select_option('saved')
        expect(self.page.locator('[name="search"]')).to_have_value(company)
        self.page.locator('[name="sort"]').select_option('company_az')
        expect(self.page.locator('[name="status"]')).to_have_value('saved')
        self.page.get_by_role('link', name='Clear').click()
        expect(self.page.locator('[name="search"]')).to_have_value('')

        with self.page.expect_download() as csv_download:
            self.page.get_by_role('link', name='Export CSV').click()
        self.assertTrue(csv_download.value.suggested_filename.endswith('.csv'))
        self.page.goto('/dashboard/')
        expect(self.page.get_by_role('heading', name='Dashboard')).to_be_visible()
        expect(self.page.locator('.dashboard-primary-metrics .metric-card')).to_have_count(4)
        expect(self.page.locator('.dashboard-secondary-analytics')).to_contain_text('Response rate')
        self.page.locator('.recent-list a').filter(has_text=company).click()
        expect(self.page.get_by_role('heading', name=company)).to_be_visible()
        expect(self.page.locator('a.back-link')).to_have_attribute('href', '/dashboard/')
        self.page.locator('a.back-link').click()
        expect(self.page).to_have_url(re.compile(r'/dashboard/$'))
        self.page.screenshot(path=str(ARTIFACTS / 'dashboard-desktop.png'), full_page=True)
        self.page.goto('/applications/kanban/')
        card = self.page.locator('.kanban-card').filter(has_text=company)
        card.locator('select[name="status"]').select_option('interview')
        expect(card.locator('.status-badge')).to_have_text('Interview')
        card.get_by_role(
            'link', name=f'View {company} application for Senior Python Developer'
        ).click()
        expect(self.page.locator('a.back-link')).to_have_attribute('href', '/applications/kanban/')
        self.page.locator('a.back-link').click()
        expect(self.page).to_have_url(re.compile(r'/applications/kanban/$'))

        self.page.goto(f'{detail_path}?return_to=https://evil.example/phish')
        expect(self.page.locator('a.back-link')).to_have_attribute('href', '/applications/')
        self.page.goto(detail_path)
        self.page.get_by_role('link', name='Add Interview').click()
        self.page.locator('a.back-link').click()
        expect(self.page).to_have_url(
            re.compile(rf'{re.escape(detail_path)}(?:\?.*)?$')
        )
        self.page.get_by_role('link', name='Add Interview').click()
        self.page.locator('[name="scheduled_at"]').fill(
            (datetime.now(ZoneInfo('Europe/Vilnius')) + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')
        )
        self.page.get_by_role('button', name='Save Interview').click()
        interviews = self.page.locator('.activity-card').filter(has=self.page.get_by_role('heading', name='Interviews'))
        expect(interviews).not_to_contain_text('No interviews recorded yet.')
        interviews.locator('a.edit-link').click()
        self.page.locator('[name="interviewer"]').fill('E2E Interviewer')
        self.page.get_by_role('button', name='Save Interview').click()
        expect(interviews).to_contain_text('E2E Interviewer')
        interviews.locator('a.delete-link').click()
        self.page.get_by_role('button', name='Yes, delete it').click()
        expect(interviews).to_contain_text('No interviews recorded yet.')

        self.page.get_by_role('link', name='Add Reminder').click()
        self.page.locator('a.back-link').click()
        expect(self.page).to_have_url(
            re.compile(rf'{re.escape(detail_path)}(?:\?.*)?$')
        )
        self.page.get_by_role('link', name='Add Reminder').click()
        self.page.locator('[name="title"]').fill('E2E follow-up')
        self.page.locator('[name="due_at"]').fill(
            (datetime.now(ZoneInfo('Europe/Vilnius')) + timedelta(days=3)).strftime('%Y-%m-%dT%H:%M')
        )
        self.page.get_by_role('button', name='Save Reminder').click()
        reminders = self.page.locator('.activity-card').filter(has=self.page.get_by_role('heading', name='Reminders'))
        expect(reminders).to_contain_text('E2E follow-up')
        reminders.locator('a.edit-link').click()
        self.page.locator('[name="title"]').fill('E2E updated follow-up')
        self.page.get_by_role('button', name='Save Reminder').click()
        expect(reminders).to_contain_text('E2E updated follow-up')
        reminders.locator('a.delete-link').click()
        self.page.get_by_role('button', name='Yes, delete it').click()
        expect(reminders).to_contain_text('No reminders recorded yet.')

        self.page.get_by_role('link', name='Add Document').click()
        self.page.locator('a.back-link').click()
        expect(self.page).to_have_url(
            re.compile(rf'{re.escape(detail_path)}(?:\?.*)?$')
        )
        self.page.get_by_role('link', name='Add Document').click()
        self.page.locator('[name="title"]').fill('E2E CV')
        self.page.locator('[name="file"]').set_input_files({
            'name': 'e2e-cv.txt', 'mimeType': 'text/plain', 'buffer': b'E2E demo CV only',
        })
        self.page.get_by_role('button', name='Save Document').click()
        documents = self.page.locator('.activity-card').filter(has=self.page.get_by_role('heading', name='Documents'))
        expect(documents).to_contain_text('E2E CV')
        with self.page.expect_download() as document_download:
            documents.get_by_role('link', name='Download E2E CV').click()
        self.assertEqual(document_download.value.suggested_filename, 'e2e-cv.txt')
        documents.get_by_role('link', name='Edit E2E CV document').click()
        self.page.locator('[name="notes"]').fill('Updated E2E document')
        self.page.get_by_role('button', name='Save Document').click()
        expect(documents).to_contain_text('Updated E2E document')
        documents.get_by_role('link', name='Delete E2E CV document').click()
        self.page.get_by_role('button', name='Yes, delete it').click()
        expect(documents).not_to_contain_text('E2E CV')
        expect(documents).to_contain_text('CV - inline-cv')
        expect(documents).to_contain_text('Cover Letter - inline-cover-letter')

        self.page.goto('/applications/')
        self.page.screenshot(path=str(ARTIFACTS / 'applications-desktop.png'), full_page=True)
        mobile = self.browser.new_context(
            base_url=self.base_url,
            storage_state=self.context.storage_state(),
            viewport={'width': 390, 'height': 844},
            device_scale_factor=1,
            is_mobile=True,
            has_touch=True,
        )
        try:
            mobile_page = mobile.new_page()
            for path in ('/dashboard/', '/applications/', detail_path, '/add/', '/accounts/profile/'):
                mobile_page.goto(path)
                self.assertFalse(
                    mobile_page.evaluate('document.documentElement.scrollWidth > innerWidth'),
                    f'Horizontal overflow on {path}',
                )
                if path == '/applications/':
                    mobile_page.screenshot(path=str(ARTIFACTS / 'applications-mobile.png'), full_page=True)
                if path == '/add/':
                    mobile_page.screenshot(path=str(ARTIFACTS / 'application-form-mobile.png'), full_page=True)
                if path == '/dashboard/':
                    mobile_page.screenshot(path=str(ARTIFACTS / 'dashboard-mobile.png'), full_page=True)
                    nav_toggle = mobile_page.locator('[data-nav-toggle]')
                    sidebar = mobile_page.locator('#app-sidebar')
                    expect(nav_toggle).to_have_attribute('aria-expanded', 'false')
                    expect(nav_toggle).to_have_attribute('aria-label', 'Open navigation')
                    expect(sidebar).to_have_attribute('inert', '')
                    nav_toggle.click()
                    expect(nav_toggle).to_have_attribute('aria-expanded', 'true')
                    expect(nav_toggle).to_have_attribute('aria-label', 'Close navigation')
                    expect(sidebar).not_to_have_attribute('inert', '')
                    expect(sidebar).to_have_css('transform', 'matrix(1, 0, 0, 1, 0, 0)')
                    add_application_link = sidebar.get_by_role('link', name='Add Application')
                    expect(add_application_link).to_be_focused()
                    expect(add_application_link).to_be_visible()
                    mobile_page.screenshot(path=str(ARTIFACTS / 'dashboard-mobile-menu.png'), full_page=True)
                    mobile_page.keyboard.press('Escape')
                    expect(nav_toggle).to_have_attribute('aria-expanded', 'false')
                    expect(sidebar).to_have_attribute('inert', '')
                    expect(nav_toggle).to_be_focused()
        finally:
            mobile.close()

        self.page.goto(detail_path)
        self.page.get_by_role('link', name='Delete', exact=True).first.click()
        self.page.get_by_role('button', name='Yes, delete it').click()
        expect(self.page.locator('.job-card').filter(has_text=company)).to_have_count(0)

    def test_job_import_review_and_save(self):
        self.login_import_user()
        self.page.goto('/add/')
        company = f'Reviewed Company {uuid4().hex[:6]}'
        job_url = 'https://careers.example.com/jobs/python?ref=review'
        today = datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
        self.page.locator('[name="company"]').fill(company)
        self.page.locator('[name="notes"]').fill('Keep my personal notes')
        self.page.locator('[name="status"]').select_option('applied')
        self.page.locator('[name="application_date"]').fill(today)
        self.page.locator('[name="job_url"]').fill(job_url)
        self.page.locator('[name="cv_file"]').set_input_files({
            'name': 'reviewed-cv.pdf', 'mimeType': 'application/pdf',
            'buffer': b'%PDF-1.4\nReviewed CV\n%%EOF',
        })
        pending = []
        self.page.route('**/applications/import/', lambda route: pending.append(route))
        self.page.get_by_role('button', name='Import details', exact=True).click()
        button = self.page.get_by_role('button', name='Importing...', exact=True)
        expect(button).to_be_disabled()
        expect(self.page.locator('[data-import-message]')).to_have_text('Importing job details...')
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0].request.method, 'POST')
        self.assertIn('x-csrftoken', pending[0].request.headers)
        self.assertIn('url=', pending[0].request.post_data)
        self.page.locator('[name="job_title"]').fill('Entered during import')
        data = {
            'company': 'Imported employer', 'job_title': 'Imported title',
            'location': 'Vilnius, Lithuania / Remote', 'employment_type': 'full_time',
            'work_mode': 'remote', 'salary_min': '2500.00', 'salary_max': '3500.00',
            'currency': 'USD', 'source': 'Greenhouse',
            'job_url': 'https://example.com/canonical',
            'notes': 'Must not be imported', 'status': 'rejected',
            'application_date': '2099-01-01', 'recruiter_email': 'unexpected@example.com',
        }
        pending[0].fulfill(status=200, content_type='application/json', body=json.dumps({
            'ok': True, 'data': data, 'imported_fields': list(data), 'warnings': [],
        }))
        expect(self.page.get_by_role('button', name='Imported', exact=True)).to_be_enabled()
        expect(self.page.locator('[data-import-message]')).to_contain_text('Review them before saving.')
        expect(self.page.locator('[name="company"]')).to_have_value(company)
        expect(self.page.locator('[name="job_title"]')).to_have_value('Entered during import')
        expect(self.page.locator('[name="job_url"]')).to_have_value(job_url)
        expect(self.page.locator('[name="notes"]')).to_have_value('Keep my personal notes')
        expect(self.page.locator('[name="status"]')).to_have_value('applied')
        expect(self.page.locator('[name="application_date"]')).to_have_value(today)
        expect(self.page.locator('[name="recruiter_email"]')).to_have_value('')
        expect(self.page.locator('details.more-details')).not_to_have_attribute('open', '')
        self.page.get_by_text('More details', exact=True).click()
        expect(self.page.locator('[name="currency"]')).to_have_value('USD')
        expect(self.page.locator('[name="salary_min"]')).to_have_value('2500.00')
        expect(self.page.locator('[name="work_mode"]')).to_have_value('remote')
        self.assertEqual(self.page.locator('[name="cv_file"]').evaluate('(input) => input.files[0].name'), 'reviewed-cv.pdf')
        expect(self.page).to_have_url(re.compile(r'/add/$'))
        self.page.locator('[name="job_title"]').fill('Reviewed Python Developer')
        ARTIFACTS.mkdir(exist_ok=True)
        self.page.screenshot(path=str(ARTIFACTS / 'job-import-desktop.png'), full_page=True)
        self.page.set_viewport_size({'width': 390, 'height': 844})
        expect(self.page.locator('#app-sidebar')).to_have_css('visibility', 'hidden')
        self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth > innerWidth'))
        expect(self.page.get_by_role('button', name='Imported', exact=True)).to_be_visible()
        self.page.screenshot(path=str(ARTIFACTS / 'job-import-mobile.png'), full_page=True)
        self.page.set_viewport_size({'width': 1440, 'height': 900})
        self.page.get_by_role('button', name='Save Application').click()
        expect(self.page).to_have_url(re.compile(r'/applications/$'))
        self.page.locator('.job-card').filter(has_text=company).get_by_role(
            'link', name=f'View {company} application for Reviewed Python Developer', exact=True
        ).click()
        expect(self.page.get_by_role('heading', name=company, exact=True)).to_be_visible()
        application_card = self.page.locator('.job-card').filter(has_text=company)
        expect(application_card).to_contain_text('Reviewed Python Developer')
        expect(application_card).to_contain_text('2500.00')
        expect(application_card).to_contain_text('USD')
        expect(application_card).to_contain_text('Keep my personal notes')
        expect(self.page.locator('.activity-card').filter(has=self.page.get_by_role('heading', name='Documents'))).to_contain_text('reviewed-cv')

    def test_job_import_greenhouse_review_and_save(self):
        self.login_import_user()
        self.page.goto('/add/')
        expect(self.page.locator('[name="currency"]')).to_have_value('')
        job_url = 'https://job-boards.greenhouse.io/drivewealth/jobs/5869146003?gh_jid=5869146003'
        self.page.locator('[name="job_url"]').fill(job_url)
        data = {
            'company': 'DriveWealth', 'job_title': 'Senior Accountant, Broker-Dealer Accounting',
            'location': 'New York, NY', 'job_url': job_url, 'source': 'Greenhouse',
            'salary_min': '140000.00', 'salary_max': '150000.00', 'currency': 'USD', 'work_mode': 'hybrid',
        }
        self.page.route('**/applications/import/', lambda route: route.fulfill(
            status=200, content_type='application/json', body=json.dumps({
                'ok': True, 'data': data, 'imported_fields': list(data), 'warnings': [],
            }),
        ))
        self.page.get_by_role('button', name='Import details', exact=True).click()
        expect(self.page.get_by_role('button', name='Imported', exact=True)).to_be_enabled()
        for field, value in data.items():
            expect(self.page.locator(f'[name="{field}"]')).to_have_value(value)
        expect(self.page.locator('details.more-details')).not_to_have_attribute('open', '')
        self.page.get_by_text('More details', exact=True).click()
        expect(self.page.locator('details.more-details')).to_have_attribute('open', '')
        for field in ('salary_min', 'salary_max', 'currency', 'work_mode', 'source'):
            expect(self.page.locator(f'[name="{field}"]')).to_have_value(data[field])
        self.page.locator('[name="salary_min"]').fill('142000')
        expect(self.page).to_have_url(re.compile(r'/add/$'))
        reviewed_title = 'Senior Accountant - reviewed'
        self.page.locator('[name="job_title"]').fill(reviewed_title)
        self.page.locator('[name="application_date"]').fill(
            datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
        )
        self.page.get_by_role('button', name='Save Application').click()
        expect(self.page).to_have_url(re.compile(r'/applications/$'))
        self.page.locator('.job-card').filter(has_text='DriveWealth').get_by_role(
            'link', name=f'View DriveWealth application for {reviewed_title}', exact=True,
        ).click()
        expect(self.page.get_by_role('heading', name='DriveWealth', exact=True)).to_be_visible()
        application_card = self.page.locator('.job-card').filter(has_text='DriveWealth')
        expect(application_card).to_contain_text(reviewed_title)
        expect(application_card).to_contain_text('New York, NY')
        expect(application_card).to_contain_text('Hybrid')
        expect(application_card).to_contain_text('142000.00')
        expect(application_card).to_contain_text('150000.00')
        expect(application_card).to_contain_text('USD')
        expect(application_card.get_by_role('link', name=job_url, exact=True)).to_have_attribute('href', job_url)

    def test_job_import_greenhouse_eu_review_and_save(self):
        self.login_import_user()
        self.page.goto('/add/')
        job_url = 'https://job-boards.eu.greenhouse.io/pinecagroup/jobs/4988463101?gh_jid=4988463101'
        self.page.locator('[name="job_url"]').fill(job_url)
        expect(self.page.locator('[name="currency"]')).to_have_value('')
        data = {
            'company': 'Pineca Group', 'job_title': 'Senior Marketing Project Manager',
            'location': 'Vilnius, Lithuania', 'job_url': job_url, 'source': 'Greenhouse',
            'salary_min': '3500.00', 'salary_max': '5000.00', 'currency': 'EUR', 'work_mode': 'hybrid',
        }
        self.page.route('**/applications/import/', lambda route: route.fulfill(
            status=200, content_type='application/json', body=json.dumps({
                'ok': True, 'data': data, 'imported_fields': list(data), 'warnings': [],
            }),
        ))
        self.page.get_by_role('button', name='Import details', exact=True).click()
        expect(self.page.get_by_role('button', name='Imported', exact=True)).to_be_enabled()
        for field, value in data.items():
            expect(self.page.locator(f'[name="{field}"]')).to_have_value(value)
        expect(self.page.locator('details.more-details')).not_to_have_attribute('open', '')
        self.page.get_by_text('More details', exact=True).click()
        for field in ('salary_min', 'salary_max', 'currency', 'work_mode', 'source'):
            expect(self.page.locator(f'[name="{field}"]')).to_have_value(data[field])
        self.page.locator('[name="salary_min"]').fill('3600')
        self.page.locator('[name="application_date"]').fill(
            datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
        )
        self.page.get_by_role('button', name='Save Application').click()
        expect(self.page).to_have_url(re.compile(r'/applications/$'))
        self.page.locator('.job-card').filter(has_text='Pineca Group').get_by_role(
            'link', name='View Pineca Group application for Senior Marketing Project Manager', exact=True,
        ).click()
        application_card = self.page.locator('.job-card').filter(has_text='Pineca Group')
        for value in ('Vilnius, Lithuania', 'Hybrid', '3600.00', '5000.00', 'EUR', 'Greenhouse'):
            expect(application_card).to_contain_text(value)
        expect(application_card.get_by_role('link', name=job_url, exact=True)).to_have_attribute('href', job_url)
        application_card.get_by_role('link', name='Edit', exact=True).click()
        expect(self.page.locator('details.more-details')).to_have_attribute('open', '')
        expect(self.page.locator('[name="salary_min"]')).to_have_value('3600.00')
        expect(self.page.locator('[name="currency"]')).to_have_value('EUR')

    def test_job_import_lever_review_and_save(self):
        self.login_import_user()
        for host, company, mode in (
            ('jobs.lever.co', 'Lever Global Example', 'remote'),
            ('jobs.eu.lever.co', 'Lever EU Example', 'hybrid'),
        ):
            with self.subTest(host=host):
                self.page.goto('/add/')
                job_url = f'https://{host}/example-site/5ac21346-8e0c-4494-8e7a-3eb92ff77902?lever-source=tracker'
                self.page.locator('[name="job_url"]').fill(job_url)
                self.page.locator('[name="notes"]').fill('Keep my Lever application notes')
                self.page.locator('[name="status"]').select_option('saved')
                data = {
                    'company': company, 'job_title': 'Backend Engineer', 'location': 'Europe',
                    'job_url': job_url, 'source': 'Lever', 'employment_type': 'full_time',
                    'salary_min': '50000.00', 'salary_max': '60000.00', 'currency': 'EUR', 'work_mode': mode,
                }
                pending = []
                self.page.route('**/applications/import/', lambda route: pending.append(route))
                self.page.get_by_role('button', name='Import details', exact=True).click()
                expect(self.page.get_by_role('button', name='Importing...', exact=True)).to_be_disabled()
                pending[0].fulfill(status=200, content_type='application/json', body=json.dumps({
                    'ok': True, 'data': data, 'imported_fields': list(data), 'warnings': [],
                }))
                expect(self.page.get_by_role('button', name='Imported', exact=True)).to_be_enabled()
                for field, value in data.items():
                    expect(self.page.locator(f'[name="{field}"]')).to_have_value(value)
                expect(self.page.locator('details.more-details')).not_to_have_attribute('open', '')
                expect(self.page.locator('[name="notes"]')).to_have_value('Keep my Lever application notes')
                expect(self.page.locator('[name="status"]')).to_have_value('saved')
                expect(self.page).to_have_url(re.compile(r'/add/$'))
                self.page.get_by_text('More details', exact=True).click()
                for field in ('employment_type', 'salary_min', 'salary_max', 'currency', 'work_mode', 'source'):
                    expect(self.page.locator(f'[name="{field}"]')).to_have_value(data[field])
                self.page.locator('[name="job_title"]').fill('Reviewed Lever Engineer')
                self.page.locator('[name="salary_min"]').fill('51000')
                self.page.locator('[name="application_date"]').fill(
                    datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
                )
                self.page.get_by_role('button', name='Save Application').click()
                expect(self.page).to_have_url(re.compile(r'/applications/$'))
                self.page.locator('.job-card').filter(has_text=company).get_by_role(
                    'link', name=f'View {company} application for Reviewed Lever Engineer', exact=True,
                ).click()
                application_card = self.page.locator('.job-card').filter(has_text=company)
                for value in ('Reviewed Lever Engineer', '51000.00', '60000.00', 'EUR', 'Lever', 'Keep my Lever application notes'):
                    expect(application_card).to_contain_text(value)
                expect(application_card.get_by_role('link', name=job_url, exact=True)).to_have_attribute('href', job_url)
                self.page.unroute('**/applications/import/')

    def test_job_import_lever_burga_values_stay_collapsed(self):
        self.login_import_user()
        for posting_id, title, location, mode, minimum, maximum in (
            ('b90b7d2f-2514-4b3c-95c2-a40522adfc49', 'Maintenance Engineer', 'Kaunas', 'onsite', '2800.00', '3300.00'),
            ('15cb03a7-b462-4cfa-9690-3de60a0a7c4a', 'Creative Strategist', 'Vilnius', 'hybrid', '3000.00', '4000.00'),
        ):
            with self.subTest(title=title):
                self.page.goto('/add/')
                job_url = f'https://jobs.lever.co/burga/{posting_id}'
                self.page.locator('[name="job_url"]').fill(job_url)
                data = {
                    'company': 'BURGA', 'job_title': title, 'location': location, 'job_url': job_url,
                    'work_mode': mode, 'salary_min': minimum, 'salary_max': maximum,
                    'currency': 'EUR', 'source': 'Lever',
                }
                self.page.route('**/applications/import/', lambda route: route.fulfill(
                    status=200, content_type='application/json', body=json.dumps({
                        'ok': True, 'data': data, 'imported_fields': list(data), 'warnings': [],
                    }),
                ))
                self.page.get_by_role('button', name='Import details', exact=True).click()
                expect(self.page.get_by_role('button', name='Imported', exact=True)).to_be_enabled()
                for field in ('company', 'job_title', 'location', 'job_url'):
                    expect(self.page.locator(f'[name="{field}"]')).to_have_value(data[field])
                expect(self.page.locator('details.more-details')).not_to_have_attribute('open', '')
                self.page.get_by_text('More details', exact=True).click()
                for field in ('work_mode', 'salary_min', 'salary_max', 'currency', 'source'):
                    expect(self.page.locator(f'[name="{field}"]')).to_have_value(data[field])
                expect(self.page).to_have_url(re.compile(r'/add/$'))
                self.page.unroute('**/applications/import/')

    def test_job_import_lever_failure_then_manual_save(self):
        self.login_import_user()
        self.page.goto('/add/')
        job_url = 'https://jobs.lever.co/example-site/5ac21346-8e0c-4494-8e7a-3eb92ff77902'
        company = f'Lever Manual {uuid4().hex[:6]}'
        self.page.locator('[name="company"]').fill(company)
        self.page.locator('[name="job_url"]').fill(job_url)
        self.page.route('**/applications/import/', lambda route: route.fulfill(
            status=400, content_type='application/json', body=json.dumps({
                'ok': False, 'message': "We couldn't import details from this page automatically. You can still enter the details manually.",
            }),
        ))
        self.page.get_by_role('button', name='Import details', exact=True).click()
        expect(self.page.locator('[data-import-message]')).to_contain_text('enter the details manually')
        expect(self.page.locator('[name="company"]')).to_have_value(company)
        expect(self.page.locator('[name="job_url"]')).to_have_value(job_url)
        expect(self.page.locator('details.more-details')).not_to_have_attribute('open', '')
        self.page.locator('[name="job_title"]').fill('Manual Lever Engineer')
        self.page.locator('[name="location"]').fill('Vilnius')
        self.page.locator('[name="application_date"]').fill(
            datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
        )
        self.page.get_by_role('button', name='Save Application').click()
        expect(self.page.locator('.job-card').filter(has_text=company)).to_contain_text('Manual Lever Engineer')

    def test_job_import_failure_then_manual_save(self):
        self.login_import_user()
        self.page.goto('/add/')
        company = f'Manual Import {uuid4().hex[:6]}'
        job_url = 'https://careers.example.com/jobs/blocked'
        self.page.locator('[name="company"]').fill(company)
        self.page.locator('[name="job_url"]').fill(job_url)
        self.page.route('**/applications/import/', lambda route: route.fulfill(
            status=400, content_type='application/json', body=json.dumps({
                'ok': False, 'message': "We couldn't import details from this page automatically. You can still enter the details manually.",
            }),
        ))
        self.page.get_by_role('button', name='Import details', exact=True).click()
        expect(self.page.locator('[data-import-message]')).to_contain_text('enter the details manually')
        expect(self.page.get_by_role('button', name='Import details', exact=True)).to_be_enabled()
        expect(self.page.locator('[name="currency"]')).to_have_value('')
        expect(self.page.locator('[name="company"]')).to_have_value(company)
        expect(self.page.locator('[name="job_url"]')).to_have_value(job_url)
        expect(self.page.locator('details.more-details')).not_to_have_attribute('open', '')
        self.page.locator('[name="job_title"]').fill('Manual Developer')
        self.page.locator('[name="location"]').fill('Vilnius')
        self.page.locator('[name="application_date"]').fill(
            datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat()
        )
        self.page.get_by_role('button', name='Save Application').click()
        expect(self.page.locator('.job-card').filter(has_text=company)).to_contain_text('Manual Developer')

    def test_job_import_keeps_changed_url_and_entered_currency(self):
        self.login_import_user()
        self.page.goto('/add/')
        self.page.get_by_role('button', name='Import details', exact=True).click()
        expect(self.page.locator('[data-import-message]')).to_contain_text('Paste the URL')
        self.page.get_by_text('More details', exact=True).click()
        self.page.locator('[name="currency"]').fill('GBP')
        self.page.locator('[name="job_url"]').fill('https://example.com/jobs/first')
        pending = []
        self.page.route('**/applications/import/', lambda route: pending.append(route))
        self.page.get_by_role('button', name='Import details', exact=True).click()
        expect(self.page.get_by_role('button', name='Importing...', exact=True)).to_be_disabled()
        self.page.locator('[name="job_url"]').fill('https://example.com/jobs/second')
        result = {'ok': True, 'data': {'job_title': 'Engineer', 'currency': 'USD'}, 'warnings': []}
        pending[0].fulfill(status=200, content_type='application/json', body=json.dumps(result))
        expect(self.page.locator('[data-import-message]')).to_contain_text('Job URL changed')
        expect(self.page.locator('[name="job_title"]')).to_have_value('')
        expect(self.page.locator('[name="job_url"]')).to_have_value('https://example.com/jobs/second')
        self.page.get_by_role('button', name='Import details', exact=True).click()
        expect(self.page.get_by_role('button', name='Importing...', exact=True)).to_be_disabled()
        pending[1].fulfill(status=200, content_type='application/json', body=json.dumps(result))
        expect(self.page.locator('[name="job_title"]')).to_have_value('Engineer')
        expect(self.page.locator('[name="currency"]')).to_have_value('GBP')

    def test_attachment_budget_blocks_oversize_and_recovers(self):
        self.login_import_user()
        self.page.goto('/add/')
        company = f'Upload Budget {uuid4().hex[:6]}'
        for field, value in {
            'company': company, 'job_title': 'Developer', 'location': 'Vilnius',
            'application_date': datetime.now(ZoneInfo('Europe/Vilnius')).date().isoformat(),
        }.items():
            self.page.locator(f'[name="{field}"]').fill(value)
        form = self.page.locator('form[data-max-upload-bytes]')
        budget = int(form.get_attribute('data-max-upload-bytes'))
        cv = self.page.locator('[name="cv_file"]')
        letter = self.page.locator('[name="cover_letter_file"]')

        def pdf(name, size):
            return {'name': name, 'mimeType': 'application/pdf', 'buffer': b'%PDF-' + b'x' * (size - 5)}

        cv.set_input_files(pdf('cv.pdf', budget // 2))
        letter.set_input_files(pdf('letter.pdf', budget // 2 + 1))
        feedback = self.page.locator('[data-upload-feedback]')
        expect(feedback).to_contain_text('4 MiB or less')
        self.assertFalse(cv.evaluate('(input) => input.validity.valid'))
        save_requests = []
        self.page.on('request', lambda request: save_requests.append(request.url)
                     if request.method == 'POST' and urlparse(request.url).path == '/add/' else None)
        self.page.get_by_role('button', name='Save Application').click()
        expect(self.page).to_have_url(re.compile(r'/add/$'))
        self.assertEqual(save_requests, [])
        expect(self.page.locator('[name="company"]')).to_have_value(company)
        ARTIFACTS.mkdir(exist_ok=True)
        self.page.screenshot(path=str(ARTIFACTS / 'upload-budget-feedback.png'), full_page=True)

        letter.set_input_files(pdf('letter.pdf', budget // 2))
        expect(feedback).to_be_hidden()
        self.assertTrue(cv.evaluate('(input) => input.validity.valid'))
        self.page.get_by_role('button', name='Save Application').click()
        expect(self.page).to_have_url(re.compile(r'/applications/$'))
        self.page.locator('.job-card').filter(has_text=company).get_by_role('link', name=re.compile('^View ')).click()
        documents = self.page.locator('.activity-card').filter(has=self.page.get_by_role('heading', name='Documents'))
        expect(documents).to_contain_text('CV - cv')
        expect(documents).to_contain_text('Cover Letter - letter')

        self.page.get_by_role('link', name='Add Document').click()
        file_input = self.page.locator('[name="file"]')
        file_input.set_input_files(pdf('too-large.pdf', budget + 1))
        expect(self.page.locator('[data-upload-feedback]')).to_be_visible()
        self.assertFalse(file_input.evaluate('(input) => input.validity.valid'))
        file_input.set_input_files(pdf('small.pdf', 100))
        expect(self.page.locator('[data-upload-feedback]')).to_be_hidden()
        self.assertTrue(file_input.evaluate('(input) => input.validity.valid'))

    def test_overdue_reminders_and_invalid_date_filters(self):
        self.login_import_user()
        company = f'Stabilization {uuid4().hex[:6]}'
        detail_path = self.add_application(company)
        now = datetime.now(ZoneInfo('Europe/Vilnius'))
        for title, offset, completed in (
            ('Overdue E2E follow-up', timedelta(hours=-1), False),
            ('Upcoming E2E follow-up', timedelta(days=1), False),
            ('Completed E2E follow-up', timedelta(days=-1), True),
        ):
            self.page.goto(detail_path)
            self.page.get_by_role('link', name='Add Reminder').click()
            self.page.locator('[name="title"]').fill(title)
            self.page.locator('[name="due_at"]').fill((now + offset).strftime('%Y-%m-%dT%H:%M'))
            if completed:
                self.page.locator('[name="completed"]').check()
            self.page.get_by_role('button', name='Save Reminder').click()
        self.page.goto('/dashboard/')
        panel = self.page.locator('.dashboard-upcoming-panel').filter(has=self.page.get_by_role('heading', name='Reminders', exact=True))
        expect(panel.locator('[data-overdue-reminders]')).to_contain_text('Overdue E2E follow-up')
        expect(panel).to_contain_text('Upcoming E2E follow-up')
        expect(panel).not_to_contain_text('Completed E2E follow-up')
        ARTIFACTS.mkdir(exist_ok=True)
        self.page.screenshot(path=str(ARTIFACTS / 'overdue-reminders-desktop.png'), full_page=True)
        self.page.set_viewport_size({'width': 390, 'height': 844})
        expect(panel).to_contain_text('Overdue E2E follow-up')
        self.assertFalse(self.page.evaluate('document.documentElement.scrollWidth > innerWidth'))
        self.page.screenshot(path=str(ARTIFACTS / 'overdue-reminders-mobile.png'), full_page=True)
        self.page.set_viewport_size({'width': 1440, 'height': 900})

        self.page.goto('/applications/?date_from=2026-02-31&search=Stabilization&sort=company_az')
        expect(self.page.locator('.filter-feedback')).to_contain_text('start date is invalid and was ignored')
        expect(self.page.locator('.job-card').filter(has_text=company)).to_have_count(1)
        self.page.locator('[name="date_from"]').fill(now.date().isoformat())
        self.page.locator('[name="date_to"]').fill((now.date() - timedelta(days=1)).isoformat())
        self.page.get_by_role('button', name='Search').click()
        expect(self.page.locator('.filter-feedback')).to_contain_text('No date range was applied')
        expect(self.page.locator('.job-card').filter(has_text=company)).to_have_count(1)
        expect(self.page.locator('[name="sort"]')).to_have_value('company_az')

    def test_second_user_cannot_access_private_records(self):
        self.register()
        company = f'Private E2E {uuid4().hex[:6]}'
        detail_path = self.add_application(company)
        app_id = detail_path.strip('/').split('/')[-1]
        self.page.get_by_role('link', name='Add Reminder').click()
        self.page.locator('[name="title"]').fill('Private reminder')
        self.page.locator('[name="due_at"]').fill(
            (datetime.now(ZoneInfo('Europe/Vilnius')) + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        )
        self.page.get_by_role('button', name='Save Reminder').click()
        reminder_href = self.page.locator('.activity-card').filter(
            has=self.page.get_by_role('heading', name='Reminders')
        ).locator('a.edit-link').get_attribute('href')

        self.page.get_by_role('link', name='Add Interview').click()
        self.page.locator('[name="scheduled_at"]').fill(
            (datetime.now(ZoneInfo('Europe/Vilnius')) + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')
        )
        self.page.get_by_role('button', name='Save Interview').click()
        interview_href = self.page.locator('.activity-card').filter(
            has=self.page.get_by_role('heading', name='Interviews')
        ).locator('a.edit-link').get_attribute('href')

        self.page.get_by_role('link', name='Add Document').click()
        self.page.locator('[name="title"]').fill('Private E2E CV')
        self.page.locator('[name="file"]').set_input_files({
            'name': 'private-e2e.txt', 'mimeType': 'text/plain', 'buffer': b'Private test file',
        })
        self.page.get_by_role('button', name='Save Document').click()
        private_document = self.page.locator('.activity-card').filter(
            has=self.page.get_by_role('heading', name='Documents')
        )
        document_href = private_document.get_by_role('link', name='Download Private E2E CV').get_attribute('href')
        document_edit_href = private_document.locator('a.edit-link').get_attribute('href')
        document_delete_href = private_document.locator('a.delete-link').get_attribute('href')

        self.logout()
        self.page.goto(detail_path)
        expect(self.page).to_have_url(re.compile(r'/accounts/login/'))
        self.register()
        for path in (
            detail_path,
            f'/edit/{app_id}/',
            f'/delete/{app_id}/',
            f'/applications/{app_id}/interviews/add/',
            reminder_href,
            interview_href,
            document_href,
            document_edit_href,
            document_delete_href,
        ):
            response = self.page.goto(path)
            self.assertEqual(response.status, 404, path)

        self.page.goto('/applications/')
        expect(self.page.locator('.job-card').filter(has_text=company)).to_have_count(0)
        self.page.goto('/dashboard/')
        self.assertNotIn(company, self.page.locator('body').inner_text())
        self.page.goto('/applications/kanban/')
        expect(self.page.locator('.kanban-card').filter(has_text=company)).to_have_count(0)
        csrf_token = next(cookie['value'] for cookie in self.context.cookies() if cookie['name'] == 'csrftoken')
        response = self.context.request.post(
            f'{self.base_url}/applications/{app_id}/status/',
            data={'status': 'offer'},
            headers={'X-CSRFToken': csrf_token},
        )
        self.assertEqual(response.status, 404)
        self.page.goto('/applications/')
        with self.page.expect_download() as export_download:
            self.page.get_by_role('link', name='Export CSV').click()
        self.assertNotIn(company, Path(export_download.value.path()).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
