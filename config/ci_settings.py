"""Credential-free verification settings. Never use this profile to serve users."""

import os
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory


_temporary = TemporaryDirectory(prefix='job-tracker-checks-')
_production_check = os.getenv('CI_DEPLOYMENT_CHECK') == '1'
os.environ.update({
    'JOB_TRACKER_ISOLATED_CHECKS': '1',
    'DEBUG': 'False' if _production_check else 'True',
    'SECRET_KEY': secrets.token_urlsafe(64),
    'DATABASE_URL': '',
    'ALLOWED_HOSTS': 'localhost,127.0.0.1,testserver,ci.example.test',
    'CSRF_TRUSTED_ORIGINS': 'https://ci.example.test',
    'SECURE_SSL_REDIRECT': 'True',
    'SECURE_HSTS_SECONDS': '31536000',
    'SECURE_HSTS_INCLUDE_SUBDOMAINS': 'True',
    'SECURE_HSTS_PRELOAD': 'True',
    'R2_ACCESS_KEY_ID': 'synthetic-ci-only',
    'R2_SECRET_ACCESS_KEY': 'synthetic-ci-only',
    'R2_BUCKET_NAME': 'synthetic-ci-only',
    'R2_ENDPOINT_URL': 'https://storage.example.invalid',
    'EMAIL_BACKEND': ('django.core.mail.backends.smtp.EmailBackend' if _production_check
                      else 'django.core.mail.backends.console.EmailBackend'),
    'EMAIL_HOST': 'smtp.example.invalid',
    'EMAIL_PORT': '587',
    'EMAIL_HOST_USER': 'synthetic-ci-only',
    'EMAIL_HOST_PASSWORD': 'synthetic-ci-only',
    'EMAIL_USE_TLS': 'True',
    'DEFAULT_FROM_EMAIL': 'ci@example.test',
    'LOG_LEVEL': 'INFO',
})
if _production_check:
    os.environ['VERCEL'] = '1'
else:
    os.environ.pop('VERCEL', None)

from .settings import *  # noqa: E402,F403

DATABASES = {'default': {
    'ENGINE': 'django.db.backends.sqlite3',
    'NAME': str(Path(_temporary.name) / 'checks.sqlite3'),
    'TEST': {'NAME': ':memory:'},
}}
MEDIA_ROOT = Path(_temporary.name) / 'media'
STATIC_ROOT = Path(_temporary.name) / 'static'
TEST_RUNNER = 'config.ci_runner.SafeDiscoverRunner'
