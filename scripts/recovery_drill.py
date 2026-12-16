"""Exercise a logical backup/restore with synthetic data in two fresh SQLite DBs.

This verifies the application relationships and file metadata, not Neon PITR or
PostgreSQL pg_dump/pg_restore. It never reads the normal .env or local database.
"""

from datetime import timedelta
from copy import deepcopy
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.ci_settings'
os.environ.pop('CI_DEPLOYMENT_CHECK', None)


def main():
    import django
    django.setup()
    from django.conf import settings
    from django.contrib.auth import get_user_model
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.core.management import call_command
    from django.db import connections
    from django.db.migrations.executor import MigrationExecutor
    from django.test import override_settings
    from django.utils import timezone
    from application.forms import create_uploaded_application_document
    from application.models import ApplicationDocument, Interview, JobApplication, Reminder, StatusHistory

    with TemporaryDirectory(prefix='job-tracker-restore-') as directory:
        directory = Path(directory).resolve()
        databases = {}
        for alias in ('default', 'restored'):
            database = deepcopy(connections.settings['default'])
            database['NAME'] = str(directory / f'{alias}.sqlite3')
            databases[alias] = database
        for database in databases.values():
            assert database['ENGINE'] == 'django.db.backends.sqlite3'
            assert Path(database['NAME']).resolve().parent == directory
        # Connections have not been opened yet. Both targets are newly generated.
        settings.DATABASES = databases
        connections.databases.update(databases)
        media = directory / 'source-media'
        try:
            with override_settings(MEDIA_ROOT=media):
                for alias in databases:
                    call_command('migrate', database=alias, interactive=False, verbosity=0)
                user = get_user_model().objects.create_user('restore_demo', 'demo@example.test', 'synthetic-only')
                application = JobApplication.objects.create(
                    user=user, company='Synthetic recovery demo', job_title='Demo role',
                    location='Vilnius', application_date=timezone.localdate(), status='applied',
                )
                StatusHistory.objects.create(user=user, application=application, old_status='saved', new_status='applied')
                Interview.objects.create(user=user, application=application, scheduled_at=timezone.now() + timedelta(days=1))
                Reminder.objects.create(user=user, application=application, title='Synthetic reminder', due_at=timezone.now())
                payload = b'%PDF-1.4\nSynthetic recovery fixture\n%%EOF'
                document = create_uploaded_application_document(
                    application, user, SimpleUploadedFile('demo.pdf', payload), 'cv', 'CV',
                )
                fixture = directory / 'synthetic.json'
                call_command(
                    'dumpdata', 'auth.user', 'application.jobapplication', 'application.statushistory',
                    'application.interview', 'application.reminder', 'application.applicationdocument',
                    output=str(fixture), verbosity=0,
                )
                call_command('loaddata', str(fixture), database='restored', verbosity=0)
                restored_media = directory / 'restored-media'
                shutil.copytree(media, restored_media)
                for model in (get_user_model(), JobApplication, StatusHistory, Interview, Reminder, ApplicationDocument):
                    assert model.objects.using('restored').count() == 1, model.__name__
                restored = ApplicationDocument.objects.using('restored').select_related('application', 'user').get()
                assert restored.user_id == restored.application.user_id == user.pk
                assert restored.application.company == application.company
                for model in (StatusHistory, Interview, Reminder):
                    child = model.objects.using('restored').get()
                    assert child.user_id == user.pk and child.application_id == application.pk
                assert get_user_model().objects.using('restored').get().check_password('synthetic-only')
                assert (restored_media / restored.file.name).read_bytes() == payload
                executor = MigrationExecutor(connections['restored'])
                assert executor.migration_plan(executor.loader.graph.leaf_nodes()) == []
                assert document.file.name == restored.file.name
                print('Recovery drill passed: user, application, history, interview, reminder, document and file bytes restored.')
        finally:
            connections.close_all()


if __name__ == '__main__':
    main()
