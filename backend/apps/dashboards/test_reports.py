"""
Отчёты на данных дашборда и кружки сотрудников над списками.

Заказчик: «всё, что можно посмотреть на дашборде, должно быть и отчётом»,
с выгрузкой в Excel; над каждым списком — кружки сотрудников в первой
строке. Проверяется:

* каталог отчётов — по праву «Отчёты», наборы — только разделов, которые
  сотрудник видит; ширина выборки — по области права на отчёты;
* таблица: все показатели набора столбцами; сводная со вторым разрезом —
  итоги по строкам и столбцам сходятся с общим итогом; файл Excel;
* кружки: варианты — сотрудники видимых записей (самые активные первыми),
  отбор принимает несколько id; у списка платежей со своим list() — тоже.
"""

import io
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.crm.models import Application, Client
from apps.deals.models import Deal
from apps.finances.models import BeneficiaryAccount, Payment
from apps.realty.models import Building, Project, Property
from apps.tasks.models import Task
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ReportAndPeopleTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.today = timezone.localdate()
        self.company = Company.objects.create(name='Альфа', code='RPT_A', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.other = Company.objects.create(name='Бета', code='RPT_B', deal_currency='UZS')
        self.department = Department.objects.create(company=self.company, name='Продажи', code='RPT_D')
        everything = ['CLIENT', 'APPLICATION', 'TASK', 'DEAL', 'PROPERTY', 'PROJECT', 'BUILDING', 'PAYMENT']
        self.head = self.employee('rpt_head', 'Анна', everything + ['REPORT'])
        self.second = self.employee('rpt_second', 'Борис', everything)
        self.no_reports = self.employee('rpt_plain', 'Вера', everything)
        self.client_a = Client.objects.create(full_name='Каримов', company=self.company, created_by=self.head)
        self.project = Project.objects.create(name='ЖК Север', address='А', company=self.company,
                                              price_currency='UZS')
        self.building = Building.objects.create(project=self.project, name='1', floors_count=9)
        self.account = BeneficiaryAccount.objects.create(name='Счёт', company=self.company)
        self.units = 0
        self.api = APIClient()
        self.api.force_authenticate(self.head)

    def employee(self, username, first_name, resources, scope=('COMPANY', 'OWN')):
        role = Role.objects.create(name=username, code=username.upper())
        role.permissions.set(Permission.objects.filter(resource__in=resources, scope__in=scope))
        user = User.objects.create_user(username, password='pass-for-tests', first_name=first_name)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = self.company, self.department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def lead(self, author, status='NEW', company=None):
        return Application.objects.create(client=self.client_a, company=company or self.company, source='CALL',
                                          status=status, created_by=author)

    def deal(self, author, status='IN_PROGRESS', price='100'):
        self.units += 1
        unit = Property.objects.create(building=self.building, property_type='APARTMENT', status='IN_DEAL',
                                       unit_number=str(self.units), floor=1, area=Decimal('50'), price=Decimal('1'))
        return Deal.objects.create(company=self.company, client=self.client_a, property=unit, status=status,
                                   created_by=author, currency='UZS', initial_price=Decimal(price),
                                   initial_price_per_sqm=Decimal('1'), contract_price=Decimal(price),
                                   contract_date=self.today)

    # ─────────────────────────── отчёты ───────────────────────────

    def test_catalog_needs_report_permission_and_lists_only_visible_datasets(self):
        self.api.force_authenticate(self.no_reports)
        self.assertEqual(self.api.get('/api/reports/catalog/').status_code, 403)

        self.api.force_authenticate(self.head)
        data = self.api.get('/api/reports/catalog/').data
        keys = {dataset['key'] for dataset in data['datasets']}
        self.assertIn('leads', keys)
        self.assertNotIn('calls', keys)  # у роли нет права на звонки
        self.assertFalse([report for report in data['quick'] if report['dataset'] == 'calls'])
        self.assertTrue([report for report in data['quick'] if report['dataset'] == 'contracting'])

    def test_table_has_all_measures_as_columns(self):
        for _ in range(2):
            self.lead(self.head)
        self.lead(self.second)
        self.lead(None, company=self.other)

        data = self.api.get('/api/reports/table/', {'dataset': 'leads', 'group_by': 'manager', 'period': 'all'}).data
        self.assertEqual([column['key'] for column in data['columns']], ['count', 'won', 'lost', 'conversion'])
        counts = {row['label']: row['values'][0] for row in data['rows']}
        self.assertEqual(counts, {'Анна': 2, 'Борис': 1})
        self.assertEqual(data['total'][0], 3)

    def test_pivot_totals_add_up(self):
        self.deal(self.head, 'IN_PROGRESS', '100')
        self.deal(self.head, 'CLOSED_WON', '200')
        self.deal(self.second, 'CLOSED_WON', '300')

        data = self.api.get('/api/reports/table/', {
            'dataset': 'deals', 'group_by': 'manager', 'split': 'status', 'measure': 'amount', 'period': 'all',
        }).data
        titles = [column['title'] for column in data['columns']]
        self.assertEqual(titles[-1], 'Итого')
        by_manager = {row['label']: row['values'][-1] for row in data['rows']}
        self.assertEqual(by_manager, {'Анна': 300, 'Борис': 300})
        self.assertEqual(data['total'][-1], 600)
        self.assertEqual(sum(data['total'][:-1]), 600)

    def test_report_scope_follows_report_permission(self):
        # Отчёты «только свои», разделы — по компании: в отчёте только свои заявки
        own = self.employee('rpt_own', 'Глеб', ['APPLICATION', 'CLIENT'])
        own_report = Permission.objects.filter(resource='REPORT', scope='OWN')
        own.profile.roles.first().permissions.add(*own_report)
        self.lead(own)
        self.lead(self.head)
        self.api.force_authenticate(User.objects.get(pk=own.pk))
        data = self.api.get('/api/reports/table/', {'dataset': 'leads', 'period': 'all'}).data
        self.assertEqual(data['total'][0], 1)

    def test_dataset_without_access_is_refused(self):
        response = self.api.get('/api/reports/table/', {'dataset': 'calls', 'group_by': 'employee'})
        self.assertEqual(response.status_code, 403)

    def test_excel_has_table_and_parameters(self):
        self.lead(self.head)
        self.lead(self.second)
        response = self.api.get('/api/reports/table/', {
            'dataset': 'leads', 'group_by': 'manager', 'period': 'all', 'export': 'excel', 'lang': 'ru',
            'title': 'Заявки по менеджерам',
        })
        self.assertEqual(response.status_code, 200)
        book = load_workbook(io.BytesIO(response.content))
        self.assertEqual(book.sheetnames, ['Заявки по менеджерам', 'Параметры'])
        rows = [list(row) for row in book.worksheets[0].iter_rows(values_only=True)]
        self.assertEqual(rows[0][:2], ['Менеджер', 'Заявок'])
        self.assertEqual(rows[-1][:2], ['Итого', 2])

    # ─────────────────────────── кружки ───────────────────────────

    def test_people_options_and_multi_id_filter(self):
        for _ in range(3):
            self.lead(self.second)
        self.lead(self.head)
        self.lead(None)

        options = self.api.get('/api/applications/', {'people': 'options'}).data
        self.assertEqual([row['name'] for row in options], ['Борис', 'Анна'])  # активные первыми
        self.assertEqual(options[0]['count'], 3)

        def ids(value):
            response = self.api.get('/api/applications/', {'created_by': value})
            rows = response.data['results'] if isinstance(response.data, dict) else response.data
            return len(rows)

        self.assertEqual(ids(f'{self.head.pk},{self.second.pk}'), 4)
        self.assertEqual(ids(str(self.second.pk)), 3)

    def test_own_scope_sees_only_self_in_options(self):
        own = self.employee('rpt_own2', 'Дина', ['TASK'], scope=('OWN',))
        Task.objects.create(title='Своя', description='-', creator=own, assignee=own, company=self.company,
                            deadline=timezone.now())
        Task.objects.create(title='Чужая', description='-', creator=self.head, assignee=self.head,
                            company=self.company, deadline=timezone.now())
        self.api.force_authenticate(own)
        options = self.api.get('/api/tasks/', {'people': 'options'}).data
        self.assertEqual([row['name'] for row in options], ['Дина'])

    def test_payment_list_people_and_filter(self):
        first = self.deal(self.head)
        second = self.deal(self.second)
        for deal in (first, second, second):
            Payment.objects.create(company=self.company, deal=deal, client=deal.client, amount=Decimal('10'),
                                   currency='UZS', method='CASH', beneficiary_account=self.account,
                                   due_date=self.today, responsible_employee=deal.created_by)
        options = self.api.get('/api/finances/payments/', {'people': 'options'}).data
        self.assertEqual([(row['name'], row['count']) for row in options], [('Борис', 2), ('Анна', 1)])
        response = self.api.get('/api/finances/payments/', {'manager': f'{self.head.pk},{self.second.pk}', 'page': 1})
        self.assertEqual(response.data['count'], 3)

    def test_meeting_filters_and_creator_options(self):
        from datetime import timedelta

        from apps.crm.models import Meeting

        now = timezone.now()
        lead = self.lead(self.head)
        other_building = Building.objects.create(project=self.project, name='2', floors_count=9)

        def meeting(**extra):
            data = {'client': self.client_a, 'company': self.company, 'executor': self.head, 'creator': self.head,
                    'status': 'NEW', 'planned_date': now + timedelta(days=1)}
            data.update(extra)
            return Meeting.objects.create(**data)

        planned = meeting(application=lead, interested_building=self.building)
        overdue = meeting(planned_date=now - timedelta(days=1), creator=self.second)
        needs_result = meeting(status='COMPLETED', is_auto_created=True, planned_date=now - timedelta(days=2),
                               interested_building=other_building)
        meeting(status='COMPLETED', result_comment='Купил')  # обычная состоявшаяся

        def ids(**params):
            response = self.api.get('/api/meetings/', params)
            rows = response.data['results'] if isinstance(response.data, dict) else response.data
            return {row['id'] for row in rows}

        self.api.force_authenticate(User.objects.get(pk=self.head.pk))
        self.head.profile.roles.first().permissions.add(
            *Permission.objects.filter(resource='MEETING', scope__in=['COMPANY', 'OWN']))
        self.assertEqual(ids(state='planned'), {planned.pk})
        self.assertEqual(ids(state='overdue'), {overdue.pk})
        self.assertEqual(ids(state='needs_result'), {needs_result.pk})
        self.assertEqual(ids(creator_id=self.second.pk), {overdue.pk})
        self.assertEqual(ids(has_application='true'), {planned.pk})
        self.assertEqual(ids(building_id=other_building.pk), {needs_result.pk})
        self.assertEqual(ids(project_id=self.project.pk), {planned.pk, needs_result.pk})

        creators = self.api.get('/api/meetings/', {'people': 'options', 'field': 'creator'}).data
        self.assertEqual({row['name'] for row in creators}, {'Анна', 'Борис'})
        # Поле не из разрешённых — обычные варианты (исполнители)
        executors = self.api.get('/api/meetings/', {'people': 'options', 'field': 'client'}).data
        self.assertEqual([row['name'] for row in executors], ['Анна'])
