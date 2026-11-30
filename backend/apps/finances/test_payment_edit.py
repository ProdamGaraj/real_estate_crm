"""
Правка проведённого платежа: фактическая дата, вид оплаты и журнал.

Бухгалтер жаловался, что внести поступивший платёж нечем: «Отметить
оплаченным» всегда ставило текущий день, и деньги, пришедшие 25-го,
попадали в систему 30-м числом. Исправить дату можно было только через
отмену и повторную отметку — снова сегодняшнюю. При этом правка даты
уже проведённого платежа вообще не попадала в журнал.

Сумма платежа здесь не меняется намеренно: график обязан сходиться со
стоимостью договора, поэтому сумма правится только в графике сделки,
где проверка сходимости и выполняется.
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

from .models import BeneficiaryAccount, Payment, PaymentLog, PaymentType

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PaymentEditTests(TestCase):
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

        project = Project.objects.create(name='ЖК', address='А', company=self.company)
        building = Building.objects.create(project=project, name='1', floors_count=9)
        unit = Property.objects.create(building=building, property_type='APARTMENT',
                                       unit_number='1', floor=1, area=Decimal('40'),
                                       price=Decimal('240000000'),
                                       status=Property.PropertyStatus.IN_DEAL)
        self.client_a = Client.objects.create(full_name='Кодиров Кобилжон', company=self.company)
        self.deal = Deal.objects.create(
            company=self.company, client=self.client_a, property=unit,
            status=Deal.DealStatus.IN_PROGRESS, created_by=self.user, currency='UZS',
            initial_price=Decimal('240000000'), initial_price_per_sqm=Decimal('1'),
            contract_price=Decimal('240000000'), contract_date=self.today,
        )
        self.payment_type = PaymentType.objects.create(name='Взнос', company=self.company)
        self.account = BeneficiaryAccount.objects.create(name='Счёт', details='-',
                                                         company=self.company)
        self.payment = Payment.objects.create(
            company=self.company, client=self.client_a, deal=self.deal,
            amount=Decimal('12000000'), currency='UZS', payment_type=self.payment_type,
            beneficiary_account=self.account, method=Payment.PaymentMethod.CASHLESS,
            due_date=self.today - timedelta(days=5), status=Payment.PaymentStatus.OVERDUE,
            responsible_employee=self.user,
        )

    def patch(self, payload):
        return self.api.patch(f'/api/finances/payments/{self.payment.pk}/', payload,
                              format='json')

    def logs(self):
        return list(PaymentLog.objects.filter(payment=self.payment)
                    .values_list('action', flat=True))

    def test_payment_can_be_accepted_with_the_real_date(self):
        """Деньги пришли 25-го — в системе должно стоять 25-е, а не «сегодня»."""
        received = self.today - timedelta(days=5)
        response = self.patch({'payment_date': received.isoformat()})
        self.assertEqual(response.status_code, 200, response.data)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.payment_date, received)
        self.assertEqual(self.payment.status, Payment.PaymentStatus.PAID)
        self.assertTrue(any('отмечен как оплаченный' in action for action in self.logs()))

    def test_fixing_the_date_of_a_paid_payment_is_logged(self):
        self.patch({'payment_date': self.today.isoformat()})
        received = self.today - timedelta(days=3)

        response = self.patch({'payment_date': received.isoformat()})
        self.assertEqual(response.status_code, 200, response.data)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.payment_date, received)
        self.assertEqual(self.payment.status, Payment.PaymentStatus.PAID)
        self.assertTrue(
            any('Дата фактической оплаты изменена' in action for action in self.logs()),
            self.logs(),
        )

    def test_future_payment_date_is_rejected(self):
        response = self.patch({'payment_date': (self.today + timedelta(days=1)).isoformat()})
        self.assertEqual(response.status_code, 400, response.data)
        self.payment.refresh_from_db()
        self.assertIsNone(self.payment.payment_date)

    def test_method_change_is_logged(self):
        response = self.patch({'method': Payment.PaymentMethod.CASH})
        self.assertEqual(response.status_code, 200, response.data)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.method, Payment.PaymentMethod.CASH)
        self.assertTrue(any('Вид платежа' in action for action in self.logs()), self.logs())

    def test_cancelling_the_payment_restores_the_unpaid_status(self):
        self.patch({'payment_date': self.today.isoformat()})
        response = self.patch({'payment_date': None})
        self.assertEqual(response.status_code, 200, response.data)
        self.payment.refresh_from_db()
        self.assertIsNone(self.payment.payment_date)
        # Срок прошёл — платёж снова просрочен, а не «К оплате»
        self.assertEqual(self.payment.status, Payment.PaymentStatus.OVERDUE)
        self.assertTrue(any('Оплата отменена' in action for action in self.logs()))

    def test_amount_of_a_paid_payment_is_still_protected(self):
        """
        Сумма правится только в графике: там проверяется сходимость с
        договором. Разрешить её здесь — значит разойтись со стоимостью
        договора в обход всех проверок.
        """
        self.patch({'payment_date': self.today.isoformat()})
        response = self.patch({'amount': '13000000'})
        self.assertEqual(response.status_code, 400, response.data)
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.amount, Decimal('12000000'))
