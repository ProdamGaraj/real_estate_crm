"""
Планировщик действительно запускает задачи.

Entrypoint образа всегда заканчивался запуском gunicorn и отбрасывал
переданную команду. Контейнер планировщика выглядел работающим, но брони не
истекали, а платежи не становились просроченными. Заметить это по самим
командам нельзя: каждая из них исправна.
"""

import re
from datetime import timedelta
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.core.management import call_command, get_commands
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.crm.models import Client, Meeting
from permissions.models import Company

ENTRYPOINT = Path(settings.BASE_DIR) / 'docker-entrypoint.sh'
COMPOSE = Path(settings.BASE_DIR).parent / 'docker-compose.yml'


@skipUnless(COMPOSE.exists(), 'В образе нет docker-compose.yml')
class SchedulerSetupTests(SimpleTestCase):
    def setUp(self):
        text = COMPOSE.read_text(encoding='utf-8')
        self.service = re.search(r'\n  scheduler:\n(.*?)\n  # ={10,}', text, re.S).group(1)

    def test_entrypoint_runs_the_given_command(self):
        script = ENTRYPOINT.read_text(encoding='utf-8')
        self.assertIn('exec gosu app "$@"', script)
        # До миграций и веб-сервера: планировщику они не нужны
        self.assertLess(script.index('exec gosu app "$@"'), script.index('manage.py migrate'))
        self.assertNotIn('\r', ENTRYPOINT.read_bytes().decode('utf-8').split('\n')[0])

    def test_every_scheduled_command_exists(self):
        scheduled = re.findall(r'python manage\.py (\w+)', self.service)
        self.assertIn('expire_bookings', scheduled)
        self.assertIn('refresh_overdue_payments', scheduled)
        self.assertFalse(set(scheduled) - set(get_commands()))

    def test_call_recordings_outlive_the_container(self):
        self.assertIn('./backend/media/calls:/app/media/calls', self.service)

    def test_stopped_scheduler_is_noticed(self):
        self.assertIn('touch /tmp/scheduler-alive', self.service)
        self.assertIn('find /tmp/scheduler-alive -mmin', self.service)


class StaleMeetingTests(TestCase):
    def test_deleted_meeting_is_left_alone(self):
        company = Company.objects.create(name='Компания', code='SCHED')
        person = Client.objects.create(full_name='Клиент', company=company)
        long_ago = timezone.now() - timedelta(days=30)
        visible, deleted = (
            Meeting.objects.create(company=company, client=person, planned_date=long_ago, is_deleted=flag)
            for flag in (False, True)
        )
        call_command('close_stale_meetings', verbosity=0)
        visible.refresh_from_db()
        deleted.refresh_from_db()
        self.assertEqual(visible.status, Meeting.MeetingStatus.CANCELLED)
        self.assertEqual(deleted.status, Meeting.MeetingStatus.NEW)
