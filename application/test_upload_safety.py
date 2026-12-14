import io
import struct
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipExtFile, ZipFile

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import DOCUMENT_UPLOAD_LIMIT_MESSAGE
from .models import (
    MAX_DOCUMENT_FILE_SIZE,
    MAX_ODT_ARCHIVE_ENTRIES,
    MAX_ODT_UNCOMPRESSED_SIZE,
    ODT_MIMETYPE,
    ApplicationDocument,
    JobApplication,
    validate_document_file,
)


class OdtUploadSafetyTests(SimpleTestCase):
    def archive_bytes(self, entries=None, compression=ZIP_STORED):
        buffer = io.BytesIO()
        with ZipFile(buffer, 'w', compression=compression) as archive:
            for name, content in entries or [
                ('mimetype', ODT_MIMETYPE),
                ('content.xml', b'<office:document>Demo</office:document>'),
            ]:
                archive.writestr(name, content)
        return buffer.getvalue()

    def upload(self, content):
        return SimpleUploadedFile('demo.odt', content)

    def assert_rejected(self, content):
        upload = self.upload(content)
        with self.assertRaisesMessage(ValidationError, 'The file contents do not match the selected file type.'):
            validate_document_file(upload)
        self.assertEqual(upload.tell(), 0)

    def test_legitimate_stored_and_compressed_odt_are_accepted(self):
        for compression in (ZIP_STORED, ZIP_DEFLATED):
            with self.subTest(compression=compression):
                upload = self.upload(self.archive_bytes(compression=compression))
                upload.seek(3)
                validate_document_file(upload)
                self.assertEqual(upload.tell(), 3)

    def test_mimetype_read_is_strictly_bounded(self):
        reads = []
        original_read = ZipExtFile.read

        def bounded_read(entry, size=-1):
            reads.append(size)
            return original_read(entry, size)

        with patch.object(ZipExtFile, 'read', new=bounded_read):
            validate_document_file(self.upload(self.archive_bytes()))
        self.assertEqual(reads, [len(ODT_MIMETYPE) + 1])

    def test_oversized_mimetype_is_rejected_without_decompression(self):
        content = self.archive_bytes([('mimetype', ODT_MIMETYPE + b'x' * 100)])
        with patch.object(ZipFile, 'open') as open_entry:
            self.assert_rejected(content)
        open_entry.assert_not_called()

    def test_forged_large_expanded_size_is_rejected_without_reading(self):
        content = bytearray(self.archive_bytes())
        central_entry = content.index(b'PK\x01\x02')
        struct.pack_into('<I', content, central_entry + 24, MAX_ODT_UNCOMPRESSED_SIZE + 1)
        with patch.object(ZipFile, 'open') as open_entry:
            self.assert_rejected(bytes(content))
        open_entry.assert_not_called()

    def test_excessive_compression_ratio_is_rejected(self):
        content = self.archive_bytes([
            ('mimetype', ODT_MIMETYPE),
            ('content.xml', b'x' * (1024 * 1024 + 1)),
        ], compression=ZIP_DEFLATED)
        with patch.object(ZipFile, 'open') as open_entry:
            self.assert_rejected(content)
        open_entry.assert_not_called()

    def test_too_many_archive_entries_are_rejected(self):
        entries = [('mimetype', ODT_MIMETYPE)] + [
            (f'Pictures/{index}.txt', b'') for index in range(MAX_ODT_ARCHIVE_ENTRIES)
        ]
        self.assert_rejected(self.archive_bytes(entries))

    def test_duplicate_mimetype_is_rejected(self):
        with self.assertWarns(UserWarning):
            content = self.archive_bytes([('mimetype', ODT_MIMETYPE), ('mimetype', ODT_MIMETYPE)])
        self.assert_rejected(content)

    def test_encrypted_entry_metadata_is_rejected(self):
        content = bytearray(self.archive_bytes())
        central_entry = content.index(b'PK\x01\x02')
        struct.pack_into('<H', content, central_entry + 8, 1)
        with patch.object(ZipFile, 'open') as open_entry:
            self.assert_rejected(bytes(content))
        open_entry.assert_not_called()

    def test_corrupt_missing_and_wrong_mimetype_have_friendly_errors(self):
        corrupt_crc = self.archive_bytes().replace(ODT_MIMETYPE, b'x' + ODT_MIMETYPE[1:], 1)
        fixtures = [
            b'PK\x03\x04truncated',
            self.archive_bytes([('content.xml', b'<document/>')]),
            self.archive_bytes([('mimetype', b'x' * len(ODT_MIMETYPE))]),
            corrupt_crc,
        ]
        for content in fixtures:
            with self.subTest(content_size=len(content)):
                self.assert_rejected(content)

    def test_pdf_and_docx_validation_remain_supported(self):
        docx = self.archive_bytes([('[Content_Types].xml', b'<Types/>'), ('word/document.xml', b'<document/>')])
        for name, content in [('demo.pdf', b'%PDF-1.4\n%%EOF'), ('demo.docx', docx)]:
            with self.subTest(name=name):
                validate_document_file(SimpleUploadedFile(name, content))


