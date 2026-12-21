"""
Лента карточки, заметки, задачи по заявкам и быстрое добавление заявки.

Заказчик просил, чтобы на доске заявок было видно, у какой заявки нет
задачи, а в карточке — звонки, задачи и заметки одной лентой. Здесь
проверяется то, на чём это держится: задача знает свою заявку и клиента,
список заявок отдаёт ближайшую задачу, лента собирает события и не
показывает того, что сотруднику видеть не положено.
"""

import io
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.calls.models import Call
from apps.tasks.models import Task
from permissions.models import Company, Department, Permission, Role, UserProfile

from .models import Application, ApplicationLog, Client, ClientPhoneNumber, Note

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class CardFeedTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.company = Company.objects.create(name='Альфа', code='FEED_A', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.other_company = Company.objects.create(name='Бета', code='FEED_B', deal_currency='UZS',
                                                    supported_currencies=['UZS'])
        self.department = Department.objects.create(company=self.company, name='Продажи', code='FEED_D')

        crm = ['CLIENT', 'APPLICATION', 'TASK', 'MEETING']
        # Менеджер: свои заявки и клиенты, задачи; звонков не видит
        self.manager = self._employee('feed_manager', Permission.objects.filter(
            resource__in=crm, scope='COMPANY'))
        # Наблюдатель: заявки только смотрит
        self.viewer = self._employee('feed_viewer', Permission.objects.filter(
            resource__in=crm, scope='COMPANY', action='VIEW'))
        # Руководитель: всё по компании, включая звонки
        self.head = self._employee('feed_head', Permission.objects.filter(
            resource__in=crm + ['CALL'], scope='COMPANY'))

        self.client_a = Client.objects.create(full_name='Каримов Азиз', company=self.company,
                                              created_by=self.manager)
        ClientPhoneNumber.objects.create(client=self.client_a, phone_number='+998901112233', is_primary=True)
        self.application = Application.objects.create(client=self.client_a, company=self.company,
                                                      source='CALL', created_by=self.manager)
        self.foreign_client = Client.objects.create(full_name='Чужой', company=self.other_company)
        self.foreign_application = Application.objects.create(
            client=self.foreign_client, company=self.other_company, source='CALL')

        self.api = APIClient()
        self.api.force_authenticate(self.manager)

    def _employee(self, username, permissions):
        role = Role.objects.create(name=username, code=username.upper())
        role.permissions.set(permissions)
        user = User.objects.create_user(username, password='pass-for-tests', first_name=username)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = self.company, self.department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def _task(self, title, deadline, **extra):
        return Task.objects.create(
            title=title, description='-', creator=self.manager, assignee=self.manager,
            company=self.company, department=self.department, deadline=deadline, **extra)

    def _create_task(self, **payload):
        data = {
            'title': 'Перезвонить', 'description': 'Отправить планировки',
            'assignee_id': self.manager.pk,
            'deadline': (timezone.now() + timedelta(days=1)).isoformat(),
            **payload,
        }
        return self.api.post('/api/tasks/', data, format='json')

    # ─────────────────────────── задачи ───────────────────────────

    def test_task_from_application_gets_the_client(self):
        response = self._create_task(application=self.application.pk)
        self.assertEqual(response.status_code, 201, response.data)
        task = Task.objects.get(pk=response.data['id'])
        self.assertEqual(task.application, self.application)
        self.assertEqual(task.client, self.client_a)
        self.assertEqual(response.data['client_name'], 'Каримов Азиз')

    def test_task_cannot_point_to_a_foreign_application(self):
        response = self._create_task(application=self.foreign_application.pk)
        self.assertEqual(response.status_code, 400)
        self.assertIn('application', response.data)

    def test_task_client_must_match_application(self):
        other = Client.objects.create(full_name='Другой', company=self.company, created_by=self.manager)
        response = self._create_task(application=self.application.pk, client=other.pk)
        self.assertEqual(response.status_code, 400)
        self.assertIn('client', response.data)

    def test_tasks_filter_by_card(self):
        by_application = self._task('По заявке', timezone.now() + timedelta(days=1),
                                    application=self.application, client=self.client_a)
        by_client = self._task('По клиенту', timezone.now() + timedelta(days=2), client=self.client_a)
        self._task('Без карточки', timezone.now() + timedelta(days=3))

        ids = {row['id'] for row in self.api.get('/api/tasks/', {'application': self.application.pk}).data}
        self.assertEqual(ids, {by_application.pk})
        ids = {row['id'] for row in self.api.get('/api/tasks/', {'client': self.client_a.pk}).data}
        self.assertEqual(ids, {by_application.pk, by_client.pk})

    # ─────────────────────── ближайшая задача ───────────────────────

    def test_application_list_shows_nearest_open_task(self):
        soon = timezone.now() + timedelta(hours=3)
        self._task('Закрыта', timezone.now() + timedelta(hours=1), application=self.application,
                   status=Task.TaskStatus.COMPLETED)
        self._task('Ближайшая', soon, application=self.application)
        self._task('Позже', soon + timedelta(days=2), application=self.application)
        empty = Application.objects.create(client=self.client_a, company=self.company, source='OFFICE',
                                           created_by=self.manager)

        rows = {row['id']: row for row in self.api.get('/api/applications/').data}
        row = rows[self.application.pk]
        self.assertEqual(row['open_tasks_count'], 2)
        self.assertEqual(row['client_id'], self.client_a.pk)
        self.assertEqual(row['created_by_id'], self.manager.pk)
        self.assertAlmostEqual(
            timezone.datetime.fromisoformat(row['next_task_deadline']).timestamp(), soon.timestamp(), delta=1)
        self.assertIsNone(rows[empty.pk]['next_task_deadline'])
        self.assertEqual(rows[empty.pk]['open_tasks_count'], 0)

    def test_application_list_query_count_does_not_grow_with_tasks(self):
        def count_queries():
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.api.get('/api/applications/').status_code, 200)
            return len(queries)

        count_queries()  # первый запрос прогревает кэш прав пользователя
        baseline = count_queries()
        for number in range(5):
            app = Application.objects.create(client=self.client_a, company=self.company, source='CALL',
                                             created_by=self.manager)
            self._task(f'Задача {number}', timezone.now() + timedelta(days=1), application=app)
        self.assertEqual(count_queries(), baseline)

    # ─────────────────────────── лента ───────────────────────────

    def _call(self, user):
        return Call.objects.create(
            direction=Call.Direction.OUT, status=Call.Status.ANSWERED, client_phone='+998901112233',
            started_at=timezone.now() - timedelta(minutes=5), duration_sec=90, talk_sec=75,
            user=user, company=self.company, department=self.department, client=self.client_a)

    def test_application_feed_collects_events_in_time_order(self):
        ApplicationLog.objects.create(application=self.application, user=self.manager, action='Заявка создана.')
        Note.objects.create(company=self.company, client=self.client_a, application=self.application,
                            text='Хочет 5–8 этаж', created_by=self.manager)
        self._task('Перезвонить', timezone.now() + timedelta(days=1), application=self.application,
                   client=self.client_a)
        self._call(self.head)

        self.api.force_authenticate(self.head)
        data = self.api.get(f'/api/applications/{self.application.pk}/feed/').data
        kinds = [event['kind'] for event in data['results']]
        self.assertEqual(set(kinds), {'log', 'note', 'task', 'call'})
        times = [event['at'] for event in data['results']]
        self.assertEqual(times, sorted(times, reverse=True))
        call = next(event for event in data['results'] if event['kind'] == 'call')
        self.assertEqual(call['talk_sec'], 75)

    def test_feed_hides_calls_from_those_who_cannot_see_calls(self):
        self._call(self.head)
        data = self.api.get(f'/api/applications/{self.application.pk}/feed/').data
        self.assertNotIn('call', [event['kind'] for event in data['results']])

    def test_deleted_application_feed_is_readable_but_closed_for_notes(self):
        Application.objects.filter(pk=self.application.pk).update(is_deleted=True)
        self.assertEqual(self.api.get(f'/api/applications/{self.application.pk}/feed/').status_code, 200)
        response = self.api.post(f'/api/applications/{self.application.pk}/notes/', {'text': 'x'}, format='json')
        self.assertEqual(response.status_code, 404)

    def test_feed_of_a_foreign_application_is_not_found(self):
        response = self.api.get(f'/api/applications/{self.foreign_application.pk}/feed/')
        self.assertEqual(response.status_code, 404)

    # ─────────────────────────── заметки ───────────────────────────

    def test_note_on_application_appears_in_client_feed(self):
        response = self.api.post(f'/api/applications/{self.application.pk}/notes/',
                                 {'text': '  Приедет в субботу  '}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['text'], 'Приедет в субботу')
        note = Note.objects.get()
        self.assertEqual((note.client, note.application, note.created_by),
                         (self.client_a, self.application, self.manager))

        data = self.api.get(f'/api/clients/{self.client_a.pk}/feed/').data
        self.assertIn('Приедет в субботу', [event.get('text') for event in data['results']])

    def test_viewer_cannot_write_notes(self):
        self.api.force_authenticate(self.viewer)
        response = self.api.post(f'/api/applications/{self.application.pk}/notes/', {'text': 'Тест'},
                                 format='json')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Note.objects.exists())

    def test_empty_note_is_rejected(self):
        response = self.api.post(f'/api/clients/{self.client_a.pk}/notes/', {'text': '   '}, format='json')
        self.assertEqual(response.status_code, 400)

    # ───────────────────── быстрое добавление ─────────────────────

    def test_quick_add_creates_client_and_application(self):
        response = self.api.post('/api/applications/quick/',
                                 {'full_name': 'Мирзаев Отабек', 'phone_number': '90 555 44 33'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        application = Application.objects.get(pk=response.data['id'])
        self.assertEqual(application.client.full_name, 'Мирзаев Отабек')
        self.assertEqual(application.created_by, self.manager)
        self.assertEqual(application.company, self.company)
        self.assertEqual(application.client.phone_numbers.get().phone_number, '+998905554433')
        log = application.logs.get()
        self.assertEqual(log.user, self.manager)

    def test_quick_add_reuses_the_client_and_recent_application(self):
        # Заявка из setUp старше суток — повтором она уже не считается
        Application.objects.filter(pk=self.application.pk).update(
            created_at=timezone.now() - timedelta(days=2))
        first = self.api.post('/api/applications/quick/',
                              {'full_name': 'Каримов', 'phone_number': '+998 90 111 22 33'}, format='json')
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.data['client_id'], self.client_a.pk)
        again = self.api.post('/api/applications/quick/',
                              {'full_name': 'Каримов', 'phone_number': '901112233'}, format='json')
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.data['duplicate'])
        self.assertEqual(again.data['id'], first.data['id'])

    def test_quick_add_rejects_a_short_phone(self):
        response = self.api.post('/api/applications/quick/', {'full_name': 'Тест', 'phone_number': '12345'},
                                 format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('phone_number', response.data)

    def test_quick_add_requires_the_right_to_add_applications(self):
        self.api.force_authenticate(self.viewer)
        response = self.api.post('/api/applications/quick/',
                                 {'full_name': 'Тест', 'phone_number': '901234567'}, format='json')
        self.assertEqual(response.status_code, 403)


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ListFilterTests(TestCase):
    """Новые отборы списков: статусы компании, менеджер, поиск, задачи, долги."""

    def setUp(self):
        from apps.crm.models import ApplicationStatus

        self.company = Company.objects.create(name='Фильтры', code='FLT', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.admin = User.objects.create_user('flt_admin', password='pass-for-tests')
        self.admin.profile.is_system_admin = True
        self.admin.profile.company = self.company
        self.admin.profile.save()
        self.other = User.objects.create_user('flt_other', password='pass-for-tests')
        ApplicationStatus.objects.get_or_create(code='THINKING', defaults={'name': 'Думают', 'order': 5})
        self.api = APIClient()
        self.api.force_authenticate(User.objects.get(pk=self.admin.pk))

        self.karimov = Client.objects.create(full_name='Каримов Азиз', company=self.company)
        ClientPhoneNumber.objects.create(client=self.karimov, phone_number='+998901112245', is_primary=True)
        self.nazarov = Client.objects.create(full_name='Назаров Улугбек', company=self.company)
        self.thinking = Application.objects.create(client=self.karimov, company=self.company, source='CALL',
                                                   status='THINKING', created_by=self.admin)
        self.fresh = Application.objects.create(client=self.nazarov, company=self.company, source='CALL',
                                                status='NEW', created_by=self.other)

    def ids(self, **params):
        response = self.api.get('/api/applications/', params)
        self.assertEqual(response.status_code, 200, response.data)
        return {row['id'] for row in response.data}

    def test_status_accepts_company_codes_and_lists(self):
        self.assertEqual(self.ids(status='THINKING'), {self.thinking.pk})
        self.assertEqual(self.ids(status='THINKING,NEW'), {self.thinking.pk, self.fresh.pk})

    def test_manager_and_search(self):
        self.assertEqual(self.ids(created_by=self.other.pk), {self.fresh.pk})
        self.assertEqual(self.ids(search='Каримов'), {self.thinking.pk})
        # Телефон в другом написании
        self.assertEqual(self.ids(search='90 111 22 45'), {self.thinking.pk})

    def test_task_state(self):
        Task.objects.create(title='Просрочена', description='-', creator=self.admin, assignee=self.admin,
                            company=self.company, deadline=timezone.now() - timedelta(hours=2),
                            application=self.thinking)
        self.assertEqual(self.ids(task_state='overdue'), {self.thinking.pk})
        self.assertEqual(self.ids(task_state='none'), {self.fresh.pk})
