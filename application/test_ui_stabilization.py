from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Interview, JobApplication, StatusHistory


class KanbanStatusReadbackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.user = User.objects.create_user(username='kanban-readback', password='TestPass123!')
        other = User.objects.create_user(username='other-readback', password='TestPass123!')
        cls.job = JobApplication.objects.create(
            user=cls.user, company='Readback Company', job_title='Developer',
            status='applied', application_date=timezone.localdate(),
        )
        cls.hidden = JobApplication.objects.create(user=other, company='Private Company', job_title='Private Role')

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse('application_status_state', args=[self.job.pk])

    def test_owner_gets_uncached_saved_status_without_creating_history(self):
        response = self.client.get(self.url)
        self.assertJSONEqual(response.content, {'ok': True, 'status': 'applied', 'status_label': 'Applied'})
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        self.assertFalse(StatusHistory.objects.exists())
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, 'applied')

    def test_readback_reflects_successful_update_and_history_is_preserved(self):
        self.client.post(reverse('application_status_update', args=[self.job.pk]), {'status': 'interview'})
        self.assertEqual(self.client.get(self.url).json()['status'], 'interview')
        self.assertEqual(StatusHistory.objects.filter(application=self.job).count(), 1)

    def test_failed_update_readback_still_returns_saved_status(self):
        response = self.client.post(reverse('application_status_update', args=[self.job.pk]), {'status': 'invalid'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(self.url).json()['status'], 'applied')
        self.assertFalse(StatusHistory.objects.exists())

    def test_other_user_and_missing_objects_are_not_exposed(self):
        for pk in (self.hidden.pk, 999999):
            response = self.client.get(reverse('application_status_state', args=[pk]))
            self.assertEqual(response.status_code, 404)
            self.assertNotContains(response, 'Private Company', status_code=404)

    def test_anonymous_readback_requires_login(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next={self.url}")

    def test_readback_cannot_be_used_to_write(self):
        self.assertEqual(self.client.post(self.url, {'status': 'offer'}).status_code, 405)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, 'applied')

    def test_status_changes_still_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(reverse('application_status_update', args=[self.job.pk]), {'status': 'offer'})
        self.assertEqual(response.status_code, 403)
        self.job.refresh_from_db()
        self.assertEqual(self.job.status, 'applied')
        self.assertFalse(StatusHistory.objects.exists())


class DashboardMetricClarityTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='metric-clarity', password='TestPass123!')
        self.client.force_login(self.user)
        today = timezone.localdate()
        self.jobs = {}
        for status, _ in JobApplication.STATUS_CHOICES:
            self.jobs[status] = JobApplication.objects.create(
                user=self.user, company=f'Metric {status}', job_title='Developer', status=status,
                application_date=(today.replace(day=1) - timedelta(days=1)) if status == 'withdrawn' else today,
            )
        StatusHistory.objects.create(
            user=self.user, application=self.jobs['rejected'], old_status='applied', new_status='offer',
        )
        Interview.objects.create(
            user=self.user, application=self.jobs['applied'], scheduled_at=timezone.now() + timedelta(days=1),
        )

    def test_clarified_labels_preserve_actual_calculations(self):
        response = self.client.get(reverse('dashboard'))
        for field, expected in {
            'total_applications': 7, 'active_count': 5, 'interviews_count': 2,
            'offers_count': 2, 'submitted_count': 6, 'applied_this_month': 5,
            'response_rate': 83, 'interview_rate': 50, 'offer_rate': 33,
        }.items():
            with self.subTest(field=field):
                self.assertEqual(response.context[field], expected)
        for label in ('Interview stage', 'Offers received', 'Submitted this month', 'How these metrics work'):
            self.assertContains(response, label)
        self.assertContains(response, '<details class="metric-definitions">')
        self.assertContains(response, 'not the number of interview appointments')
        self.assertContains(response, '<dt>', count=9)

    def test_zero_submitted_rates_and_historical_offer_exclusion_remain(self):
        JobApplication.objects.filter(user=self.user).exclude(status='saved').delete()
        StatusHistory.objects.create(user=self.user, application=self.jobs['saved'], old_status='applied', new_status='offer')
        response = self.client.get(reverse('dashboard'))
        for name in ('submitted_count', 'offers_count', 'response_rate', 'interview_rate', 'offer_rate'):
            self.assertEqual(response.context[name], 0)

    def test_filter_labels_and_export_scope_are_explicit(self):
        response = self.client.get(reverse('application_list'), {'search': 'applied', 'page': 1})
        self.assertContains(response, '<label class="date-filter" for="filter-date-from">From')
        self.assertContains(response, '<label class="date-filter" for="filter-date-to">To')
        self.assertContains(response, 'aria-label="Application date from"')
        self.assertContains(response, 'Export all applications')
        exported = self.client.get(reverse('application_export'))
        self.assertIn('Metric saved', exported.content.decode())
        self.assertIn('Metric withdrawn', exported.content.decode())