# Keep boundary fixtures in memory: Windows cannot unlink open temporary uploads
# inside Django's test-only InMemoryStorage. The validation limit is unchanged.
@override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=2 * MAX_DOCUMENT_FILE_SIZE)
class AttachmentBudgetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username='upload-safety', password='TestPass123!')

    def setUp(self):
        self.client.force_login(self.user)

    def application_data(self, **overrides):
        return {
            'company': 'Upload Safety Company', 'job_title': 'Developer',
            'location': 'Vilnius', 'status': 'applied',
            'application_date': timezone.localdate(), **overrides,
        }

    def pdf(self, name, size):
        return SimpleUploadedFile(name, b'%PDF-' + b'x' * (size - 5), content_type='application/pdf')

    def test_single_upload_at_budget_is_accepted(self):
        response = self.client.post(reverse('application_create'), self.application_data(
            cv_file=self.pdf('cv.pdf', MAX_DOCUMENT_FILE_SIZE),
        ))
        self.assertRedirects(response, reverse('application_list'))
        document = ApplicationDocument.objects.get()
        self.assertEqual(document.file_size, MAX_DOCUMENT_FILE_SIZE)
        self.assertEqual(document.user, self.user)

    def test_combined_uploads_at_budget_are_accepted_and_owned(self):
        half = MAX_DOCUMENT_FILE_SIZE // 2
        response = self.client.post(reverse('application_create'), self.application_data(
            cv_file=self.pdf('cv.pdf', half), cover_letter_file=self.pdf('letter.pdf', half),
        ))
        self.assertRedirects(response, reverse('application_list'))
        job = JobApplication.objects.get()
        self.assertEqual(job.documents.count(), 2)
        self.assertFalse(job.documents.exclude(user=self.user).exists())
        self.assertEqual(sum(job.documents.values_list('file_size', flat=True)), MAX_DOCUMENT_FILE_SIZE)

    def test_combined_oversize_uploads_do_not_create_records_or_store_files(self):
        half = MAX_DOCUMENT_FILE_SIZE // 2
        with patch('application.views.create_uploaded_application_document') as store:
            response = self.client.post(reverse('application_create'), self.application_data(
                cv_file=self.pdf('cv.pdf', half), cover_letter_file=self.pdf('letter.pdf', half + 1),
            ))
        self.assertContains(response, DOCUMENT_UPLOAD_LIMIT_MESSAGE)
        self.assertEqual(response.context['form']['company'].value(), 'Upload Safety Company')
        self.assertFalse(JobApplication.objects.exists())
        self.assertFalse(ApplicationDocument.objects.exists())
        store.assert_not_called()

    def test_invalid_application_never_stores_valid_attachments(self):
        with patch('application.views.create_uploaded_application_document') as store:
            response = self.client.post(reverse('application_create'), self.application_data(
                company='', cv_file=self.pdf('cv.pdf', 100),
            ))
        self.assertContains(response, 'Company name is required.')
        self.assertFalse(JobApplication.objects.exists())
        store.assert_not_called()

    def test_database_save_failure_never_stores_attachments(self):
        with patch.object(JobApplication, 'save', side_effect=RuntimeError('Simulated database failure')):
            with patch('application.views.create_uploaded_application_document') as store:
                with self.assertLogs('django.request', level='ERROR'):
                    with self.assertRaisesMessage(RuntimeError, 'Simulated database failure'):
                        self.client.post(reverse('application_create'), self.application_data(
                            cv_file=self.pdf('cv.pdf', 100),
                        ))
        self.assertFalse(JobApplication.objects.exists())
        self.assertFalse(ApplicationDocument.objects.exists())
        store.assert_not_called()

    def test_oversized_edit_preserves_application_and_existing_document(self):
        job = JobApplication.objects.create(user=self.user, **self.application_data())
        document = ApplicationDocument.objects.create(
            user=self.user, application=job, title='Existing document',
            file=self.pdf('existing.pdf', 100),
        )
        original_file = document.file.name
        half = MAX_DOCUMENT_FILE_SIZE // 2
        response = self.client.post(reverse('application_update', args=[job.pk]), self.application_data(
            company='Must not save', cv_file=self.pdf('cv.pdf', half),
            cover_letter_file=self.pdf('letter.pdf', half + 1),
        ))
        self.assertContains(response, DOCUMENT_UPLOAD_LIMIT_MESSAGE)
        job.refresh_from_db()
        document.refresh_from_db()
        self.assertEqual(job.company, 'Upload Safety Company')
        self.assertEqual(document.file.name, original_file)
        self.assertTrue(document.file.storage.exists(original_file))
        self.assertEqual(job.documents.count(), 1)

    def test_dedicated_document_form_uses_same_limit(self):
        job = JobApplication.objects.create(user=self.user, **self.application_data())
        url = reverse('document_create', args=[job.pk])
        response = self.client.get(url)
        self.assertContains(response, f'data-max-upload-bytes="{MAX_DOCUMENT_FILE_SIZE}"')
        response = self.client.post(url, {
            'title': 'Valid document', 'document_type': 'cv',
            'file': self.pdf('valid.pdf', MAX_DOCUMENT_FILE_SIZE),
        })
        self.assertEqual(response.status_code, 302)
        response = self.client.post(url, {
            'title': 'Oversized document', 'document_type': 'cv',
            'file': self.pdf('large.pdf', MAX_DOCUMENT_FILE_SIZE + 1),
        })
        self.assertContains(response, 'Document files must be 4 MiB or smaller.')
        self.assertEqual(job.documents.count(), 1)
