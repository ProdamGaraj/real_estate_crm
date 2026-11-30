"""
Деньги сделки: в какой валюте, по какому курсу и почему не меняются.

Правила заказчика:

* у ЖК две валюты. «Валюта прайса» — в ней заливают цены объектов
  (у заказчика доллары), «Валюта сделок» — в ней оформляются договоры
  с клиентами (сумы). Обе выбираются из валют, которые поддерживает
  компания;
* курс берётся только из настроек компании («Настройки → Финансы →
  Валюты»). При источнике «Ручной курс» система к ЦБ не обращается вовсе;
* цена переводится в валюту сделок один раз — при оформлении. Дальше
  сумма договора заморожена до конца сделки или её расторжения: ни новый
  курс, ни новый прайс её не трогают.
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
class JahonBozorBase(TestCase):
    """Прайс ЖК в долларах, договоры по нему — в сумах по курсу 12 000."""

    def setUp(self):
        self.company = Company.objects.create(
            name='Джахон Бозор', code='MONEY', deal_currency='UZS',
            supported_currencies=['UZS', 'USD'],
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

        # Курс из настроек компании — тот, что вводит администратор
        # в «Настройки → Финансы → Валюты»
        self.manual_rate(Decimal('12000'))
        # Курс ЦБ на ту же дату другой: при ручном источнике он не должен
        # участвовать в расчётах вообще
        ExchangeRate.objects.create(
            currency='USD', date=timezone.localdate(), rate=Decimal('12231.428826'),
            source=ExchangeRate.Source.CBU, company=None)

        self.project = Project.objects.create(
            name='Андижон Джахон бозори', address='Андижан', company=self.company,
            price_currency='USD', deal_currency='UZS')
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


class ProjectDealCurrencyTests(JahonBozorBase):
    """
    Валюту договора задаёт ЖК, отдельно от валюты прайса.

    Пока валюта договора бралась только из настройки компании, развести
    «прайс в долларах» и «договоры в сумах» на уровне ЖК было нечем.
    """

    def test_price_in_dollars_becomes_a_contract_in_sums(self):
        deal = self.create_deal()

        self.assertEqual(deal.currency, 'UZS')
        # 30 000 $ по курсу из настроек — ровно столько, сколько
        # написано в бумажном договоре
        self.assertEqual(deal.initial_price, Decimal('360000000.00'))
        self.assertEqual(deal.initial_price_per_sqm, Decimal('12000000.00'))
        # Исходная цена и курс сохранены — расчёт можно проверить
        self.assertEqual(deal.catalog_price, Decimal('30000.00'))
        self.assertEqual(deal.catalog_currency, 'USD')
        self.assertEqual(deal.catalog_rate, Decimal('12000'))

    def test_central_bank_rate_is_ignored_with_manual_source(self):
        deal = self.create_deal()

        # По курсу ЦБ вышло бы 366 942 864,78 — его здесь нет
        self.assertNotEqual(deal.initial_price, Decimal('366942864.78'))

    def test_log_shows_the_rate_that_was_used(self):
        deal = self.create_deal()

        self.assertTrue(deal.logs.filter(action__contains='30000.00 USD').exists())
        self.assertTrue(deal.logs.filter(action__contains='12000').exists())

    def test_same_currency_on_both_settings_needs_no_rate(self):
        self.project.price_currency = 'UZS'
        self.project.save(update_fields=['price_currency'])
        self.prop.price = Decimal('360000000')
        self.prop.save(update_fields=['price'])
        ExchangeRate.objects.all().delete()

        deal = self.create_deal()

        self.assertEqual(deal.currency, 'UZS')
        self.assertEqual(deal.initial_price, Decimal('360000000.00'))

    def test_empty_setting_falls_back_to_the_company(self):
        self.project.deal_currency = ''
        self.project.save(update_fields=['deal_currency'])

        deal = self.create_deal()

        self.assertEqual(deal.currency, self.company.deal_currency)

    def test_no_manual_rate_entered_gives_a_readable_refusal(self):
        ExchangeRate.objects.filter(source=ExchangeRate.Source.MANUAL).delete()

        response = self.post_deal()

        self.assertEqual(response.status_code, 400)
        self.assertIn('Введите курс в настройках', str(response.data))

    def test_setting_is_editable_through_the_api(self):
        response = self.api.patch(f'/api/projects/{self.project.id}/',
                                  {'deal_currency': 'USD'}, format='json')

        self.assertEqual(response.status_code, 200, response.data)
        self.project.refresh_from_db()
        self.assertEqual(self.project.deal_currency, 'USD')


class DealMoneyIsFrozenTests(JahonBozorBase):
    """
    Сумма, с которой объект ушёл в сделку, замораживается.

    Договор заключён на свою сумму: ни курс, ни прайс, ни смена настроек
    ЖК не вправе её тронуть, пока сделка не завершится или не будет
    расторгнута.
    """

    def setUp(self):
        super().setUp()
        self.deal = self.create_deal()
        self.deal.contract_price = Decimal('360000000.00')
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

    def test_changing_the_project_currencies_does_not_move_the_deal(self):
        before = self.money()

        self.project.price_currency = 'UZS'
        self.project.deal_currency = 'USD'
        self.project.save(update_fields=['price_currency', 'deal_currency'])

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
            amount=Decimal('108000000'), currency=self.deal.currency,
            due_date=timezone.localdate(), method=Payment.PaymentMethod.CASHLESS,
            beneficiary_account=account)

        self.manual_rate(Decimal('13500'))
        payment.refresh_from_db()

        self.assertEqual(payment.amount, Decimal('108000000'))
        self.assertEqual(payment.currency, 'UZS')

    def test_booking_price_is_carried_into_the_deal_at_the_same_rate(self):
        # Бронь фиксирует цену на момент брони; курс потом вырос
        booking = Booking.objects.create(
            company=self.company, client=self.client_obj, property=self.prop,
            duration_days=5, start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=5),
            price=Decimal('30000'), currency='USD',
            status=Booking.BookingStatus.ACTIVE, created_by=self.user)
        self.manual_rate(Decimal('13500'))

        other = Property.objects.create(
            building=self.prop.building, property_type='COMMERCIAL',
            unit_number='Б-1,37', floor=1, area=Decimal('30.00'), price=Decimal('30000'))
        booking.property = other
        booking.save(update_fields=['property'])
        response = self.api.post('/api/deals/', {
            'client': self.client_obj.id, 'property': other.id, 'booking': booking.id,
        }, format='json')

        self.assertIn(response.status_code, (200, 201), response.data)
        deal = Deal.objects.get(pk=response.data['id'])
        # Цена брони в долларах переведена по действующему курсу из настроек
        self.assertEqual(deal.currency, 'UZS')
        self.assertEqual(deal.initial_price, Decimal('405000000.00'))
