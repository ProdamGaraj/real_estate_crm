"""
Курс, по которому прайс превращается в цену договора.

Прайс проекта задан в долларах, сделки компания ведёт в сумах, а бумажные
договоры заказчик считает по своему фиксированному курсу 1$ = 12 000. Пока
пересчёт шёл по курсу ЦБ на дату сделки, цена в системе расходилась с
договором на 1–2%, и по-разному — смотря в какой день оформили.
"""

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Client
from apps.deals.models import Deal
from apps.finances.models import ExchangeRate
from apps.realty.models import Building, Project, Property
from permissions.models import Company, UserProfile

User = get_user_model()


@override_settings(
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
)
class ProjectInDollarsBase(TestCase):
    """Проект с долларовым прайсом и компания, которая ведёт сделки в сумах."""

    def setUp(self):
        self.company = Company.objects.create(name='Джахон Бозор', code='RATE',
                                              deal_currency='UZS')
        self.user = User.objects.create_superuser('rate-admin', 'r@e.com', 'pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.company = self.company
        profile.is_system_admin = True
        profile.save()
        self.api = APIClient()
        self.api.force_authenticate(self.user)

        # Курс ЦБ на сегодня — не тот, по которому считают договоры
        ExchangeRate.objects.update_or_create(
            currency='USD', date=timezone.localdate(),
            defaults={'rate': Decimal('12231.428826')})

        self.project = Project.objects.create(
            name='Джахон Бозор', address='Ташкент', company=self.company,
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

    def create_deal(self):
        response = self.api.post('/api/deals/', {
            'client': self.client_obj.id,
            'property': self.prop.id,
        }, format='json')
        self.assertIn(response.status_code, (200, 201), response.data)
        return Deal.objects.get(pk=response.data['id'])


class ContractRateTests(ProjectInDollarsBase):

    def test_without_a_fixed_rate_the_central_bank_rate_is_used(self):
        deal = self.create_deal()

        # 30 000 USD по курсу ЦБ 12 231.428826
        self.assertEqual(deal.initial_price, Decimal('366942864.78'))
        self.assertEqual(deal.catalog_currency, 'USD')

    def test_fixed_rate_makes_the_price_match_the_paper_contract(self):
        self.project.contract_rate = Decimal('12000')
        self.project.save(update_fields=['contract_rate'])

        deal = self.create_deal()

        # 30 000 USD по курсу договора 12 000 — ровно столько же, сколько
        # написано в бумажном договоре
        self.assertEqual(deal.initial_price, Decimal('360000000.00'))
        self.assertEqual(deal.initial_price_per_sqm, Decimal('12000000.00'))
        self.assertEqual(deal.catalog_rate, Decimal('12000'))

    def test_log_says_which_rate_was_used(self):
        self.project.contract_rate = Decimal('12000')
        self.project.save(update_fields=['contract_rate'])

        deal = self.create_deal()

        self.assertTrue(deal.logs.filter(
            action__contains='фиксированному курсу договора').exists())

    def test_fixed_rate_is_ignored_when_prices_are_already_in_deal_currency(self):
        self.project.price_currency = 'UZS'
        self.project.contract_rate = Decimal('12000')
        self.project.save(update_fields=['price_currency', 'contract_rate'])

        deal = self.create_deal()

        # Пересчитывать нечего: прайс и сделка в одной валюте
        self.assertEqual(deal.initial_price, Decimal('30000.00'))

    def test_rate_is_editable_through_the_api(self):
        response = self.api.patch(f'/api/projects/{self.project.id}/',
                                  {'contract_rate': '12000'}, format='json')

        self.assertEqual(response.status_code, 200, response.data)
        self.project.refresh_from_db()
        self.assertEqual(self.project.contract_rate, Decimal('12000'))


class DealPriceIsFrozenTests(ProjectInDollarsBase):
    """
    Цена оформленной сделки не меняется сама.

    Договор заключён в своей валюте и на свою сумму. Ни новый курс доллара,
    ни новый прайс проекта не вправе её тронуть: иначе подписанный документ
    и карточка в системе разойдутся.
    """

    def setUp(self):
        super().setUp()
        self.project.contract_rate = Decimal('12000')
        self.project.save(update_fields=['contract_rate'])
        self.deal = self.create_deal()
        self.assertEqual(self.deal.initial_price, Decimal('360000000.00'))

    def reread(self):
        self.deal.refresh_from_db()
        return self.deal.initial_price, self.deal.initial_price_per_sqm, self.deal.contract_price

    def test_new_exchange_rate_does_not_move_the_price(self):
        before = self.reread()

        ExchangeRate.objects.update_or_create(
            currency='USD', date=timezone.localdate(),
            defaults={'rate': Decimal('13500.000000')})

        self.assertEqual(self.reread(), before)

    def test_new_price_list_does_not_move_the_price(self):
        from apps.realty.services import apply_pending_price, set_pending_price

        before = self.reread()

        set_pending_price(self.prop, Decimal('45000'), self.user)
        apply_pending_price(self.prop, self.user)

        self.prop.refresh_from_db()
        self.assertEqual(self.prop.price, Decimal('45000'))
        # Прайс вырос, а цена сделки осталась договорной
        self.assertEqual(self.reread(), before)

    def test_changing_the_project_rate_does_not_move_existing_deals(self):
        before = self.reread()

        self.project.contract_rate = Decimal('13000')
        self.project.save(update_fields=['contract_rate'])

        self.assertEqual(self.reread(), before)

    def test_contract_price_survives_a_rate_change(self):
        self.deal.contract_price = Decimal('360000000.00')
        self.deal.save(update_fields=['contract_price'])

        ExchangeRate.objects.update_or_create(
            currency='USD', date=timezone.localdate(),
            defaults={'rate': Decimal('9000.000000')})
        self.deal.refresh_from_db()

        self.assertEqual(self.deal.contract_price, Decimal('360000000.00'))
        self.assertEqual(self.deal.currency, 'UZS')
