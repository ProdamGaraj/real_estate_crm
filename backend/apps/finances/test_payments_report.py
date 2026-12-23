"""
Отчёт «Платежи» (Отчёты → Платежи): список платежей с выбором даты.

Заказчик: «тупо список платежей, оплаченных и нет, с выбором типа даты —
по дате оплаты, по дате создания». Список берёт тот же адрес, что и
«Финансы», поэтому здесь проверяются только новые отборы и поля:

* день создания считается по Ташкенту, а не по UTC;
* «оплаченные» — проведённые, «неоплаченные» — к оплате и просроченные;
* в строке есть дата оплаты и время создания, по ним сортируется;
* итоги и Excel берут те же отборы.
"""

import io
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.crm.models import Client
from apps.finances.models import BeneficiaryAccount, Payment
from permissions.models import Company, Department, Permission, Role

User = get_user_model()
URL = '/api/finances/payments/'


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PaymentsReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.company = Company.objects.create(name='Альфа', code='PRP_A', deal_currency='UZS',
                                             supported_currencies=['UZS'])
        department = Department.objects.create(company=cls.company, name='Продажи', code='PRP_D')
        role = Role.objects.create(name='Финансы', code='PRP_FIN')
        role.permissions.set(Permission.objects.filter(resource='PAYMENT', scope='COMPANY'))
        user = User.objects.create_user('prp_fin', password='pass-for-tests')
        user.profile.company, user.profile.department = cls.company, department
        user.profile.save()
        user.profile.roles.set([role])
        cls.user = User.objects.get(pk=user.pk)
        cls.client_ = Client.objects.create(full_name='Клиент', company=cls.company, created_by=cls.user)
        account = BeneficiaryAccount.objects.create(name="Счёт", company=cls.company)

        def payment(name, amount, status, created, paid_on=None, due=date(2026, 12, 25)):
            row = Payment.objects.create(client=cls.client_, amount=Decimal(amount), status=status,
                                         payment_date=paid_on, due_date=due, company=cls.company,
                                         created_by=cls.user, currency="UZS", method="CASH",
                                         beneficiary_account=account)
            Payment.objects.filter(pk=row.pk).update(created_at=created)
            setattr(cls, name, row)

        utc = dt_timezone.utc
        # 20.12 в 20:30 UTC — это уже 21.12, 01:30 по Ташкенту
        payment('late_night', '100.00', 'PAID', datetime(2026, 12, 20, 20, 30, tzinfo=utc), date(2026, 12, 21))
        payment('paid_early', '200.00', 'PAID', datetime(2026, 12, 1, 6, 0, tzinfo=utc), date(2026, 12, 2))
        payment('pending', '300.00', 'PENDING', datetime(2026, 12, 10, 6, 0, tzinfo=utc))
        payment('overdue', '400.00', 'OVERDUE', datetime(2026, 11, 5, 6, 0, tzinfo=utc), due=date(2026, 11, 30))
        payment('cancelled', '500.00', 'CANCELLED', datetime(2026, 12, 10, 7, 0, tzinfo=utc))

    def setUp(self):
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def ids(self, **params):
        response = self.api.get(URL, {'page': 1, 'page_size': 100, **params})
        self.assertEqual(response.status_code, 200, response.data)
        return [row['id'] for row in response.data['results']]

    def test_creation_day_is_local(self):
        self.assertIn(self.late_night.id, self.ids(created_at_after='2026-12-21', created_at_before='2026-12-21'))
        self.assertNotIn(self.late_night.id, self.ids(created_at_before='2026-12-20'))

    def test_paid_and_unpaid(self):
        self.assertCountEqual(self.ids(paid='paid'), [self.late_night.id, self.paid_early.id])
        self.assertCountEqual(self.ids(paid='unpaid'), [self.pending.id, self.overdue.id])
        self.assertEqual(len(self.ids()), 5)

    def test_period_by_payment_date(self):
        self.assertEqual(self.ids(payment_date_after='2026-12-15', payment_date_before='2026-12-31'),
                         [self.late_night.id])

    def test_row_has_payment_and_creation_dates_and_sorts_by_them(self):
        response = self.api.get(URL, {'page': 1, 'page_size': 100, 'ordering': 'created_at'})
        rows = response.data['results']
        self.assertEqual([row['id'] for row in rows][0], self.overdue.id)
        row = next(row for row in rows if row['id'] == self.late_night.id)
        self.assertEqual(row['payment_date'], '2026-12-21')
        self.assertTrue(row['created_at'].startswith('2026-12-21T01:30'), row['created_at'])
        self.assertIsNone(next(r for r in rows if r['id'] == self.pending.id)['payment_date'])

        by_payment = self.ids(ordering='-payment_date', paid='paid')
        self.assertEqual(by_payment, [self.late_night.id, self.paid_early.id])

    def test_totals_follow_the_same_filters(self):
        response = self.api.get(URL + 'totals/', {'paid': 'unpaid', 'created_at_after': '2026-12-01'})

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['by_currency'][0]['count'], 1)
        self.assertEqual(Decimal(str(response.data['by_currency'][0]['total_sum'])), Decimal('300'))

    def test_excel_has_payment_and_creation_dates(self):
        response = self.api.get(URL, {'export': 'excel', 'lang': 'ru', 'paid': 'paid'})

        self.assertEqual(response.status_code, 200)
        sheet = load_workbook(io.BytesIO(response.content)).worksheets[0]
        header = [cell.value for cell in next(sheet.iter_rows(max_row=1))]
        self.assertIn('Дата оплаты', header)
        self.assertIn('Создан', header)
        self.assertEqual(sheet.max_row, 3)

    def test_unknown_paid_value_is_rejected(self):
        response = self.api.get(URL, {'page': 1, 'paid': 'maybe'})

        self.assertEqual(response.status_code, 400)
