"""
Настраиваемый дашборд.

Заказчику понравились дашборды MemorCRM; просили, чтобы сотрудник сам
собирал на дашборде любые данные графиками, а для ролей (менеджер,
руководитель продаж, бухгалтер, колл-центр…) были готовые наборы — и всё
в пределах прав. Проверяется:

* каталог и данные виджета — только по разделам, открытым сотруднику, и
  не шире области дашборда («только свои»);
* разрезы, серии, «Остальные», сравнение с прошлым периодом;
* суммы в разных валютах приводятся к валюте компании, валюты без курса
  не теряются молча;
* платежи расторгнутых сделок не попадают в долг;
* доски по умолчанию по ролям, сохранение досок с проверкой и сброс;
* шаблоны компании: назначаются ролям, чужой компании не видны, создаёт
  только тот, кому можно;
* готовые списки и план-факт;
* число запросов не растёт с числом записей.
"""

import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Application, ApplicationStatus, Client
from apps.deals.models import Deal
from apps.finances.models import BeneficiaryAccount, ExchangeRate, Payment
from apps.realty.models import Building, Project, Property
from apps.reports.models import EmployeePlan
from apps.tasks.models import Task
from permissions.models import Company, Department, Permission, Role, UserProfile

from .engine import period_range, previous_range
from .models import DashboardLayout, DashboardTemplate

User = get_user_model()

CRM = ['CLIENT', 'APPLICATION', 'MEETING', 'TASK']
SALES = ['DEAL', 'BOOKING', 'PROPERTY', 'PROJECT', 'BUILDING']


