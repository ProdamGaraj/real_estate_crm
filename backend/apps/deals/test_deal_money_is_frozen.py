"""
Деньги сделки: в какой валюте и почему сумма больше не меняется.

Три правила заказчика:

* сделка и все её платежи ведутся в валюте, выбранной у ЖК. Валюту
  выбирают в карточке проекта из тех, что поддерживает компания;
* курс берётся только из настроек компании («Настройки → Финансы →
  Валюты»). При источнике «Ручной курс» система не обращается к ЦБ вовсе.
  Курс вообще нужен лишь тогда, когда цена брони зафиксирована в другой
  валюте, чем ведётся сделка;
* сумма, с которой объект ушёл в сделку, замораживается до конца сделки
  или её расторжения. Ни новый курс, ни новая цена в прайсе её не трогают.
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Client
from apps.deals.models import Booking, Deal
from apps.finances.models import ExchangeRate
from apps.realty.models import Building, Project, Property
from permissions.models import Company, UserProfile

User = get_user_model()


@override_settings(
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
)
class ProjectInDollarsBase(TestCase):
    """ЖК с прайсом в долларах; у компании валюта сделок — сум."""

    def setUp(self):
        self.company = Company.objects.create(
            name='Джахон Бозор', code='MONEY', deal_currency='UZS',
            rate_source=Company.RateSource.MANUAL)
        self.user = User.objects.create_superuser('money-admin', 'm@e.com', 'pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.company = self.company
        profile.is_system_admin = True
        profile.save()
        # Профиль на объекте пользователя кэшируется: без перечитывания
        # представление увидит профиль без компании
        self.user = User.objects.get(pk=self.user.pk)
        self.api = APIClient()
        self.api.force_authenticate(self.user)

        # Курс из настроек компании — тот, что администратор вводит
        # в «Настройки → Финансы → Валюты»
        self.manual_rate(Decimal('12000'))
        # Курс ЦБ на ту же дату другой: при ручном источнике он не должен
        # участвовать в расчётах вообще
        ExchangeRate.objects.create(
            currency='USD', date=timezone.localdate(), rate=Decimal('12231.428826'),
            source=ExchangeRate.Source.CBU, company=None)

        self.project = Project.objects.create(
            name='Джахон Бозор', address='Андижан', company=self.company,
            price_currency='USD')
        building = Building.objects.create(project=self.project, name='Б', floors_count=3)
        self.prop = Property.objects.create(
            building=building, property_type='COMMERCIAL', unit_number='Б-1,36',
            floor=1, area=Decimal('30.00'), price=Decimal('30000'))
        self.client_obj = Client.objects.create(
            full_name='Клиент', company=self.company,
            passport_series='AA', passport_number='1234567',
            passport_issued_by='ИИБ', passport_issued_date=timezone.localdate(),
            pinfl='12345678901234')

    def manual_rate(self, value, on_date=None):
        ExchangeRate.objects.update_or_create(
            currency='USD', date=on_date or timezone.localdate(),
            source=ExchangeRate.Source.MANUAL, company=self.company,
            defaults={'rate': value})

    def post_deal(self, **extra):
        payload = {'client': self.client_obj.id, 'property': self.prop.id}
        payload.update(extra)
        return self.api.post('/api/deals/', payload, format='json')

    def create_deal(self, **extra):
        response = self.post_deal(**extra)
        self.assertIn(response.status_code, (200, 201), response.data)
        return Deal.objects.get(pk=response.data['id'])


class DealTakesTheProjectCurrencyTests(ProjectInDollarsBase):
    """
    Валюту сделки задаёт ЖК, а не компания.

    Пока валюта бралась из настройки компании, цена из прайса проходила
    через курс: прайс в долларах, сделки в сумах — и сумма договора
    зависела от того, в какой день сделку оформили.
    """

    def test_deal_is_kept_in_the_currency_chosen_for_the_project(self):
        deal = self.create_deal()

        self.assertEqual(deal.currency, 'USD')
        # Цена перенесена из прайса как есть: пересчитывать нечего
        self.assertEqual(deal.initial_price, Decimal('30000.00'))
        self.assertEqual(deal.initial_price_per_sqm, Decimal('1000.00'))
        self.assertEqual(deal.catalog_rate, Decimal('1'))

    def test_no_rate_is_consulted_at_all(self):
        # Ни ручного курса, ни курса ЦБ в базе нет — сделка всё равно
        # оформляется, потому что пересчитывать нечего
        ExchangeRate.objects.all().delete()

        deal = self.create_deal()

        self.assertEqual(deal.initial_price, Decimal('30000.00'))

    def test_project_in_sums_gives_a_deal_in_sums(self):
        self.project.price_currency = 'UZS'
        self.project.save(update_fields=['price_currency'])
        self.prop.price = Decimal('360000000')
        self.prop.save(update_fields=['price'])

        deal = self.create_deal()

        self.assertEqual(deal.currency, 'UZS')
        self.assertEqual(deal.initial_price, Decimal('360000000.00'))

    def test_project_without_a_currency_falls_back_to_the_company(self):
        self.project.price_currency = ''
        self.project.save(update_fields=['price_currency'])

        deal = self.create_deal()

        self.assertEqual(deal.currency, self.company.deal_currency)


class RateComesFromSettingsTests(ProjectInDollarsBase):
    """
    Единственный оставшийся пересчёт — цена брони в другой валюте.

    Бронь фиксирует цену на момент брони вместе с валютой. Если после
    этого у ЖК сменили валюту, цену брони надо привести к валюте сделки,
    и курс для этого берётся только из настроек компании.
    """

    def deal_from_booking(self):
        booking = Booking.objects.create(
            company=self.company, client=self.client_obj, property=self.prop,
            duration_days=5, start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=5),
            price=Decimal('30000'), currency='USD',
            status=Booking.BookingStatus.ACTIVE, created_by=self.user)
        # ЖК перевели в сумы уже после того, как бронь зафиксировала цену
        self.project.price_currency = 'UZS'
        self.project.save(update_fields=['price_currency'])
        return self.post_deal(booking=booking.id)

    def test_manual_rate_is_used_and_the_central_bank_is_ignored(self):
        response = self.deal_from_booking()
        self.assertIn(response.status_code, (200, 201), response.data)
        deal = Deal.objects.get(pk=response.data['id'])

        # 30 000 $ по курсу из настроек — ровно столько, сколько
        # написано в бумажном договоре
        self.assertEqual(deal.currency, 'UZS')
        self.assertEqual(deal.initial_price, Decimal('360000000.00'))
        self.assertEqual(deal.catalog_rate, Decimal('12000'))
        # По курсу ЦБ вышло бы 366 942 864,78 — его здесь нет
        self.assertNotEqual(deal.initial_price, Decimal('366942864.78'))

    def test_no_manual_rate_entered_gives_a_readable_refusal(self):
        ExchangeRate.objects.filter(source=ExchangeRate.Source.MANUAL).delete()

        response = self.deal_from_booking()

        self.assertEqual(response.status_code, 400)
        self.assertIn('Введите курс в настройках', str(response.data))


class DealMoneyIsFrozenTests(ProjectInDollarsBase):
    """
    Сумма, с которой объект ушёл в сделку, замораживается.

    Договор заключён на свою сумму в своей валюте: ни курс, ни прайс, ни
    смена валюты ЖК не вправе её тронуть, пока сделка не завершится или
    не будет расторгнута.
    """

    def setUp(self):
        super().setUp()
        self.deal = self.create_deal()
        self.deal.contract_price = Decimal('30000.00')
        self.deal.save(update_fields=['contract_price'])

    def money(self):
        self.deal.refresh_from_db()
        return (self.deal.initial_price, self.deal.initial_price_per_sqm,
                self.deal.contract_price, self.deal.currency)

    def test_new_rate_in_settings_does_not_move_the_deal(self):
        before = self.money()

        self.manual_rate(Decimal('13500'))

        self.assertEqual(self.money(), before)

    def test_new_central_bank_rate_does_not_move_the_deal(self):
        before = self.money()

        ExchangeRate.objects.update_or_create(
            currency='USD', date=timezone.localdate(), company=None,
            defaults={'rate': Decimal('15000'), 'source': ExchangeRate.Source.CBU})

        self.assertEqual(self.money(), before)

    def test_new_price_list_does_not_move_the_deal(self):
        from apps.realty.services import apply_pending_price, set_pending_price

        before = self.money()

        set_pending_price(self.prop, Decimal('45000'), self.user)
        apply_pending_price(self.prop, self.user)

        self.prop.refresh_from_db()
        self.assertEqual(self.prop.price, Decimal('45000'))
        self.assertEqual(self.money(), before)

    def test_changing_the_project_currency_does_not_move_the_deal(self):
        # Валюту ЖК сменили уже после оформления: договор остаётся
        # в своей валюте и на свою сумму
        before = self.money()

        self.project.price_currency = 'UZS'
        self.project.save(update_fields=['price_currency'])

        self.assertEqual(self.money(), before)

    def test_switching_the_rate_source_does_not_move_the_deal(self):
        before = self.money()

        self.company.rate_source = Company.RateSource.CBU
        self.company.save(update_fields=['rate_source'])

        self.assertEqual(self.money(), before)

    def test_payments_keep_the_deal_currency(self):
        from apps.finances.models import BeneficiaryAccount, Payment

        account = BeneficiaryAccount.objects.create(
            name='Счёт', details='-', company=self.company)
        payment = Payment.objects.create(
            deal=self.deal, client=self.client_obj, company=self.company,
            amount=Decimal('9000'), currency=self.deal.currency,
            due_date=timezone.localdate(), method=Payment.PaymentMethod.CASHLESS,
            beneficiary_account=account)

        self.manual_rate(Decimal('13500'))
        payment.refresh_from_db()

        # Платёж остался в валюте ЖК и той же суммой
        self.assertEqual(payment.amount, Decimal('9000'))
        self.assertEqual(payment.currency, 'USD')
