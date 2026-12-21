"""
Выгрузка в Excel из разделов «Сделки», «Брони», «Финансы → Платежи»,
«Клиенты» и со страницы дома — и новые отборы сделок и броней.

Заказчик: «каждый список надо уметь выгружать: выбрал фильтры, нажал
экспорт — грузится эта отфильтрованная таблица». Проверяется:

* файл берёт фильтры раздела и права сотрудника — чужая компания и
  отсеянные записи в него не попадают;
* суммы оплат по сделке получает только тот, кто видит «Финансы»;
* сводные листы не складывают разные валюты;
* число запросов не растёт с числом строк.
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
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.crm.models import Application, Client, ClientPhoneNumber
from apps.deals.models import Booking, Deal
from apps.finances.models import BeneficiaryAccount, Payment, PaymentType
from apps.realty.models import Building, Discount, Project, Property
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()

SALES = ['CLIENT', 'APPLICATION', 'DEAL', 'BOOKING', 'PROJECT', 'BUILDING', 'PROPERTY']


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ListExportTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.company = Company.objects.create(name='Альфа', code='LEX_A', deal_currency='UZS',
                                              supported_currencies=['UZS', 'USD'])
        self.other = Company.objects.create(name='Бета', code='LEX_B', deal_currency='UZS',
                                            supported_currencies=['UZS'])
        self.department = Department.objects.create(company=self.company, name='Продажи', code='LEX_D')
        self.head = self._employee('lex_head', 'Анна', SALES + ['PAYMENT'])
        self.manager = self._employee('lex_manager', 'Борис', SALES)

        self.project = Project.objects.create(name='Jahon', address='А', company=self.company, price_currency='USD')
        self.second_project = Project.objects.create(name='Navro', address='Б', company=self.company,
                                                     price_currency='USD')
        self.building = Building.objects.create(project=self.project, name='26', floors_count=9)
        self.second_building = Building.objects.create(project=self.second_project, name='1', floors_count=9)
        foreign_project = Project.objects.create(name='Чужой ЖК', address='В', company=self.other)
        self.foreign_building = Building.objects.create(project=foreign_project, name='9', floors_count=9)

        self.client_a = Client.objects.create(full_name='Каримов Азиз', company=self.company, created_by=self.head)
        ClientPhoneNumber.objects.create(client=self.client_a, phone_number='+998901112233', is_primary=True)
        self.client_b = Client.objects.create(full_name='Юсупова Дилноза', company=self.company,
                                              created_by=self.manager)
        self.foreign_client = Client.objects.create(full_name='Чужой Клиент', company=self.other)

        self.ptype = PaymentType.objects.create(name='Первый взнос', company=self.company)
        self.account = BeneficiaryAccount.objects.create(name='Основной счёт', details='-', company=self.company)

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
        response = self.api.get(url, {'export': 'excel', 'lang': 'ru', **params})
        self.assertEqual(response.status_code, 200, getattr(response, 'data', None))
        self.assertIn('spreadsheetml', response['Content-Type'])
        book = load_workbook(io.BytesIO(response.content))
        return {sheet.title: [list(row) for row in sheet.iter_rows(values_only=True)] for sheet in book.worksheets}

    def _unit(self, number, building=None, status='SELECTION', area='40', price='40000', **extra):
        return Property.objects.create(building=building or self.building, property_type=extra.pop('kind', 'APARTMENT'),
                                       unit_number=number, floor=extra.pop('floor', 2), area=Decimal(area),
                                       price=Decimal(price), status=status, **extra)

    def _deal(self, unit, client=None, status='IN_PROGRESS', price='100000000', currency='UZS', author=None,
              company=None, **extra):
        return Deal.objects.create(company=company or self.company, client=client or self.client_a, property=unit,
                                   status=status, currency=currency, contract_price=Decimal(price),
                                   initial_price=Decimal(price), initial_price_per_sqm=Decimal('1'),
                                   created_by=author or self.head, **extra)

    def _payment(self, amount, status, days=0, deal=None, booking=None, currency='UZS', client=None, **extra):
        client = client or (deal.client if deal else booking.client)
        return Payment.objects.create(company=self.company, deal=deal, booking=booking, client=client,
                                      amount=Decimal(amount), currency=currency, payment_type=self.ptype,
                                      beneficiary_account=self.account, method='CASH',
                                      due_date=timezone.localdate() + timedelta(days=days), status=status,
                                      responsible_employee=self.head, **extra)

    def _ids(self, url, **params):
        response = self.api.get(url, params)
        self.assertEqual(response.status_code, 200, response.data)
        rows = response.data['results'] if isinstance(response.data, dict) else response.data
        return {row['id'] for row in rows}

    # ─────────────────────────── сделки ───────────────────────────

    def test_deals_export_follows_filters_and_counts_payments(self):
        mine = self._deal(self._unit('101'), contract_number='A-1', contract_date=timezone.localdate())
        self._payment('30000000', 'PAID', -40, deal=mine, payment_date=timezone.localdate() - timedelta(days=40))
        self._payment('20000000', 'OVERDUE', -10, deal=mine)
        self._payment('50000000', 'PENDING', 20, deal=mine)
        self._payment('5000000', 'CANCELLED', 30, deal=mine)  # отменённый в оплату и остаток не входит
        self._deal(self._unit('102'), status='CANCELLED')
        self._deal(self._unit('1', building=self.foreign_building), client=self.foreign_client, company=self.other)

        sheets = self._excel('/api/deals/', status='IN_PROGRESS',
                             columns='contract_number,client,phone,project,unit,area,contract_price,paid,'
                                     'remaining,overdue,overdue_days')
        rows = sheets['Список']
        self.assertEqual(rows[0], ['№ договора', 'Клиент', 'Телефон', 'Проект', '№ объекта', 'Площадь, м²',
                                   'Стоимость по договору', 'Оплачено', 'Остаток к оплате', 'Просрочено',
                                   'Дней просрочки'])
        self.assertEqual(rows[1:], [['A-1', 'Каримов Азиз', '+998901112233', 'Jahon', '101', 40,
                                     100000000, 30000000, 70000000, 20000000, 10]])

    def test_payment_columns_need_finance_access(self):
        self._deal(self._unit('101'))
        self.api.force_authenticate(self.manager)

        described = self.api.get('/api/deals/', {'export': 'columns'}).data
        keys = [column['key'] for column in described['columns']]
        self.assertIn('contract_price', keys)
        self.assertNotIn('paid', keys)
        # Запрошенный в обход окна столбец тоже не отдаётся
        rows = self._excel('/api/deals/', columns='client,paid,remaining')['Список']
        self.assertEqual(rows[0], ['Клиент'])

    def test_deal_summary_keeps_currencies_apart(self):
        self._deal(self._unit('101'), price='100000000', currency='UZS')
        self._deal(self._unit('102'), price='200000000', currency='UZS', author=self.manager)
        self._deal(self._unit('103'), price='20000', currency='USD')

        summary = self._excel('/api/deals/', summaries='by_project')['По проектам']
        header = summary[0]
        amount = header.index('Сумма договоров')
        by_currency = {row[header.index('Валюта')]: row for row in summary[1:] if row[0] == 'Jahon'}
        self.assertEqual(by_currency['UZS'][amount], 300000000)
        self.assertEqual(by_currency['USD'][amount], 20000)

    def test_new_deal_filters(self):
        overdue = self._deal(self._unit('1'))
        self._payment('10', 'OVERDUE', -3, deal=overdue)
        on_track = self._deal(self._unit('2'))
        self._payment('10', 'PAID', -3, deal=on_track)
        self._payment('10', 'PENDING', 30, deal=on_track)
        paid = self._deal(self._unit('3'), client_signature_date=timezone.localdate())
        self._payment('10', 'PAID', -3, deal=paid)
        no_schedule = self._deal(self._unit('4', building=self.second_building, kind='COMMERCIAL'))
        no_schedule.applied_discounts.add(Discount.objects.create(
            company=self.company, name='Весна', percentage_value=Decimal('5'), start_date=timezone.localdate()))
        old = self._deal(self._unit('5'))
        Deal.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=60))

        def ids(**params):
            return self._ids('/api/deals/', **params)

        self.assertEqual(ids(payment_state='overdue'), {overdue.pk})
        self.assertEqual(ids(payment_state='on_track'), {on_track.pk})
        self.assertEqual(ids(payment_state='paid'), {paid.pk})
        self.assertEqual(ids(payment_state='no_schedule'), {no_schedule.pk, old.pk})
        self.assertEqual(ids(signed='true'), {paid.pk})
        self.assertEqual(ids(has_discount='true'), {no_schedule.pk})
        self.assertEqual(ids(property_type='COMMERCIAL'), {no_schedule.pk})
        self.assertEqual(ids(building_id=self.second_building.pk), {no_schedule.pk})
        before = (timezone.localdate() - timedelta(days=30)).isoformat()
        self.assertEqual(ids(created_at_before=before), {old.pk})
        self.assertNotIn(old.pk, ids(created_at_after=before))

    def test_deals_export_query_count_does_not_grow_with_rows(self):
        def queries(rows):
            Payment.objects.all().delete()
            Deal.objects.all().delete()
            for index in range(rows):
                deal = self._deal(self._unit(f'q{rows}-{index}'))
                self._payment('10', 'OVERDUE', -1, deal=deal)
            with CaptureQueriesContext(connection) as captured:
                self._excel('/api/deals/', columns='id,client,phone,project,unit,paid,remaining,overdue,'
                                                   'next_due,discounts,payment_plan,manager',
                            summaries='by_manager,by_month')
            return len(captured)

        queries(1)  # прогрев: права и справочники кешируются при первом запросе
        self.assertEqual(queries(3), queries(12))

    # ─────────────────────────── брони ────────────────────────────

    def _booking(self, unit, client=None, status='ACTIVE', **extra):
        now = timezone.now()
        dates = {'start_date': now, 'end_date': now + timedelta(days=5)} if status == 'ACTIVE' else {}
        return Booking.objects.create(company=self.company, client=client or self.client_a, property=unit,
                                      status=status, duration_days=5, price=Decimal('40000'), currency='USD',
                                      created_by=self.head, **dates, **extra)

    def test_bookings_export_with_fee_and_queue(self):
        unit = self._unit('201', status='BOOKING')
        active = self._booking(unit, contract_number='Б-7')
        self._payment('1000000', 'PAID', 0, booking=active, payment_date=timezone.localdate())
        queued = self._booking(unit, client=self.client_b, status='PENDING_QUEUE')
        self._booking(self._unit('202'), status='CANCELLED')

        rows = self._excel('/api/bookings/', live='true',
                           columns='id,status,queue,client,unit,fee_amount,fee_status,contract_number')['Список']
        self.assertEqual(rows[0], ['№', 'Статус', 'Место в очереди', 'Клиент', '№ объекта', 'Взнос',
                                   'Взнос: статус', '№ договора'])
        self.assertEqual(sorted(rows[1:], key=lambda row: row[0]), [
            [active.pk, 'Активна', 0, 'Каримов Азиз', '201', 1000000, 'Оплачен', 'Б-7'],
            [queued.pk, 'В очереди', 1, 'Юсупова Дилноза', '201', None, None, None],
        ])

    def test_new_booking_filters(self):
        paid = self._booking(self._unit('1'), contract_number='Б-555')
        self._payment('10', 'PAID', 0, booking=paid)
        overdue = self._booking(self._unit('2'), client=self.client_b)
        self._payment('10', 'OVERDUE', -2, booking=overdue)
        free = self._booking(self._unit('3', building=self.second_building))
        converted_unit = self._unit('4')
        converted = self._booking(converted_unit, status='CONVERTED', deal=self._deal(converted_unit))

        def ids(**params):
            return self._ids('/api/bookings/', **params)

        self.assertEqual(ids(fee_state='paid'), {paid.pk})
        self.assertEqual(ids(fee_state='overdue'), {overdue.pk})
        self.assertEqual(ids(fee_state='unpaid'), {overdue.pk})
        self.assertEqual(ids(fee_state='none'), {free.pk, converted.pk})
        self.assertEqual(ids(search='Юсупова'), {overdue.pk})
        self.assertEqual(ids(search='901112233'), {paid.pk, free.pk, converted.pk})
        self.assertEqual(ids(search='Б-555'), {paid.pk})
        self.assertEqual(ids(has_contract='true'), {paid.pk})
        self.assertEqual(ids(has_deal='true'), {converted.pk})
        self.assertEqual(ids(project_id=self.second_project.pk), {free.pk})

    def test_bookings_export_query_count_does_not_grow_with_rows(self):
        def queries(rows):
            Payment.objects.all().delete()
            Booking.objects.all().delete()
            for index in range(rows):
                booking = self._booking(self._unit(f'b{rows}-{index}'))
                self._payment('10', 'PENDING', 1, booking=booking)
            with CaptureQueriesContext(connection) as captured:
                self._excel('/api/bookings/', columns='id,status,queue,client,phone,project,unit,fee_status,'
                                                      'projected_start,manager',
                            summaries='by_manager,by_project')
            return len(captured)

        queries(1)
        self.assertEqual(queries(3), queries(12))

    # ─────────────────────────── платежи ──────────────────────────

    def test_payments_export_follows_filters_and_names_the_booking_fee(self):
        deal = self._deal(self._unit('301'), contract_number='A-3')
        self._payment('100', 'PAID', -5, deal=deal)
        late = self._payment('200', 'OVERDUE', -4, deal=deal)
        booking = self._booking(self._unit('302', building=self.second_building))
        fee = self._payment('50', 'OVERDUE', -1, booking=booking)

        rows = self._excel('/api/finances/payments/', status='OVERDUE', ordering='due_date',
                           columns='id,client,contract_number,kind,project,amount,status,overdue_days')['Список']
        self.assertEqual(rows[0], ['№', 'Клиент', '№ договора', 'Назначение', 'Проект', 'Сумма', 'Статус',
                                   'Дней просрочки'])
        self.assertEqual(rows[1:], [
            [late.pk, 'Каримов Азиз', 'A-3', 'По договору', 'Jahon', 200, 'Просрочен', 4],
            [fee.pk, 'Каримов Азиз', None, 'Взнос по брони', 'Navro', 50, 'Просрочен', 1],
        ])

    def test_payments_summary_by_month_splits_currencies(self):
        deal = self._deal(self._unit('301'))
        self._payment('100', 'PAID', 0, deal=deal)
        self._payment('7', 'PENDING', 0, deal=deal, currency='USD')

        summary = self._excel('/api/finances/payments/', summaries='by_month')['По месяцам оплаты']
        header = summary[0]
        currencies = sorted(row[header.index('Валюта')] for row in summary[1:] if row[0] != 'Итого')
        self.assertEqual(currencies, ['USD', 'UZS'])

    def test_payments_export_needs_finance_access(self):
        self.api.force_authenticate(self.manager)
        response = self.api.get('/api/finances/payments/', {'export': 'excel'})
        self.assertEqual(response.status_code, 403)

    # ─────────────────────────── клиенты ──────────────────────────

    def test_clients_export_counts_leads_and_deals_without_passport(self):
        Application.objects.create(client=self.client_a, company=self.company, source='CALL', created_by=self.head)
        Application.objects.create(client=self.client_a, company=self.company, source='CALL', created_by=self.head,
                                   is_deleted=True)
        self._deal(self._unit('401'))
        self.client_a.passport_series, self.client_a.passport_number = 'AA', '1234567'
        self.client_a.save()

        described = self.api.get('/api/clients/', {'export': 'columns'}).data
        self.assertFalse([column for column in described['columns'] if 'passport' in column['key']])

        rows = self._excel('/api/clients/', search='Каримов',
                           columns='full_name,phone,applications,deals,manager')['Список']
        self.assertEqual(rows, [['Клиент', 'Телефон', 'Заявок', 'Сделок', 'Менеджер'],
                                ['Каримов Азиз', '+998901112233', 1, 1, 'Анна']])

    def test_clients_export_query_count_does_not_grow_with_rows(self):
        def queries(rows):
            Client.objects.filter(company=self.company).exclude(pk__in=[self.client_a.pk, self.client_b.pk]).delete()
            for index in range(rows):
                client = Client.objects.create(full_name=f'Клиент {index}', company=self.company, created_by=self.head)
                ClientPhoneNumber.objects.create(client=client, phone_number=f'+99890000{index:04d}')
            with CaptureQueriesContext(connection) as captured:
                self._excel('/api/clients/', columns='full_name,phone,phones,applications,deals,bookings,manager',
                            summaries='by_manager,by_month')
            return len(captured)

        queries(1)
        self.assertEqual(queries(3), queries(12))

    # ─────────────────────────── объекты дома ─────────────────────

    def test_building_units_export_uses_page_filters(self):
        self._unit('11', floor=3, area='50', price='60000')
        self._unit('12', floor=4, status='SOLD')
        self._unit('C1', kind='COMMERCIAL', floor=1)
        url = f'/api/projects/{self.project.pk}/buildings/{self.building.pk}/properties/'

        rows = self._excel(url, property_type='APARTMENT', status='SELECTION',
                           columns='unit_number,floor,area,status,price,currency,price_m2')['Список']
        self.assertEqual(rows, [['№ объекта', 'Этаж', 'Площадь, м²', 'Статус', 'Цена', 'Валюта', 'Цена за м²'],
                                ['11', 3, 50, 'В продаже', 60000, 'USD', 1200]])

        summary = self._excel(url, summaries='by_status')['По статусам']
        self.assertEqual(summary[0][:3], ['Статус', 'Валюта', 'Всего'])
        self.assertEqual({row[0]: row[2] for row in summary[1:]}, {'В продаже': 2, 'Продано': 1, 'Итого': 3})

    def test_building_units_of_another_company_are_not_exported(self):
        self._unit('9', building=self.foreign_building)
        url = f'/api/projects/{self.foreign_building.project_id}/buildings/{self.foreign_building.pk}/properties/'
        rows = self._excel(url, columns='unit_number')['Список']
        self.assertEqual(rows, [['№ объекта']])
