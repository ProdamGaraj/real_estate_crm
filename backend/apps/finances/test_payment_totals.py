"""
Итоги под отфильтрованным списком платежей.

Заказчик: «В разделе "Финансы" 774 платежа, но общая сумма не отображается».
Под списком должны стоять план, оплачено и остаток по тем же фильтрам, что
и у самого списка, — иначе суммы считают на калькуляторе.
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Client
from apps.deals.models import Deal
from apps.realty.models import Building, Project, Property
from permissions.models import Company

from .models import BeneficiaryAccount, Payment, PaymentType

User = get_user_model()

TOTALS_URL = '/api/finances/payments/totals/'


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PaymentTotalsTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.company = Company.objects.create(name='Андижан', code='AND', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.user = User.objects.create_user('accountant', password='pass-for-tests',
                                             first_name='Голибжон', last_name='Юсупов')
        self.user.profile.is_system_admin = True
        self.user.profile.company = self.company
        self.user.profile.save()
        self.api = APIClient()
        self.api.force_authenticate(User.objects.get(pk=self.user.pk))

        self.project = Project.objects.create(name='ЖК', address='А', company=self.company)
        self.building = Building.objects.create(project=self.project, name='1', floors_count=9)
        self.client_a = Client.objects.create(full_name='Кодиров Кобилжон', company=self.company)
        self.payment_type = PaymentType.objects.create(name='Взнос', company=self.company)
        self.account = BeneficiaryAccount.objects.create(name='Счёт', details='-',
                                                         company=self.company)
        self.units = 0
        self.deal = self.make_deal()

    def make_deal(self, status=Deal.DealStatus.IN_PROGRESS, price=Decimal('240000000')):
        self.units += 1
        unit = Property.objects.create(building=self.building, property_type='APARTMENT',
                                       unit_number=str(self.units), floor=1,
                                       area=Decimal('40'), price=price,
                                       status=Property.PropertyStatus.IN_DEAL)
        return Deal.objects.create(company=self.company, client=self.client_a, property=unit,
                                   status=status, created_by=self.user, currency='UZS',
                                   initial_price=price, initial_price_per_sqm=Decimal('1'),
                                   contract_price=price, contract_date=self.today)

    def payment(self, amount, status, deal=None, due_date=None, payment_date=None,
                currency='UZS'):
        return Payment.objects.create(
            company=self.company, client=self.client_a, deal=deal or self.deal,
            amount=Decimal(amount), currency=currency, payment_type=self.payment_type,
            beneficiary_account=self.account, method='CASHLESS',
            due_date=due_date or self.today, status=status, payment_date=payment_date,
            responsible_employee=self.user,
        )

    def totals(self, **params):
        response = self.api.get(TOTALS_URL, params)
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def uzs(self, data):
        rows = [row for row in data['by_currency'] if row['currency'] == 'UZS']
        self.assertEqual(len(rows), 1, data['by_currency'])
        return rows[0]

    def test_totals_split_plan_paid_and_remaining(self):
        self.payment('12000000', Payment.PaymentStatus.PAID, payment_date=self.today)
        self.payment('100000000', Payment.PaymentStatus.PENDING,
                     due_date=self.today + timedelta(days=30))
        self.payment('28000000', Payment.PaymentStatus.OVERDUE,
                     due_date=self.today - timedelta(days=10))

        row = self.uzs(self.totals())
        self.assertEqual(row['count'], 3)
        self.assertEqual(Decimal(str(row['total_sum'])), Decimal('140000000'))
        self.assertEqual(Decimal(str(row['paid_sum'])), Decimal('12000000'))
        self.assertEqual(Decimal(str(row['remaining_sum'])), Decimal('128000000'))
        self.assertEqual(Decimal(str(row['overdue_sum'])), Decimal('28000000'))

    def test_cancelled_and_returned_are_not_counted_as_remaining(self):
        """Остаток расторгнутого договора — не долг клиента."""
        self.payment('50000000', Payment.PaymentStatus.CANCELLED)
        self.payment('10000000', Payment.PaymentStatus.RETURNED)
        self.payment('5000000', Payment.PaymentStatus.TO_BE_RETURNED)

        row = self.uzs(self.totals())
        self.assertEqual(Decimal(str(row['remaining_sum'])), Decimal(0))
        self.assertEqual(Decimal(str(row['overdue_sum'])), Decimal(0))
        # В плане строки видны: по фильтру их и отбирают
        self.assertEqual(Decimal(str(row['total_sum'])), Decimal('65000000'))

    def test_totals_follow_the_same_filters_as_the_list(self):
        self.payment('12000000', Payment.PaymentStatus.PAID, payment_date=self.today)
        self.payment('28000000', Payment.PaymentStatus.OVERDUE,
                     due_date=self.today - timedelta(days=10))

        row = self.uzs(self.totals(status='OVERDUE'))
        self.assertEqual(row['count'], 1)
        self.assertEqual(Decimal(str(row['total_sum'])), Decimal('28000000'))
        self.assertEqual(Decimal(str(row['paid_sum'])), Decimal(0))

    def test_filter_by_deal_limits_the_totals(self):
        other = self.make_deal()
        self.payment('12000000', Payment.PaymentStatus.PAID, payment_date=self.today)
        self.payment('99000000', Payment.PaymentStatus.PENDING, deal=other)

        row = self.uzs(self.totals(deal_id=self.deal.id))
        self.assertEqual(row['count'], 1)
        self.assertEqual(Decimal(str(row['total_sum'])), Decimal('12000000'))

    def test_currencies_are_not_mixed_in_one_number(self):
        self.company.supported_currencies = ['UZS', 'USD']
        self.company.save()
        self.payment('12000000', Payment.PaymentStatus.PAID, payment_date=self.today)
        self.payment('1000', Payment.PaymentStatus.PENDING, currency='USD')

        data = self.totals()
        self.assertEqual({row['currency'] for row in data['by_currency']}, {'USD', 'UZS'})
        self.assertEqual(Decimal(str(self.uzs(data)['total_sum'])), Decimal('12000000'))
        # Курса доллара в тестовой базе нет: сумма в итог не вошла, а валюта
        # названа — иначе под списком стояло бы заниженное число без объяснения
        self.assertIn('USD', data['in_base']['missing_rates'])

    def test_empty_selection_returns_zero_instead_of_an_error(self):
        data = self.totals(status='PAID')
        self.assertEqual(data['by_currency'], [])
        self.assertEqual(data['in_base']['count'], 0)
        self.assertEqual(Decimal(str(data['in_base']['total_sum'])), Decimal(0))

    def test_totals_in_company_deal_currency(self):
        self.payment('12000000', Payment.PaymentStatus.PAID, payment_date=self.today)
        self.payment('28000000', Payment.PaymentStatus.OVERDUE,
                     due_date=self.today - timedelta(days=10))

        in_base = self.totals()['in_base']
        self.assertEqual(in_base['currency'], 'UZS')
        self.assertEqual(in_base['count'], 2)
        self.assertEqual(Decimal(str(in_base['total_sum'])), Decimal('40000000'))
        self.assertEqual(Decimal(str(in_base['overdue_sum'])), Decimal('28000000'))
