"""
Выгрузка списков в Excel: заявки, встречи, звонки, задачи.

Заказчик просил скачивать таблицы прямо из разделов, а звонки и задачи —
с возможностью «очень хорошо кастомизировать». Проверяется:

* файл берёт фильтры раздела и права сотрудника — чужое в него не попадает;
* столбцы идут в выбранном порядке, неизвестные пропускаются;
* сводные листы считают то, что обещают их названия;
* подписи — на языке пользователя;
* число запросов не растёт с числом строк.

Заодно — фильтры списка встреч: набор был описан, но к списку не подключён.
"""

import io
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.calls.models import Call, CallResult
from apps.crm.models import Application, ApplicationStatus, Client, ClientPhoneNumber, Meeting
from apps.tasks.models import Task
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class TableExportTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.company = Company.objects.create(name='Альфа', code='EXP_A', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.other = Company.objects.create(name='Бета', code='EXP_B', deal_currency='UZS',
                                            supported_currencies=['UZS'])
        self.department = Department.objects.create(company=self.company, name='Продажи', code='EXP_D')
        crm = ['CLIENT', 'APPLICATION', 'TASK', 'MEETING']
        self.head = self._employee('exp_head', 'Анна', crm + ['CALL'])
        self.manager = self._employee('exp_manager', 'Борис', crm)

        self.client_a = Client.objects.create(full_name='Каримов Азиз', company=self.company, created_by=self.head)
        ClientPhoneNumber.objects.create(client=self.client_a, phone_number='+998901112233', is_primary=True)
        self.client_b = Client.objects.create(full_name='Юсупова Дилноза', company=self.company, created_by=self.head)
        self.foreign = Client.objects.create(full_name='Чужой Клиент', company=self.other)

        self.api = APIClient()
        self.api.force_authenticate(self.head)

    def _employee(self, username, first_name, resources):
        role = Role.objects.create(name=username, code=username.upper())
        role.permissions.set(Permission.objects.filter(resource__in=resources, scope='COMPANY'))
        user = User.objects.create_user(username, password='pass-for-tests', first_name=first_name)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = self.company, self.department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def _excel(self, url, **params):
        response = self.api.get(url, {'export': 'excel', **params})
        self.assertEqual(response.status_code, 200, getattr(response, 'data', None))
        self.assertIn('spreadsheetml', response['Content-Type'])
        book = load_workbook(io.BytesIO(response.content))
        return {sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)] for sheet in book.worksheets}

    # ─────────────────────────── заявки ───────────────────────────

    def test_applications_columns_follow_the_chosen_order_and_filters(self):
        ApplicationStatus.objects.create(company=self.company, code='CALLBACK', name='Перезвонить позже')
        Application.objects.create(client=self.client_a, company=self.company, source='CALL',
                                   status='CALLBACK', created_by=self.head)
        Application.objects.create(client=self.client_b, company=self.company, source='OFFICE',
                                   status='NEW', created_by=self.manager)
        Application.objects.create(client=self.foreign, company=self.other, source='CALL', status='CALLBACK')

        sheets = self._excel('/api/applications/', columns='status,client,phone,unknown,client', status='CALLBACK',
                             lang='ru')
        rows = sheets['Список']
        self.assertEqual(rows[0], ['Статус', 'Клиент', 'Телефон'])
        # Код статуса в файле был бы непонятен — берётся название из справочника компании
        self.assertEqual(rows[1:], [['Перезвонить позже', 'Каримов Азиз', '+998901112233']])

    def test_applications_summary_by_manager_counts_statuses(self):
        for status, author in (('NEW', self.head), ('NEW', self.head), ('JUNK', self.manager)):
            Application.objects.create(client=self.client_a, company=self.company, source='CALL',
                                       status=status, created_by=author)

        sheets = self._excel('/api/applications/', summaries='by_manager', lang='en')
        summary = sheets['By manager']
        self.assertEqual(summary[0][:2], ['Manager', 'Total'])
        by_name = {row[0]: row for row in summary[1:]}
        self.assertEqual(by_name['Анна'][1], 2)
        self.assertEqual(by_name['Борис'][1], 1)
        self.assertEqual(by_name['Total'][1], 3)

    def test_columns_description_is_translated(self):
        response = self.api.get('/api/applications/', {'export': 'columns', 'lang': 'uz'})
        self.assertEqual(response.status_code, 200)
        titles = {column['key']: column['title'] for column in response.data['columns']}
        self.assertEqual(titles['client'], 'Mijoz')
        self.assertIn('by_source', [summary['key'] for summary in response.data['summaries']])

    def test_export_query_count_does_not_grow_with_rows(self):
        project_free = dict(company=self.company, source='CALL', created_by=self.head)

        def queries(rows):
            Application.objects.all().delete()
            for _ in range(rows):
                Application.objects.create(client=self.client_a, **project_free)
            with CaptureQueriesContext(connection) as captured:
                self._excel('/api/applications/', columns='id,client,phone,status,projects,open_tasks,manager',
                            summaries='by_manager,by_source')
            return len(captured)

        queries(1)  # прогрев: права и справочники кешируются при первом запросе
        self.assertEqual(queries(3), queries(15))

    # ─────────────────────────── встречи ──────────────────────────

    def _meeting(self, client, status, days, executor=None):
        return Meeting.objects.create(client=client, company=client.company, status=status,
                                      executor=executor or self.head, creator=self.head,
                                      planned_date=timezone.now() + timedelta(days=days))

    def test_meeting_list_applies_its_filters(self):
        held = self._meeting(self.client_a, Meeting.MeetingStatus.COMPLETED, -2)
        planned = self._meeting(self.client_b, Meeting.MeetingStatus.NEW, 3, executor=self.manager)

        def ids(**params):
            response = self.api.get('/api/meetings/', params)
            self.assertEqual(response.status_code, 200)
            return {row['id'] for row in response.data}

        self.assertEqual(ids(status='COMPLETED'), {held.id})
        self.assertEqual(ids(executor_id=self.manager.id), {planned.id})
        self.assertEqual(ids(search='Юсупова'), {planned.id})
        future = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.assertEqual(ids(planned_date_after=future), {planned.id})

    def test_meetings_export_with_summary_by_executor(self):
        self._meeting(self.client_a, Meeting.MeetingStatus.COMPLETED, -2)
        self._meeting(self.client_a, Meeting.MeetingStatus.NEW, -1)  # просрочена
        self._meeting(self.client_b, Meeting.MeetingStatus.NEW, 2, executor=self.manager)

        sheets = self._excel('/api/meetings/', columns='client,status,overdue', summaries='by_executor', lang='ru')
        self.assertEqual(sheets['Список'][0], ['Клиент', 'Статус', 'Просрочена'])
        self.assertIn(['Каримов Азиз', 'Запланирована', 'Да'], sheets['Список'])
        summary = sheets['По исполнителям']
        header = summary[0]
        anna = next(row for row in summary if row[0] == 'Анна')
        self.assertEqual(anna[header.index('Всего')], 2)
        self.assertEqual(anna[header.index('Состоялось')], 1)
        self.assertEqual(anna[header.index('Просрочено')], 1)

    # ─────────────────────────── звонки ───────────────────────────

    def _call(self, user, direction, status, talk, hours_ago=1, result=None):
        return Call.objects.create(
            direction=direction, status=status, client_phone='+998901112233', result=result,
            started_at=timezone.now() - timedelta(hours=hours_ago), talk_sec=talk, duration_sec=talk + 10,
            user=user, company=self.company, department=self.department, client=self.client_a)

    def test_calls_export_with_employee_summary_and_filters(self):
        deal = CallResult.objects.create(name='Договорились о встрече', company=self.company)
        self._call(self.head, Call.Direction.IN, Call.Status.ANSWERED, 120, result=deal)
        self._call(self.head, Call.Direction.IN, Call.Status.NO_ANSWER, 0)
        self._call(self.manager, Call.Direction.OUT, Call.Status.ANSWERED, 30)

        sheets = self._excel('/api/calls/', summaries='by_employee,by_hour,by_result', lang='ru')
        self.assertEqual(len(sheets['Список']), 4)
        summary = sheets['По сотрудникам']
        header = summary[0]
        anna = next(row for row in summary if row[0] == 'Анна')
        self.assertEqual(anna[header.index('Всего')], 2)
        self.assertEqual(anna[header.index('Пропущено входящих')], 1)
        self.assertEqual(anna[header.index('Дозвон, %')], 50)
        self.assertEqual(anna[header.index('Разговоры, мин')], 2)
        self.assertIn('По часам', sheets)
        self.assertIn('Договорились о встрече', [row[0] for row in sheets['По результатам']])

        # Фильтр раздела действует и на файл: короткие разговоры отсеяны
        filtered = self._excel('/api/calls/', columns='employee,talk_sec', min_talk=60)
        self.assertEqual(filtered['Список'][1:], [['Анна', 120]])

    def test_calls_export_needs_call_permission(self):
        self._call(self.head, Call.Direction.IN, Call.Status.ANSWERED, 120)
        self.api.force_authenticate(self.manager)
        response = self.api.get('/api/calls/', {'export': 'excel'})
        self.assertEqual(response.status_code, 403)

    # ─────────────────────────── задачи ───────────────────────────

    def _task(self, assignee, status, days, **extra):
        return Task.objects.create(title='Перезвонить', description='-', creator=self.head, assignee=assignee,
                                   company=self.company, department=self.department, status=status,
                                   deadline=timezone.now() + timedelta(days=days), **extra)

    def test_tasks_export_summary_by_assignee(self):
        self._task(self.manager, Task.TaskStatus.NEW, -1)  # просрочена
        self._task(self.manager, Task.TaskStatus.COMPLETED, -3, completed_with_delay=True)
        self._task(self.head, Task.TaskStatus.IN_PROGRESS, 2, client=self.client_a)

        sheets = self._excel('/api/tasks/', columns='title,assignee,overdue,client',
                             summaries='by_assignee,by_status', lang='ru')
        self.assertEqual(sheets['Список'][0], ['Задача', 'Исполнитель', 'Просрочена', 'Клиент'])
        summary = sheets['По исполнителям']
        header = summary[0]
        boris = next(row for row in summary if row[0] == 'Борис')
        self.assertEqual(boris[header.index('Всего')], 2)
        self.assertEqual(boris[header.index('Просрочено сейчас')], 1)
        self.assertEqual(boris[header.index('Завершено с опозданием')], 1)
        self.assertIn('По статусам', sheets)

    def test_tasks_export_respects_list_filters(self):
        self._task(self.manager, Task.TaskStatus.NEW, 1)
        self._task(self.head, Task.TaskStatus.NEW, 1)
        sheets = self._excel('/api/tasks/', columns='assignee', assignee=self.head.id)
        self.assertEqual(sheets['Список'][1:], [['Анна']])
