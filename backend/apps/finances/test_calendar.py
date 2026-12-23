"""
Календарь платежей и задолженность.

Бухгалтерия заказчика сверяет поступления по дням: сколько ждали в этот
день, что пришло, что просрочено. Задолженность — по договорам, с числом
дней просрочки. Здесь проверяется, что календарь и долг считают одно и то
же: действующие договоры, только ожидаемые и полученные деньги.
"""

import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Client, ClientPhoneNumber
from apps.deals.models import Deal
from apps.realty.models import Building, Project, Property
from permissions.models import Company, Department, Permission, Role, UserProfile

from .models import BeneficiaryAccount, Payment, PaymentType

User = get_user_model()

CALENDAR_URL = '/api/finances/calendar/'
DAY_URL = '/api/finances/calendar/payments/'
DEBTS_URL = '/api/finances/debts/'


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PaymentCalendarTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.month_start = self.today.replace(day=1)
        self.company = Company.objects.create(name='Андижан', code='CAL_A', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.user = User.objects.create_user('cal_accountant', password='pass-for-tests',
                                             first_name='Голибжон', last_name='Юсупов')
        self.user.profile.is_system_admin = True
        self.user.profile.company = self.company
        self.user.profile.save()
        self.other_manager = User.objects.create_user('cal_manager', password='pass-for-tests')
        self.api = APIClient()
        self.api.force_authenticate(User.objects.get(pk=self.user.pk))

        self.project = Project.objects.create(name='ЖК Нур', address='А', company=self.company)
        self.other_project = Project.objects.create(name='ЖК Бахор', address='Б', company=self.company)
        self.building = Building.objects.create(project=self.project, name='Блок 3', floors_count=9)
        self.other_building = Building.objects.create(project=self.other_project, name='1', floors_count=9)
        self.client_a = Client.objects.create(full_name='Каримов Азиз', company=self.company)
        ClientPhoneNumber.objects.create(client=self.client_a, phone_number='+998901112245', is_primary=True)
        self.payment_type = PaymentType.objects.create(name='Взнос', company=self.company)
        self.account = BeneficiaryAccount.objects.create(name='Счёт', details='-', company=self.company)
        self.units = 0
        self.deal = self.make_deal(contract_number='Д-0458')

    def make_deal(self, status=Deal.DealStatus.IN_PROGRESS, building=None, contract_number=''):
        self.units += 1
        price = Decimal('100000000')
        unit = Property.objects.create(building=building or self.building, property_type='APARTMENT',
                                       unit_number=str(40 + self.units), floor=7, area=Decimal('64.2'),
                                       price=price, status=Property.PropertyStatus.IN_DEAL)
        return Deal.objects.create(company=self.company, client=self.client_a, property=unit, status=status,
                                   created_by=self.user, currency='UZS', initial_price=price,
                                   initial_price_per_sqm=Decimal('1'), contract_price=price,
                                   contract_date=self.today, contract_number=contract_number or None)

    def payment(self, amount, status, due_date, deal=None, payment_date=None, responsible=None):
        return Payment.objects.create(
            company=self.company, client=self.client_a, deal=deal or self.deal, amount=Decimal(amount),
            currency='UZS', payment_type=self.payment_type, beneficiary_account=self.account,
            method='CASHLESS', due_date=due_date, status=status, payment_date=payment_date,
            responsible_employee=responsible or self.user,
        )

    def get(self, url, **params):
        response = self.api.get(url, params)
        self.assertEqual(response.status_code, 200, getattr(response, 'data', response))
        return response.data

    # ─────────────────────────── календарь ───────────────────────────

    def test_days_split_plan_into_paid_pending_and_overdue(self):
        day = self.month_start
        self.payment('12500000', Payment.PaymentStatus.PAID, day, payment_date=day)
        self.payment('6400000', Payment.PaymentStatus.PENDING, day)
        self.payment('9900000', Payment.PaymentStatus.OVERDUE, day)
        self.payment('1000000', Payment.PaymentStatus.CANCELLED, day)

        data = self.get(CALENDAR_URL, date_from=day.isoformat(), date_to=day.isoformat())
        self.assertEqual(data['currency'], 'UZS')
        self.assertEqual(len(data['days']), 1)
        cell = data['days'][0]
        self.assertEqual(cell['date'], day.isoformat())
        self.assertEqual(cell['count'], 3)
        self.assertEqual(Decimal(str(cell['total'])), Decimal('28800000'))
        self.assertEqual(Decimal(str(cell['paid'])), Decimal('12500000'))
        self.assertEqual(Decimal(str(cell['pending'])), Decimal('6400000'))
        self.assertEqual(Decimal(str(cell['overdue'])), Decimal('9900000'))
        totals = data['totals']
        self.assertEqual(Decimal(str(totals['remaining'])), Decimal('16300000'))
        self.assertEqual(totals['remaining_count'], 2)

    def test_default_range_is_the_current_month(self):
        self.payment('1000000', Payment.PaymentStatus.PENDING, self.month_start)
        self.payment('2000000', Payment.PaymentStatus.PENDING, self.month_start - timedelta(days=1))
        data = self.get(CALENDAR_URL)
        self.assertEqual(data['date_from'], self.month_start.isoformat())
        self.assertEqual([cell['date'] for cell in data['days']], [self.month_start.isoformat()])

    def test_dead_deals_are_not_in_the_plan(self):
        dead = self.make_deal(status=Deal.DealStatus.TERMINATED)
        self.payment('5000000', Payment.PaymentStatus.OVERDUE, self.month_start, deal=dead)
        data = self.get(CALENDAR_URL)
        self.assertEqual(data['days'], [])

    def test_filters_by_project_and_manager(self):
        other = self.make_deal(building=self.other_building)
        self.payment('1000000', Payment.PaymentStatus.PENDING, self.month_start)
        self.payment('2000000', Payment.PaymentStatus.PENDING, self.month_start, deal=other,
                     responsible=self.other_manager)

        by_project = self.get(CALENDAR_URL, project=self.other_project.pk)
        self.assertEqual(Decimal(str(by_project['totals']['total'])), Decimal('2000000'))
        by_manager = self.get(CALENDAR_URL, manager=self.user.pk)
        self.assertEqual(Decimal(str(by_manager['totals']['total'])), Decimal('1000000'))

    def test_highlight_marks_days_of_the_searched_client(self):
        other_client = Client.objects.create(full_name='Назаров Улугбек', company=self.company)
        other = self.make_deal(contract_number='Д-0502')
        Deal.objects.filter(pk=other.pk).update(client=other_client)
        self.payment('1000000', Payment.PaymentStatus.PENDING, self.month_start)
        day2 = self.month_start + timedelta(days=1)
        Payment.objects.create(
            company=self.company, client=other_client, deal=other, amount=Decimal('2000000'), currency='UZS',
            payment_type=self.payment_type, beneficiary_account=self.account, method='CASHLESS',
            due_date=day2, status=Payment.PaymentStatus.PENDING, responsible_employee=self.user)

        data = self.get(CALENDAR_URL, highlight='Назаров')
        self.assertEqual(data['highlight_days'], [day2.isoformat()])
        # Календарь показывает весь месяц, а не только совпадения
        self.assertEqual(data['totals']['count'], 2)
        data = self.get(CALENDAR_URL, highlight='0458')
        self.assertEqual(data['highlight_days'], [self.month_start.isoformat()])
        rows = self.get(DAY_URL, search='901112245')['results']
        self.assertEqual({row['client']['full_name'] for row in rows}, {'Каримов Азиз'})

    def test_payment_list_filters(self):
        other = self.make_deal(building=self.other_building)
        self.payment('1000000', Payment.PaymentStatus.PENDING, self.month_start)
        self.payment('2000000', Payment.PaymentStatus.PENDING, self.month_start, deal=other,
                     responsible=self.other_manager)
        rows = self.get('/api/finances/payments/', project=self.other_project.pk)
        self.assertEqual([row['deal']['id'] for row in rows], [other.pk])
        rows = self.get('/api/finances/payments/', manager=self.user.pk, amount_min=500000, amount_max=1500000)
        self.assertEqual(len(rows), 1)

    def test_deal_filters(self):
        indebted = self.make_deal(contract_number='Д-0777')
        self.payment('1000000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=3), deal=indebted)
        ids = {row['id'] for row in self.get('/api/deals/', has_debt='true')}
        self.assertEqual(ids, {indebted.pk})
        ids = {row['id'] for row in self.get('/api/deals/', search='0777')}
        self.assertEqual(ids, {indebted.pk})
        ids = {row['id'] for row in self.get('/api/deals/', project_id=self.other_project.pk)}
        self.assertEqual(ids, set())

    def test_bad_range_is_rejected(self):
        response = self.api.get(CALENDAR_URL, {'date_from': '2027-02-01', 'date_to': '2027-01-01'})
        self.assertEqual(response.status_code, 400)
        response = self.api.get(CALENDAR_URL, {'date_from': 'вчера'})
        self.assertEqual(response.status_code, 400)

    # ─────────────────────────── список дня ───────────────────────────

    def test_day_list_has_phone_contract_and_property(self):
        day = self.month_start
        self.payment('12500000', Payment.PaymentStatus.PAID, day, payment_date=day)
        pending = self.payment('6400000', Payment.PaymentStatus.PENDING, day)

        data = self.get(DAY_URL, date_from=day.isoformat(), date_to=day.isoformat(), status='unpaid')
        self.assertEqual([row['id'] for row in data['results']], [pending.pk])
        row = data['results'][0]
        self.assertEqual(row['client']['phone'], '+998901112245')
        self.assertEqual(row['deal']['contract_number'], 'Д-0458')
        self.assertEqual(row['property'], 'ЖК Нур, Блок 3, №41')
        self.assertEqual(row['amount'], '6400000.00')
        self.assertEqual(row['responsible'], 'Голибжон Юсупов')

    def test_day_list_export_to_excel(self):
        self.payment('6400000', Payment.PaymentStatus.PENDING, self.month_start)
        response = self.api.get(DAY_URL, {'export': 'excel'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b'PK'))

    def test_day_list_rejects_unknown_status(self):
        response = self.api.get(DAY_URL, {'status': 'all'})
        self.assertEqual(response.status_code, 400)

    # ─────────────────────────── задолженность ───────────────────────────

    def test_debts_group_overdue_payments_by_contract(self):
        old = self.today - timedelta(days=41)
        self.payment('10000000', Payment.PaymentStatus.OVERDUE, old)
        self.payment('9800000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=11))
        self.payment('5000000', Payment.PaymentStatus.PENDING, self.today + timedelta(days=5))
        other = self.make_deal(contract_number='Д-0391')
        self.payment('8750000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=7), deal=other)

        data = self.get(DEBTS_URL)
        self.assertEqual(data['count'], 2)
        self.assertEqual(Decimal(str(data['total'])), Decimal('28550000'))
        first, second = data['results']
        # По умолчанию самые давние долги сверху
        self.assertEqual(first['deal']['contract_number'], 'Д-0458')
        self.assertEqual(first['days_overdue'], 41)
        self.assertEqual(first['count'], 2)
        self.assertEqual(first['debt'], '19800000.00')
        self.assertEqual(first['oldest_due_date'], old.isoformat())
        self.assertEqual(first['client']['phone'], '+998901112245')
        self.assertEqual(second['deal']['contract_number'], 'Д-0391')

        by_debt = self.get(DEBTS_URL, ordering='debt')
        self.assertEqual([row['deal']['contract_number'] for row in by_debt['results']], ['Д-0391', 'Д-0458'])

    def test_debts_search_by_contract(self):
        self.payment('10000000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=3))
        other = self.make_deal(contract_number='Д-0391')
        self.payment('8750000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=7), deal=other)
        data = self.get(DEBTS_URL, search='0391')
        self.assertEqual([row['deal']['id'] for row in data['results']], [other.pk])

    def test_debts_export_to_excel(self):
        self.payment('10000000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=3))
        response = self.api.get(DEBTS_URL, {'export': 'excel'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'],
                         'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.assertTrue(response.content.startswith(b'PK'))

    def test_debts_reject_unknown_ordering(self):
        response = self.api.get(DEBTS_URL, {'ordering': 'amount; drop'})
        self.assertEqual(response.status_code, 400)

    def _two_debtors(self):
        """Д-0458: два платежа, 41 день, 19,8 млн. Д-0391: другой клиент, дом и менеджер, 7 дней, 8,75 млн."""
        self.payment('10000000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=41))
        self.payment('9800000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=11))
        other_client = Client.objects.create(full_name='Юсупова Мадина', company=self.company)
        ClientPhoneNumber.objects.create(client=other_client, phone_number='+998935557788', is_primary=True)
        other = self.make_deal(contract_number='Д-0391', building=self.other_building)
        other.client = other_client
        other.save(update_fields=['client'])
        payment = self.payment('8750000', Payment.PaymentStatus.OVERDUE, self.today - timedelta(days=7),
                               deal=other, responsible=self.other_manager)
        Payment.objects.filter(pk=payment.pk).update(client=other_client)
        return other

    def test_debts_filter_by_every_column(self):
        """У каждого столбца задолженности свой отбор — и на экране, и в файле."""
        other = self._two_debtors()
        other_unit = other.property.unit_number
        cases = {
            'contract': ({'contract': '0391'}, ['Д-0391']),
            # Регистр кириллицы SQLite в тестах не сравнивает, PostgreSQL на проде — сравнивает
            'client': ({'client': 'Мадина'}, ['Д-0391']),
            # Номер в любом написании: без кода страны и с пробелами
            'phone': ({'phone': '93 555 77 88'}, ['Д-0391']),
            'project': ({'project': self.other_project.pk}, ['Д-0391']),
            'building': ({'building': self.building.pk}, ['Д-0458']),
            'unit': ({'unit': other_unit}, ['Д-0391']),
            'debt_min': ({'debt_min': '10 000 000'}, ['Д-0458']),
            'debt_max': ({'debt_max': '9000000'}, ['Д-0391']),
            'days_min': ({'days_min': 30}, ['Д-0458']),
            'days_max': ({'days_max': 10}, ['Д-0391']),
            'since_after': ({'since_after': (self.today - timedelta(days=8)).isoformat()}, ['Д-0391']),
            'since_before': ({'since_before': (self.today - timedelta(days=40)).isoformat()}, ['Д-0458']),
            'count_min': ({'count_min': 2}, ['Д-0458']),
            'count_max': ({'count_max': 1}, ['Д-0391']),
            'manager': ({'manager': self.other_manager.pk}, ['Д-0391']),
            'managers': ({'manager': f'{self.other_manager.pk},{self.user.pk}', 'ordering': 'client'},
                         ['Д-0458', 'Д-0391']),
        }
        for name, (params, expected) in cases.items():
            with self.subTest(name):
                data = self.get(DEBTS_URL, **params)
                self.assertEqual([row['deal']['contract_number'] for row in data['results']], expected)
                self.assertEqual(data['count'], len(expected))

    def test_debts_total_follows_filters(self):
        self._two_debtors()
        data = self.get(DEBTS_URL, days_max=10)
        self.assertEqual(Decimal(str(data['total'])), Decimal('8750000'))

    def test_debts_reject_bad_filter_values(self):
        for params in ({'debt_min': 'много'}, {'days_max': 'x'}, {'since_after': '23.12.2026'}):
            with self.subTest(params):
                self.assertEqual(self.api.get(DEBTS_URL, params).status_code, 400)

    def test_debts_export_offers_columns_and_keeps_filters(self):
        import openpyxl

        self._two_debtors()
        options = self.get(DEBTS_URL, export='columns', lang='ru')
        keys = [column['key'] for column in options['columns']]
        self.assertEqual(keys[:4], ['contract', 'client', 'phone', 'property'])
        self.assertIn('days_overdue', keys)
        self.assertIn('responsible', keys)

        response = self.api.get(DEBTS_URL, {'export': 'excel', 'columns': 'contract,debt_in_base,days_overdue',
                                            'days_min': 30, 'lang': 'ru'})
        self.assertEqual(response.status_code, 200)
        sheet = openpyxl.load_workbook(io.BytesIO(response.content)).active
        rows = list(sheet.iter_rows(values_only=True))
        self.assertEqual(rows[0], ('Договор', 'Долг в валюте компании', 'Дней просрочки'))
        # В файле ровно то, что на экране с этим отбором
        self.assertEqual(rows[1:], [('Д-0458', 19800000, 41)])


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PaymentCalendarAccessTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.company = Company.objects.create(name='Альфа', code='CAL_ACC', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.department = Department.objects.create(company=self.company, name='Продажи', code='CAL_ACC_D')

    def _employee(self, username, permissions):
        role = Role.objects.create(name=username, code=username.upper())
        role.permissions.set(permissions)
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = self.company, self.department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def test_without_payment_rights_the_tabs_are_closed(self):
        user = self._employee('cal_no_rights', Permission.objects.filter(resource='CLIENT'))
        api = APIClient()
        api.force_authenticate(user)
        for url in (CALENDAR_URL, DAY_URL, DEBTS_URL):
            self.assertEqual(api.get(url).status_code, 403, url)

    def test_debts_export_needs_the_export_right(self):
        """Видеть долги на экране и выгрузить их файлом — разные права, как у списка платежей."""
        view_only = Permission.objects.filter(resource='PAYMENT', action='VIEW')
        api = APIClient()
        api.force_authenticate(self._employee('cal_view_only', view_only))
        self.assertEqual(api.get(DEBTS_URL).status_code, 200)
        for mode in ('columns', 'excel'):
            self.assertEqual(api.get(DEBTS_URL, {'export': mode}).status_code, 403, mode)

        exporter = self._employee('cal_exporter', Permission.objects.filter(
            resource='PAYMENT', action__in=('VIEW', 'EXPORT')))
        api.force_authenticate(exporter)
        self.assertEqual(api.get(DEBTS_URL, {'export': 'columns'}).status_code, 200)
