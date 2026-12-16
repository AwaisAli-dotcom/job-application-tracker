"""Operational privacy and failure-recovery regressions (no external services)."""

import io
import logging
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from application.logging_utils import SafeFormatter
from application.signals import delete_stored_file
from application.views import delete_new_document_files
from scripts.browser_safety import validate_browser_target
from scripts.ci_test_runner import SafeTextTestRunner


class OperationalLoggingTests(SimpleTestCase):
    def format_record(self, name, message, **extra):
        record = logging.LogRecord(name, logging.ERROR, __file__, 1, message, (), extra.pop('exc_info', None))
        for key, value in extra.items():
            setattr(record, key, value)
        return SafeFormatter('%(name)s %(message)s').format(record)

    def test_exception_payload_and_full_paths_are_not_logged(self):
        try:
            raise RuntimeError('private-file.pdf smtp-password synthetic@example.test')
        except RuntimeError:
            import sys
            result = self.format_record('application.views', 'Document operation failed.', exc_info=sys.exc_info())
        self.assertIn('RuntimeError', result)
        self.assertIn('test_operations.py:', result)
        self.assertNotIn('private-file', result)
        self.assertNotIn('smtp-password', result)
        self.assertNotIn(str(__file__), result)

    def test_request_logs_use_route_not_private_path_or_query(self):
        request = SimpleNamespace(resolver_match=SimpleNamespace(route='documents/<int:pk>/download/'))
        result = self.format_record('django.request', 'Server Error: /documents/41/?token=private', request=request, status_code=500)
        self.assertIn('status=500', result)
        self.assertIn('<int:pk>', result)
        self.assertNotIn('41', result)
        self.assertNotIn('private', result)

    def test_urls_emails_and_credential_assignments_are_redacted(self):
        result = self.format_record('application.views', 'Failed https://example.test/?token=hidden user@example.test password=hidden')
        self.assertNotIn('hidden', result)
        self.assertNotIn('user@example.test', result)
        self.assertIn('[redacted]', result)

    def test_database_and_account_email_messages_are_safe(self):
        self.assertNotIn('SELECT', self.format_record('django.db.backends', 'SELECT private FROM user'))
        result = self.format_record('django.contrib.auth', 'recipient=user@example.test', exc_info=(RuntimeError, RuntimeError('private'), None))
        self.assertIn('Account email delivery failed.', result)
        self.assertNotIn('user@example.test', result)

    def test_cleanup_error_has_correlatable_reference_without_object_name(self):
        storage = Mock()
        storage.delete.side_effect = OSError('private bucket credential')
        with self.assertLogs('application.signals', level='ERROR') as logs:
            delete_stored_file(storage, 'documents/private-resume.pdf')
        text = '\n'.join(logs.output)
        self.assertIn('file_ref=', text)
        self.assertIn('OSError', text)
        self.assertNotIn('private', text)

    def test_cleanup_continues_after_one_file_fails(self):
        storage = Mock()
        storage.delete.side_effect = [OSError('synthetic failure'), None]
        documents = [SimpleNamespace(file=SimpleNamespace(storage=storage, name=name)) for name in ('one.pdf', 'two.pdf')]
        with self.assertLogs('application.signals', level='ERROR'):
            delete_new_document_files(documents)
        self.assertEqual(storage.delete.call_count, 2)

    def test_failed_cleanup_does_not_hide_original_upload_save_failure(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from application.forms import create_uploaded_application_document
        document = Mock()
        document.save.side_effect = ValueError('Original database save failure')
        document.file.name = 'private-file.pdf'
        document.file._committed = True
        document.file.storage.delete.side_effect = OSError('Cleanup failure')
        with patch('application.forms.ApplicationDocument', return_value=document), \
                self.assertLogs('application.signals', level='ERROR'), \
                self.assertRaisesMessage(ValueError, 'Original database save failure'):
            create_uploaded_application_document(Mock(), Mock(), SimpleUploadedFile('cv.pdf', b'demo'), 'cv', 'CV')

    def test_ci_runner_preserves_failure_without_disclosing_assertion_or_stdout(self):
        class SyntheticFailure(unittest.TestCase):
            def runTest(self):
                print('synthetic-session-token')
                self.fail('synthetic-reset-token')
        output = io.StringIO()
        result = SafeTextTestRunner(stream=output, buffer=True).run(unittest.TestSuite([SyntheticFailure()]))
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(len(result.failures), 1)
        self.assertIn('AssertionError', output.getvalue())
        self.assertNotIn('synthetic-session-token', output.getvalue())
        self.assertNotIn('synthetic-reset-token', output.getvalue())

    def test_ci_subtest_failure_does_not_disclose_parameters(self):
        class SyntheticFailure(unittest.TestCase):
            def runTest(self):
                with self.subTest(token='synthetic-private-token'):
                    print('synthetic-private-stdout')
                    self.fail('synthetic-private-failure')
        output = io.StringIO()
        result = SafeTextTestRunner(stream=output, buffer=True).run(unittest.TestSuite([SyntheticFailure()]))
        self.assertFalse(result.wasSuccessful())
        self.assertNotIn('synthetic-private', output.getvalue())


class BrowserIsolationTests(SimpleTestCase):
    def test_self_managed_server_is_allowed_in_ci(self):
        validate_browser_target('', ci=True)

    def test_ci_rejects_even_external_loopback_server(self):
        with self.assertRaises(RuntimeError):
            validate_browser_target('http://127.0.0.1:8000', ci=True)

    def test_local_developer_can_target_loopback_only(self):
        for url in ('http://127.0.0.1:8000', 'http://localhost:9000', 'http://[::1]:8000'):
            with self.subTest(url=url):
                validate_browser_target(url)

    def test_production_and_credential_urls_are_rejected(self):
        for url in ('https://job-application-tracker-six-ecru.vercel.app', 'https://example.com',
                    'http://user:password@localhost', 'file:///tmp/test', '//localhost'):
            with self.subTest(url=url), self.assertRaises(RuntimeError):
                validate_browser_target(url)


class ConfigurationIsolationTests(SimpleTestCase):
    def test_check_profile_overrides_inherited_service_configuration(self):
        code = """
import django
django.setup()
from django.conf import settings
assert settings.DATABASES['default']['ENGINE'] == 'django.db.backends.sqlite3'
assert settings.DATABASES['default']['TEST']['NAME'] == ':memory:'
assert 'job-tracker-checks-' in str(settings.MEDIA_ROOT)
assert settings.SECRET_KEY != 'synthetic-inherited-secret'
if settings.DEBUG:
    assert settings.STORAGES['default']['BACKEND'].endswith('FileSystemStorage')
    assert settings.MAILERS['default']['BACKEND'].endswith('console.EmailBackend')
else:
    assert settings.STORAGES['default']['OPTIONS']['endpoint_url'] == 'https://storage.example.invalid'
    assert settings.MAILERS['default']['OPTIONS']['host'] == 'smtp.example.invalid'
"""
        for production in ('0', '1'):
            env = os.environ.copy()
            env.update({
                'DJANGO_SETTINGS_MODULE': 'config.ci_settings',
                'CI_DEPLOYMENT_CHECK': production,
                'DATABASE_URL': 'postgresql://synthetic.invalid/unused',
                'SECRET_KEY': 'synthetic-inherited-secret',
                'R2_ENDPOINT_URL': 'https://inherited.example.invalid',
                'EMAIL_HOST': 'inherited.example.invalid',
            })
            with self.subTest(production=production):
                result = subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).resolve().parents[1],
                                        env=env, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, 'Isolated check configuration failed.')
