"""
Границы компаний: передача проекта и оформление на чужого клиента.

Две дыры, найденные 07.12.2026.

Первая: поле `company` стояло в `read_only_fields` сериализатора проекта.
DRF молча выбрасывает такие поля из запроса, поэтому страница отвечала 200,
а компания оставалась прежней — передать проект другой компании было нельзя.

Вторая: клиент и объект проверялись по отдельности, каждый на доступность
пользователю. У администратора доступно всё, поэтому бронь и сделку можно
было оформить на клиента компании, которая этот дом даже не видит.
"""

import io
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.crm.models import Client
from apps.deals.models import Booking, Deal
from apps.realty.models import Building, Project, Property
from permissions.models import Company, Permission, Role, UserProfile

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class CompanyBoundaryTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.alpha = Company.objects.create(name='Andijan', code='AND',
                                            deal_currency='UZS', supported_currencies=['UZS'])
        self.beta = Company.objects.create(name='Тестовая Компания', code='TEST',
                                           deal_currency='UZS', supported_currencies=['UZS'])

        self.project = Project.objects.create(name='Тестовый дом', address='А',
                                              company=self.alpha, price_currency='UZS',
                                              deal_currency='UZS')
        self.building = Building.objects.create(project=self.project, name='BLOCK_1',
                                                floors_count=9)
        self.unit = Property.objects.create(
            building=self.building, property_type=Property.PropertyType.APARTMENT,
            unit_number='А-1,01', floor=1, area=Decimal('50.00'),
            price=Decimal('40000.00'), status=Property.PropertyStatus.SELECTION)

        self.admin = self._system_admin('root')
        self.api = APIClient()
        self.api.force_authenticate(self.admin)

        # Клиент чужой компании: её сотрудники этот дом не видят
        self.stranger = Client.objects.create(
            full_name='Клиент Чужой Компании', company=self.beta,
            passport_series='AA', passport_number='1234567', passport_issued_by='ИИБ',
            passport_issued_date=date(2020, 1, 15), pinfl='12345678901234')
        self.own = Client.objects.create(
            full_name='Клиент Своей Компании', company=self.alpha,
            passport_series='BB', passport_number='7654321', passport_issued_by='ИИБ',
            passport_issued_date=date(2020, 1, 15), pinfl='43210987654321')

    @staticmethod
    def _system_admin(username):
        user = User.objects.create_user(username, password='pass-for-tests')
        user.profile.is_system_admin = True
        user.profile.save()
        return User.objects.get(pk=user.pk)

    def _company_user(self, username, company):
        """Сотрудник одной компании с полными правами внутри неё."""
        # Код не из типовых: init_permissions уже завёл MANAGER и прочие
        role = Role.objects.create(name=username, code='TEST_%s' % username.upper())
        role.permissions.set(Permission.objects.filter(scope__in=['OWN', 'COMPANY']))
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def patch_project(self, api, payload):
        return api.patch(f'/api/projects/{self.project.id}/', payload, format='json')

    # ─────────────── передача проекта другой компании ───────────────

    def test_project_is_handed_over_to_another_company(self):
        response = self.patch_project(self.api, {'company': self.beta.id})
        self.assertEqual(response.status_code, 200, response.data)
        self.project.refresh_from_db()
        self.assertEqual(self.project.company, self.beta)
        self.assertEqual(response.data['company'], self.beta.id)

    def test_handover_is_refused_when_the_project_has_deals(self):
        """Сделки остались бы у прежней компании, а объекты ушли бы к новой."""
        Deal.objects.create(client=self.own, property=self.unit, company=self.alpha,
                            status=Deal.DealStatus.IN_PROGRESS, currency='UZS',
                            initial_price=Decimal('40000.00'),
                            initial_price_per_sqm=Decimal('800.00'))

        response = self.patch_project(self.api, {'company': self.beta.id})
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('сделок 1', str(response.data))
        self.project.refresh_from_db()
        self.assertEqual(self.project.company, self.alpha)

    def test_employee_of_one_company_cannot_hand_the_project_over(self):
        api = APIClient()
        api.force_authenticate(self._company_user('manager', self.alpha))

        response = self.patch_project(api, {'company': self.beta.id})
        self.assertEqual(response.status_code, 400, response.data)
        self.project.refresh_from_db()
        self.assertEqual(self.project.company, self.alpha)

    def test_other_fields_are_still_editable(self):
        response = self.patch_project(self.api, {'address': 'Новый адрес'})
        self.assertEqual(response.status_code, 200, response.data)
        self.project.refresh_from_db()
        self.assertEqual(self.project.address, 'Новый адрес')
        self.assertEqual(self.project.company, self.alpha)

    def test_project_cannot_be_left_without_a_company_on_create(self):
        response = self.api.post('/api/projects/', {
            'name': 'Без компании', 'address': 'А', 'price_currency': 'UZS'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)

    # ─────────────── бронь и сделка на чужого клиента ───────────────

    def book(self, client):
        return self.api.post('/api/bookings/', {
            'client': client.id, 'property': self.unit.id, 'duration_days': 3}, format='json')

    def test_booking_for_a_client_of_another_company_is_refused(self):
        response = self.book(self.stranger)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('относится к компании', str(response.data))
        self.assertFalse(Booking.objects.exists())

    def test_booking_for_a_client_of_the_same_company_works(self):
        response = self.book(self.own)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Booking.objects.get().client, self.own)

    def test_deal_for_a_client_of_another_company_is_refused(self):
        response = self.api.post('/api/deals/', {
            'client': self.stranger.id, 'property': self.unit.id}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('относится к компании', str(response.data))
        self.assertFalse(Deal.objects.exists())

    def test_deal_for_a_client_of_the_same_company_works(self):
        response = self.api.post('/api/deals/', {
            'client': self.own.id, 'property': self.unit.id}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Deal.objects.get().client, self.own)

    def test_booking_belongs_to_the_company_that_owns_the_unit(self):
        """
        Не компании создателя.

        Администратор работает поверх компаний: его профиль указывал на свою
        компанию, и бронь по чужому дому уходила туда — сотрудники
        компании-владельца её не видели, а взнос за бронь брался из чужих
        настроек.
        """
        response = self.book(self.own)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Booking.objects.get().company, self.alpha)

    def test_deal_belongs_to_the_company_that_owns_the_unit(self):
        response = self.api.post('/api/deals/', {
            'client': self.own.id, 'property': self.unit.id}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Deal.objects.get().company, self.alpha)

    def test_client_without_a_company_is_not_blocked(self):
        """Такие карточки остались с прежних времён — работу с ними не ломаем."""
        nobody = Client.objects.create(
            full_name='Клиент Без Компании', company=None,
            passport_series='CC', passport_number='1112223', passport_issued_by='ИИБ',
            passport_issued_date=date(2020, 1, 15), pinfl='11122233344455')
        response = self.book(nobody)
        self.assertEqual(response.status_code, 201, response.data)