def metric(dataset, measures, chart='kpi', **extra):
    return {'type': 'metric', 'dataset': dataset, 'measures': measures if isinstance(measures, list) else [measures],
            'chart': chart, **extra}


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class DashboardTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.today = timezone.localdate()
        self.company = Company.objects.create(name='Альфа', code='DSH_A', deal_currency='UZS',
                                              supported_currencies=['UZS', 'USD'])
        self.other = Company.objects.create(name='Бета', code='DSH_B', deal_currency='UZS',
                                            supported_currencies=['UZS'])
        self.department = Department.objects.create(company=self.company, name='Продажи', code='DSH_D')
        self.head = self.employee('dsh_head', 'Анна', CRM + SALES + ['PAYMENT', 'CALL', 'REPORT', 'DASHBOARD'],
                                  role_name='Руководитель')
        self.manager = self.employee('dsh_manager', 'Борис', CRM + ['DASHBOARD'], role_name='Менеджер',
                                     role_code='MANAGER_DSH')
        self.client_a = Client.objects.create(full_name='Каримов Азиз', company=self.company, created_by=self.head)
        self.foreign_client = Client.objects.create(full_name='Чужой', company=self.other)
        self.project = Project.objects.create(name='ЖК Север', address='А', company=self.company,
                                              price_currency='USD')
        self.building = Building.objects.create(project=self.project, name='1', floors_count=9)
        self.account = BeneficiaryAccount.objects.create(name='Счёт', company=self.company)
        self.units = 0
        self.api = APIClient()
        self.api.force_authenticate(self.head)

    def employee(self, username, first_name, resources, role_name, role_code=None, dashboard_scope='COMPANY'):
        role = Role.objects.create(name=role_name, code=role_code or username.upper())
        # Как у ролей заказчика: просмотр и компании, и своего
        perms = Permission.objects.filter(resource__in=[r for r in resources if r != 'DASHBOARD'],
                                          scope__in=['COMPANY', 'OWN'])
        dashboard = Permission.objects.filter(resource='DASHBOARD', action='VIEW', scope=dashboard_scope)
        role.permissions.set(list(perms) + (list(dashboard) if 'DASHBOARD' in resources else []))
        user = User.objects.create_user(username, password='pass-for-tests', first_name=first_name)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = self.company, self.department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def unit(self, status='SELECTION', price=Decimal('100000'), area=Decimal('50')):
        self.units += 1
        return Property.objects.create(building=self.building, property_type='APARTMENT', status=status,
                                       unit_number=str(self.units), floor=self.units % 5 + 1, area=area, price=price)

    def deal(self, price, currency='UZS', status=Deal.DealStatus.IN_PROGRESS, contract_date=None, by=None):
        return Deal.objects.create(
            company=self.company, client=self.client_a, property=self.unit(status='IN_DEAL'), status=status,
            created_by=by or self.head, currency=currency, initial_price=price, initial_price_per_sqm=Decimal('1'),
            contract_price=price, contract_date=contract_date or self.today,
        )

    def payment(self, deal, amount, status='PENDING', due=None, paid=None, currency='UZS'):
        return Payment.objects.create(
            company=self.company, deal=deal, client=deal.client, amount=amount, currency=currency, method='CASH',
            beneficiary_account=self.account, due_date=due or self.today, payment_date=paid, status=status,
            responsible_employee=deal.created_by,
        )

    def widget(self, widget, board=None, user=None, lang='ru'):
        api = self.api
        if user is not None:
            api = APIClient()
            api.force_authenticate(user)
        response = api.post(f'/api/dashboard/widget/?lang={lang}', {'widget': widget, 'board': board or {}},
                            format='json')
        self.assertEqual(response.status_code, 200, getattr(response, 'data', None))
        return response.data

    # ─────────────────────────── права ───────────────────────────

    def test_catalog_offers_only_sections_the_employee_can_view(self):
        api = APIClient()
        api.force_authenticate(self.manager)
        data = api.get('/api/dashboard/catalog/?lang=ru').data
        keys = {d['key'] for d in data['datasets']}
        self.assertTrue({'leads', 'clients', 'meetings', 'tasks'} <= keys)
        self.assertFalse(keys & {'calls', 'receipts', 'schedule', 'contracting', 'inventory'})
        self.assertNotIn('recent_deals', {item['key'] for item in data['lists']})
        self.assertFalse(data['can_manage_templates'])
        # Пресеты — только с доступными виджетами, финансовых у менеджера нет
        self.assertNotIn('finance', {p['key'] for p in data['presets']})
        # Без права на звонки данные не отдаются, даже если виджет прислать руками
        self.assertEqual(self.widget(metric('calls', 'count'), user=self.manager), {'error': 'no_access'})

    def test_dashboard_requires_dashboard_permission(self):
        stranger = self.employee('dsh_nodash', 'Вера', CRM, role_name='Без дашборда')
        api = APIClient()
        api.force_authenticate(stranger)
        self.assertEqual(api.get('/api/dashboard/catalog/').status_code, 403)
        self.assertEqual(api.post('/api/dashboard/widget/', {'widget': metric('leads', 'count')},
                                  format='json').status_code, 403)

    def test_leads_are_limited_to_company_and_to_dashboard_scope(self):
        Application.objects.create(client=self.client_a, company=self.company, source='CALL', created_by=self.head)
        Application.objects.create(client=self.client_a, company=self.company, source='CALL', created_by=self.manager)
        Application.objects.create(client=self.foreign_client, company=self.other, source='CALL')
        self.assertEqual(self.widget(metric('leads', 'count'))['totals']['count'], 2)
        # Дашборд «только свои» не показывает цифры всей компании, хотя в разделе их видно
        own = self.employee('dsh_own', 'Глеб', CRM + ['DASHBOARD'], role_name='Стажёр', dashboard_scope='OWN')
        Application.objects.create(client=self.client_a, company=self.company, source='CALL', created_by=own)
        self.assertEqual(self.widget(metric('leads', 'count'), user=own)['totals']['count'], 1)
        # «Только мои» — отбор по автору поверх прав
        self.assertEqual(self.widget(metric('leads', 'count', mine=True), user=self.manager)['totals']['count'], 1)

    # ─────────────────────────── разрезы ───────────────────────────

    def test_group_by_status_uses_company_names_colors_and_order(self):
        ApplicationStatus.objects.create(company=self.company, code='CALLBACK', name='Перезвонить', color='#123456',
                                         order=1)
        ApplicationStatus.objects.create(company=self.company, code='NEW', name='Новая', color='#2196f3', order=0)
        for status in ('CALLBACK', 'CALLBACK', 'NEW'):
            Application.objects.create(client=self.client_a, company=self.company, source='CALL', status=status,
                                       created_by=self.head)
        data = self.widget(metric('leads', 'count', 'donut', group_by='status'))
        self.assertEqual([(c['key'], c['label'], c['color']) for c in data['categories']],
                         [('NEW', 'Новая', '#2196f3'), ('CALLBACK', 'Перезвонить', '#123456')])
        self.assertEqual(data['series'][0]['data'], [1, 2])

    def test_days_without_events_are_present_and_split_makes_series(self):
        app = Application.objects.create(client=self.client_a, company=self.company, source='CALL',
                                         created_by=self.head)
        Application.objects.create(client=self.client_a, company=self.company, source='OFFICE', created_by=self.head)
        Application.objects.filter(pk=app.pk).update(created_at=timezone.now() - timedelta(days=3))
        data = self.widget(metric('leads', 'count', 'bar', group_by='day', split='source', period='last_7'))
        self.assertEqual(len(data['categories']), 7)
        self.assertEqual(data['bucket'], 'day')
        by_source = {s['key']: s['data'] for s in data['series']}
        self.assertEqual(sum(by_source['CALL']), 1)
        self.assertEqual(by_source['OFFICE'][-1], 1)
        self.assertEqual({s['label'] for s in data['series']}, {'Звонок', 'Офис'})

    def test_limit_moves_the_rest_into_other(self):
        for index in range(4):
            client = Client.objects.create(full_name=f'К{index}', company=self.company, created_by=self.head)
            for _ in range(index + 1):
                Application.objects.create(client=client, company=self.company, source='CALL',
                                           created_by=self.head, utm_campaign=f'camp{index}')
        data = self.widget(metric('leads', 'count', 'pie', group_by='campaign', limit=2))
        self.assertEqual([c['label'] for c in data['categories']], ['camp3', 'camp2', 'Остальные'])
        self.assertEqual(data['series'][0]['data'], [4, 3, 3])

    def test_kpi_compares_with_previous_period(self):
        Application.objects.create(client=self.client_a, company=self.company, source='CALL', created_by=self.head)
        old = Application.objects.create(client=self.client_a, company=self.company, source='CALL',
                                         created_by=self.head)
        Application.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1))
        data = self.widget(metric('leads', 'count', period='today'))
        self.assertEqual(data['totals']['count'], 1)
        self.assertEqual(data['compare']['totals']['count'], 1)

    def test_percent_measures_are_computed_per_group(self):
        Application.objects.create(client=self.client_a, company=self.company, source='CALL', status='CLOSED_WON',
                                   created_by=self.head)
        Application.objects.create(client=self.client_a, company=self.company, source='CALL', created_by=self.head)
        Application.objects.create(client=self.client_a, company=self.company, source='OFFICE', created_by=self.head)
        data = self.widget(metric('leads', 'conversion', 'bar', group_by='source'))
        self.assertAlmostEqual(data['totals']['conversion'], 33.3)
        values = dict(zip([c['key'] for c in data['categories']], data['series'][0]['data'], strict=False))
        self.assertEqual(values, {'CALL': 50.0, 'OFFICE': 0.0})

    # ─────────────────────────── деньги ───────────────────────────

    def test_money_is_converted_to_company_currency_by_contract_date(self):
        ExchangeRate.objects.create(currency='USD', date=self.today - timedelta(days=10), rate=Decimal('12000'))
        self.deal(Decimal('1000000'))
        self.deal(Decimal('100'), currency='USD')
        self.deal(Decimal('5'), currency='EUR')  # курса нет
        self.deal(Decimal('777'), status=Deal.DealStatus.CANCELLED)
        data = self.widget(metric('contracting', ['amount', 'count']))
        self.assertEqual(data['totals'], {'amount': 2200000.0, 'count': 3})
        self.assertEqual(data['currency'], 'UZS')
        self.assertEqual(data['missing_rates'], ['EUR'])

    def test_inventory_value_and_price_per_m2_by_status(self):
        ExchangeRate.objects.create(currency='USD', date=self.today, rate=Decimal('10000'))
        self.unit('SELECTION', Decimal('50000'), Decimal('50'))
        self.unit('SELECTION', Decimal('30000'), Decimal('50'))
        self.unit('SOLD', Decimal('70000'), Decimal('70'))
        data = self.widget(metric('inventory', ['value', 'count', 'area'], where={'status': ['SELECTION']}))
        self.assertEqual(data['totals'], {'value': 800000000.0, 'count': 2, 'area': 100.0})
        self.assertIsNone(data['period']['key'])  # склад — на сейчас, без периода
        price = self.widget(metric('inventory', 'price_m2', 'table', group_by='status'))
        values = dict(zip([c['key'] for c in price['categories']], price['series'][0]['data'], strict=False))
        self.assertEqual(values, {'SELECTION': 8000000.0, 'SOLD': 10000000.0})

    def test_terminated_deal_payments_are_not_debt(self):
        live = self.deal(Decimal('100'))
        dead = self.deal(Decimal('100'), status=Deal.DealStatus.TERMINATED)
        past = self.today - timedelta(days=40)
        self.payment(live, Decimal('30'), status='OVERDUE', due=past)
        self.payment(live, Decimal('20'), status='PAID', due=past, paid=past)
        self.payment(live, Decimal('50'), status='PENDING', due=self.today + timedelta(days=5))
        self.payment(dead, Decimal('999'), status='OVERDUE', due=past)
        data = self.widget(metric('schedule', ['planned', 'paid', 'remaining', 'overdue'], period='all'))
        self.assertEqual(data['totals'], {'planned': 100.0, 'paid': 20.0, 'remaining': 80.0, 'overdue': 30.0})
        data = self.widget(metric('schedule', ['collected_share', 'debtors', 'overdue_count'], period='all'))
        self.assertEqual(data['totals'], {'collected_share': 20.0, 'debtors': 1, 'overdue_count': 1})
        aging = self.widget(metric('schedule', 'overdue', 'bar', group_by='aging', period='all',
                                   where={'status': ['OVERDUE']}))
        self.assertEqual([c['key'] for c in aging['categories']], ['d60'])

    def test_receipts_keep_booking_fees_apart(self):
        deal = self.deal(Decimal('100'))
        self.payment(deal, Decimal('40'), status='PAID', paid=self.today)
        from apps.deals.models import Booking
        booking = Booking.objects.create(company=self.company, client=self.client_a, property=self.unit('BOOKING'),
                                         duration_days=3, created_by=self.head)
        Payment.objects.create(company=self.company, booking=booking, client=self.client_a, amount=Decimal('5'),
                               currency='UZS', method='CASH', beneficiary_account=self.account,
                               due_date=self.today, payment_date=self.today, status='PAID')
        data = self.widget(metric('receipts', ['amount', 'booking_fees', 'total']))
        self.assertEqual(data['totals'], {'amount': 40.0, 'booking_fees': 5.0, 'total': 45.0})

    # ─────────────────────────── доски ───────────────────────────

    def test_default_boards_follow_roles_and_drop_unavailable_widgets(self):
        api = APIClient()
        api.force_authenticate(self.manager)
        layout = api.get('/api/dashboard/layout/').data
        self.assertTrue(layout['is_default'])
        self.assertEqual([b['preset'] for b in layout['boards']], ['manager'])
        datasets = {w.get('dataset') or w.get('list') for w in layout['boards'][0]['widgets']}
        self.assertNotIn('calls', datasets)
        self.assertNotIn('contracting', datasets)
        self.assertIn('open_tasks', datasets)
        head_layout = self.api.get('/api/dashboard/layout/').data
        self.assertEqual([b['preset'] for b in head_layout['boards']], ['executive', 'operations', 'sales_head'])

    def test_saved_layout_is_cleaned_and_can_be_reset(self):
        boards = [{
            'id': 'b1', 'title': 'Моя', 'period': 'nonsense', 'project': 'x',
            'widgets': [
                metric('leads', ['count', 'bogus'], 'pie', id='w1'),  # круг без разреза — нельзя
                {'type': 'metric', 'dataset': 'unknown', 'measures': ['count']},
                {'type': 'list', 'list': 'open_tasks', 'limit': 500},
                metric('leads', 'count', 'bar', group_by='status', split='status'),
            ],
        }]
        saved = self.api.put('/api/dashboard/layout/', {'boards': boards, 'active': 'b1'}, format='json').data
        board = saved['boards'][0]
        self.assertEqual(board['period'], 'month')
        self.assertIsNone(board['project'])
        self.assertEqual(len(board['widgets']), 3)
        first, tasks, bar = board['widgets']
        self.assertEqual((first['measures'], first['chart']), (['count'], 'kpi'))
        self.assertEqual(tasks['limit'], 50)
        self.assertIsNone(bar['split'])
        self.assertFalse(self.api.get('/api/dashboard/layout/').data['is_default'])
        reset = self.api.delete('/api/dashboard/layout/').data
        self.assertTrue(reset['is_default'])
        self.assertFalse(DashboardLayout.objects.filter(user=self.head).exists())

    def test_company_template_becomes_default_for_its_role(self):
        role = self.manager.profile.roles.first()
        board = {'title': 'Для менеджеров', 'widgets': [metric('leads', 'count'), metric('calls', 'count')]}
        created = self.api.post('/api/dashboard/templates/', {'name': 'Менеджеры', 'board': board,
                                                               'roles': [role.pk]}, format='json')
        # Без права «Дашборд: редактирование» шаблоны не создаются
        self.assertEqual(created.status_code, 403)
        self.head.profile.is_system_admin = True
        self.head.profile.save()
        created = self.api.post('/api/dashboard/templates/', {'name': 'Менеджеры', 'board': board,
                                                               'roles': [role.pk]}, format='json')
        self.assertEqual(created.status_code, 201, created.data)
        api = APIClient()
        api.force_authenticate(self.manager)
        layout = api.get('/api/dashboard/layout/').data
        self.assertEqual(len(layout['boards']), 1)
        # Звонки менеджеру не открыты — из его копии шаблона виджет убран
        self.assertEqual([w['dataset'] for w in layout['boards'][0]['widgets']], ['leads'])
        # Шаблон другой компании не виден
        DashboardTemplate.objects.create(company=self.other, name='Чужой', board=board)
        names = [t['name'] for t in api.get('/api/dashboard/templates/').data]
        self.assertEqual(names, ['Менеджеры'])

    def test_preset_board_endpoint(self):
        board = self.api.get('/api/dashboard/presets/finance/').data
        self.assertEqual(board['preset'], 'finance')
        self.assertTrue(board['widgets'])
        self.assertEqual(self.api.get('/api/dashboard/presets/nope/').status_code, 404)

    # ─────────────────────────── списки ───────────────────────────

    def test_open_tasks_list_shows_my_overdue_first(self):
        now = timezone.now()
        Task.objects.create(title='Позже', assignee=self.head, creator=self.head, company=self.company,
                            deadline=now + timedelta(days=2))
        Task.objects.create(title='Просрочена', assignee=self.head, creator=self.head, company=self.company,
                            deadline=now - timedelta(days=1))
        Task.objects.create(title='Чужая', assignee=self.manager, creator=self.head, company=self.company,
                            deadline=now)
        Task.objects.create(title='Готово', assignee=self.head, creator=self.head, company=self.company,
                            status='COMPLETED', deadline=now)
        rows = self.widget({'type': 'list', 'list': 'open_tasks', 'mine': True})['rows']
        self.assertEqual([r['primary'] for r in rows], ['Просрочена', 'Позже'])
        self.assertEqual(rows[0]['badge']['label'], 'Просрочено')

    def test_recent_deals_hide_money_columns_without_payment_access(self):
        deal = self.deal(Decimal('100'))
        self.payment(deal, Decimal('30'), status='PAID', paid=self.today)
        self.payment(deal, Decimal('70'), status='OVERDUE', due=self.today - timedelta(days=3))
        row = self.widget({'type': 'list', 'list': 'recent_deals'})['rows'][0]
        self.assertEqual((row['paid'], row['remaining'], row['overdue'], row['overdue_days']), (30.0, 70.0, 70.0, 3))
        seller = self.employee('dsh_seller', 'Дина', CRM + SALES + ['DASHBOARD'], role_name='Продавец')
        data = self.widget({'type': 'list', 'list': 'recent_deals'}, user=seller)
        self.assertNotIn('paid', {c['key'] for c in data['columns']})
        self.assertNotIn('paid', data['rows'][0])

    def test_personal_plan_fact(self):
        EmployeePlan.objects.create(employee=self.head, year=self.today.year, month=self.today.month,
                                    contracting_units_plan=4, contracting_money_plan=Decimal('1000'),
                                    revenue_money_plan=Decimal('100'))
        self.deal(Decimal('500'))
        data = self.widget({'type': 'list', 'list': 'plan_fact', 'options': {'target': 'me'}})
        rows = {r['key']: r for r in data['rows']}
        self.assertEqual((rows['contracting_units']['fact'], rows['contracting_units']['plan']), (1, 4))
        self.assertEqual(rows['contracting_money']['percentage'], 50.0)
        self.assertTrue(data['has_plan'])

    # ─────────────────────────── скорость ───────────────────────────

    def test_query_count_does_not_grow_with_rows(self):
        ExchangeRate.objects.create(currency='USD', date=self.today - timedelta(days=1), rate=Decimal('12000'))
        widget = metric('contracting', ['amount', 'count', 'price_m2'], 'table', group_by='manager')

        def count_queries():
            with CaptureQueriesContext(connection) as ctx:
                self.widget(widget)
            return len(ctx.captured_queries)

        self.deal(Decimal('100'))
        self.deal(Decimal('100'), currency='USD', by=self.manager)
        count_queries()  # первый запрос ещё загружает профиль и компанию сотрудника
        few = count_queries()
        for index in range(15):
            self.deal(Decimal('100'), currency='USD' if index % 2 else 'UZS',
                      by=self.manager if index % 3 else self.head)
        self.assertEqual(count_queries(), few)


class PeriodTests(TestCase):
    def test_periods(self):
        from datetime import date
        today = date(2026, 12, 20)
        self.assertEqual(period_range('month', today), (date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual(period_range('prev_month', today), (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual(period_range('week', today), (date(2026, 12, 14), date(2026, 12, 20)))
        self.assertEqual(period_range('quarter', today), (date(2026, 10, 1), date(2026, 12, 31)))
        self.assertEqual(period_range('last_12m', today), (date(2026, 1, 1), date(2026, 12, 31)))
        self.assertEqual(period_range('next_6m', today), (date(2026, 12, 1), date(2027, 5, 31)))
        self.assertEqual(period_range('all', today), (None, None))
        self.assertEqual(period_range('custom', today, '2026-12-10', '2026-12-01'),
                         (date(2026, 12, 1), date(2026, 12, 10)))
        self.assertEqual(previous_range(date(2026, 10, 1), date(2026, 12, 31)), (date(2026, 7, 1), date(2026, 9, 30)))
        self.assertEqual(previous_range(date(2026, 12, 14), date(2026, 12, 20)), (date(2026, 12, 7), date(2026, 12, 13)))
