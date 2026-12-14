import csv
import io
from datetime import datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import JobApplication, Reminder
from .views import csv_safe


class CsvSafetyTests(SimpleTestCase):
    def test_formula_prefixes_after_whitespace_and_controls_are_escaped(self):
        for prefix in ('', ' ', '\t', '\r\n', '\x00', '\x1b', '\u00a0', '\ufeff', ' \t\x00'):
            for formula in ('=1+1', '+SUM(A1)', '-1+2', '@SUM(A1)'):
                with self.subTest(prefix=repr(prefix), formula=formula):
                    self.assertEqual(csv_safe(prefix + formula), "'" + prefix + formula)

    def test_harmless_data_is_preserved_exactly(self):
        for value in ('Acme, Inc.', 'Role "Lead"', 'Line one\nLine two', '  Acme  ', '\tAcme', "'=1+1", '', 'x=1', 42):
            with self.subTest(value=value):
                self.assertEqual(csv_safe(value), str(value))
        self.assertEqual(csv_safe(None), '')


class ApplicationDateFilterSafetyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(username='date-filter-safety', password='TestPass123!')
        cls.other_user = User.objects.create_user(username='other-filter-user', password='TestPass123!')
        cls.today = timezone.localdate()
        for company, days in [('Acme Earlier', 10), ('Acme Latest', 0)]:
            JobApplication.objects.create(
                user=cls.user, company=company, job_title='Developer', status='applied',
                application_date=cls.today - timedelta(days=days),
            )
        JobApplication.objects.create(
            user=cls.other_user, company='Hidden Acme', job_title='Developer',
            status='applied', application_date=cls.today,
        )

    def setUp(self):
        self.client.force_login(self.user)

    def test_invalid_calendar_and_malformed_dates_are_ignored_safely(self):
        for key in ('date_from', 'date_to'):
            for value in ('2026-02-31', '2026-13-01', 'not-a-date', '99999-01-01', '2026-01-01T10:00:00'):
                with self.subTest(key=key, value=value):
                    response = self.client.get(reverse('application_list'), {key: value})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.context['page_obj'].paginator.count, 2)
                    self.assertContains(response, 'date is invalid and was ignored')
                    self.assertNotContains(response, 'Hidden Acme')

    def test_missing_and_blank_dates_do_not_add_errors(self):
        for params in ({}, {'date_from': '', 'date_to': '   '}):
            response = self.client.get(reverse('application_list'), params)
            self.assertEqual(response.context['page_obj'].paginator.count, 2)
            self.assertEqual(response.context['date_filter_errors'], [])

    def test_valid_bound_is_retained_when_the_other_is_invalid(self):
        response = self.client.get(reverse('application_list'), {
            'date_from': '2026-02-31', 'date_to': (self.today - timedelta(days=1)).isoformat(),
        })
        self.assertContains(response, 'Acme Earlier')
        self.assertNotContains(response, 'Acme Latest')
        self.assertEqual(response.context['page_obj'].paginator.count, 1)

    def test_reversed_range_is_ignored_with_explanation(self):
        response = self.client.get(reverse('application_list'), {
            'date_from': self.today.isoformat(),
            'date_to': (self.today - timedelta(days=1)).isoformat(),
        })
        self.assertEqual(response.context['page_obj'].paginator.count, 2)
        self.assertContains(response, 'No date range was applied.')

    def test_valid_dates_combine_with_search_status_sort_and_pagination(self):
        JobApplication.objects.bulk_create([
            JobApplication(user=self.user, company=f'Acme Item {index:02}', job_title='Developer',
                           status='applied', application_date=self.today)
            for index in range(12)
        ])
        params = {
            'search': 'Acme', 'status': 'applied', 'sort': 'company_za', 'page': '2',
            'date_from': self.today.isoformat(), 'date_to': self.today.isoformat(),
        }
        response = self.client.get(reverse('application_list'), params)
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertEqual(len(response.context['applications']), 3)
        self.assertEqual(response.context['page_obj'].paginator.count, 13)
        for key in ('search', 'status', 'sort', 'date_from', 'date_to'):
            self.assertIn(f'{key}={params[key]}', response.context['page_prefix'])
        self.assertNotContains(response, 'Hidden Acme')

    def test_csv_export_preserves_format_and_hardens_control_prefixed_formula(self):
        JobApplication.objects.filter(user=self.user, company='Acme Latest').update(
            notes=' \t=HYPERLINK("https://example.test")', location='Vilnius, Lithuania',
        )
        response = self.client.get(reverse('application_export'))
        rows = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual(len(rows), 2)
        row = next(row for row in rows if 'Acme Latest' in row.values())
        self.assertIn("' \t=HYPERLINK(\"https://example.test\")", row.values())
        self.assertIn('Vilnius, Lithuania', row.values())
        self.assertNotIn('Hidden Acme', response.content.decode())


class OverdueReminderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(username='overdue-user', password='TestPass123!')
        cls.other_user = User.objects.create_user(username='hidden-reminder-user', password='TestPass123!')
        cls.job = JobApplication.objects.create(user=cls.user, company='Reminder Company', job_title='Developer')
        cls.other_job = JobApplication.objects.create(user=cls.other_user, company='Hidden Company', job_title='Developer')

    def setUp(self):
        self.client.force_login(self.user)
        # A local date different from UTC catches accidental date-only/naive comparisons.
        today = timezone.localdate()
        self.now = datetime(today.year, today.month, today.day, 0, 30, tzinfo=ZoneInfo('Europe/Vilnius'))

    def reminder(self, title, offset, **kwargs):
        return Reminder.objects.create(
            user=kwargs.pop('user', self.user), application=kwargs.pop('application', self.job),
            title=title, due_at=self.now + offset, **kwargs,
        )

    def dashboard(self):
        with patch('application.views.timezone.now', return_value=self.now.astimezone(datetime_timezone.utc)):
            return self.client.get(reverse('dashboard'))

    def test_overdue_upcoming_and_completed_reminders_are_separated(self):
        overdue = self.reminder('Overdue follow-up', timedelta(minutes=-1))
        upcoming = self.reminder('Upcoming follow-up', timedelta(minutes=1))
        self.reminder('Completed overdue', timedelta(days=-2), completed=True)
        self.reminder('Completed upcoming', timedelta(days=2), completed=True)
        response = self.dashboard()
        self.assertEqual(list(response.context['overdue_reminders']), [overdue])
        self.assertEqual(list(response.context['upcoming_reminders']), [upcoming])
        self.assertContains(response, '>Overdue</h3>')
        self.assertContains(response, 'Overdue follow-up')
        self.assertContains(response, 'Upcoming follow-up')
        self.assertNotContains(response, 'Completed overdue')
        self.assertNotContains(response, 'Completed upcoming')

    def test_due_now_is_upcoming_not_both(self):
        reminder = self.reminder('Due now', timedelta())
        response = self.dashboard()
        self.assertEqual(list(response.context['overdue_reminders']), [])
        self.assertEqual(list(response.context['upcoming_reminders']), [reminder])

    def test_other_user_and_inconsistent_owner_reminders_are_hidden(self):
        self.reminder('Other user secret', timedelta(days=-1), user=self.other_user, application=self.other_job)
        self.reminder('Wrong parent secret', timedelta(days=-1), application=self.other_job)
        self.reminder('Wrong owner secret', timedelta(days=-1), user=self.other_user)
        response = self.dashboard()
        self.assertEqual(list(response.context['overdue_reminders']), [])
        self.assertNotContains(response, 'secret')

    def test_overdue_list_is_compact_and_oldest_first(self):
        for days in range(1, 8):
            self.reminder(f'Overdue {days}', timedelta(days=-days))
        response = self.dashboard()
        self.assertEqual([r.title for r in response.context['overdue_reminders']],
                         ['Overdue 7', 'Overdue 6', 'Overdue 5', 'Overdue 4', 'Overdue 3'])

    def test_empty_reminders_still_use_compact_empty_state(self):
        response = self.dashboard()
        self.assertNotContains(response, 'data-overdue-reminders')
        self.assertContains(response, 'No reminders due.')
