"""
Границы компании: проверка одного объекта не шире, чем фильтр списка.

Фильтр списка смотрел на автора записи только тогда, когда у неё не указана
компания, а проверка объекта — всегда. Стоило перевести автора сделки в
компанию Б, и его новые коллеги могли расторгнуть сделку компании А,
переписать её график и напечатать договор, хотя в списке её не видели.
"""

import io
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Application, Client, Meeting
from apps.deals.models import Booking, Deal
from apps.finances.models import BeneficiaryAccount, Payment, PaymentType
from apps.realty.models import Building, Project, Property

from .backends import can_user_perform_action, get_filtered_queryset
from .models import Company, Department, Permission, Role, UserProfile

User = get_user_model()

ACTIONS = ('VIEW', 'EDIT', 'DELETE')
LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}


@override_settings(CACHES=LOCMEM)
class MovedAuthorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.old = Company.objects.create(name='А', code='BND_A')
        cls.new = Company.objects.create(name='Б', code='BND_B')
        cls.old_department = Department.objects.create(company=cls.old, name='Отдел А', code='BND_DA')
        cls.new_department = Department.objects.create(company=cls.new, name='Отдел Б', code='BND_DB')

        cls.roles = {}
        for scope in ('COMPANY', 'DEPARTMENT'):
            role = Role.objects.create(name=f'Роль {scope}', code=f'BND_{scope}', scope=scope)
            role.permissions.set(Permission.objects.filter(scope=scope))
            cls.roles[scope] = role

        # Автор работал в компании А, теперь переведён в Б
        cls.author = cls.make_user('bnd-author', cls.new, cls.new_department, [])
        # Его новые коллеги и прежние
        cls.colleagues = {
            scope: cls.make_user(f'bnd-new-{scope.lower()}', cls.new, cls.new_department, [role])
            for scope, role in cls.roles.items()
        }
        cls.former = cls.make_user('bnd-old', cls.old, cls.old_department, [cls.roles['COMPANY']])

        cls.project = Project.objects.create(name='ЖК А', address='-', company=cls.old, created_by=cls.author)
        cls.building = Building.objects.create(
            project=cls.project, name='1', floors_count=9, created_by=cls.author)
        cls.property = Property.objects.create(
            building=cls.building, property_type='APARTMENT', unit_number='1', floor=1,
            area=Decimal('50'), price=Decimal('100000000'), created_by=cls.author)
        cls.client_record = Client.objects.create(
            full_name='Клиент А', company=cls.old, created_by=cls.author)
        cls.deal = Deal.objects.create(
            company=cls.old, client=cls.client_record, property=cls.property,
            initial_price=Decimal('100000000'), initial_price_per_sqm=Decimal('2000000'),
            contract_number='А-1', contract_date=timezone.now().date(), created_by=cls.author)
        cls.booking = Booking.objects.create(
            company=cls.old, client=cls.client_record, property=cls.property, created_by=cls.author,
            duration_days=3, price=Decimal('100000000'))
        cls.payment = Payment.objects.create(
            company=cls.old, client=cls.client_record, deal=cls.deal, amount=Decimal('1000'),
            due_date=timezone.now().date(), created_by=cls.author,
            payment_type=PaymentType.objects.create(name='Взнос', company=cls.old),
            beneficiary_account=BeneficiaryAccount.objects.create(name='Счёт', company=cls.old))

    @staticmethod
    def make_user(username, company, department, roles):
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = company, department
        profile.save()
        profile.roles.set(roles)
        return User.objects.get(pk=user.pk)

    def records(self):
        return (('DEAL', self.deal), ('BOOKING', self.booking),
                ('PAYMENT', self.payment), ('CLIENT', self.client_record))

    def test_new_colleagues_get_nothing(self):
        for scope, user in self.colleagues.items():
            for resource, record in self.records():
                with self.subTest(scope=scope, resource=resource):
                    for action in ACTIONS:
                        self.assertFalse(can_user_perform_action(user, action, resource, obj=record), action)
                    self.assertFalse(get_filtered_queryset(
                        user, type(record).objects.all(), resource).exists())

    def test_realty_belongs_to_the_company_of_the_project(self):
        for scope, user in self.colleagues.items():
            for resource, record in (('PROJECT', self.project), ('BUILDING', self.building),
                                     ('PROPERTY', self.property)):
                with self.subTest(scope=scope, resource=resource):
                    self.assertFalse(can_user_perform_action(user, 'EDIT', resource, obj=record))

    def test_former_colleagues_keep_access(self):
        for resource, record in self.records() + (
                ('PROJECT', self.project), ('BUILDING', self.building), ('PROPERTY', self.property)):
            with self.subTest(resource=resource):
                self.assertTrue(can_user_perform_action(self.former, 'EDIT', resource, obj=record))

    def test_record_without_company_still_follows_its_author(self):
        # Данные до разделения на компании: владельца видно только по автору
        for resource, record in self.records():
            type(record).objects.filter(pk=record.pk).update(company=None)
            record.refresh_from_db()
            for scope, user in self.colleagues.items():
                with self.subTest(scope=scope, resource=resource):
                    self.assertTrue(can_user_perform_action(user, 'VIEW', resource, obj=record))
                    self.assertTrue(get_filtered_queryset(
                        user, type(record).objects.all(), resource).filter(pk=record.pk).exists())

    def test_endpoints_are_closed(self):
        deal, booking, payment = self.deal.pk, self.booking.pk, self.payment.pk
        for scope, user in self.colleagues.items():
            api = APIClient()
            api.force_authenticate(user)
            for method, url, data, fmt in (
                ('post', f'/api/deals/{deal}/cancel/', {}, 'multipart'),
                ('post', f'/api/deals/{deal}/scans/signed/', {}, 'multipart'),
                ('post', f'/api/deals/{deal}/payment-schedule/', [], 'json'),
                ('post', f'/api/bookings/{booking}/extend/', {'days': 5}, 'json'),
                ('post', f'/api/bookings/{booking}/cancel/', {}, 'json'),
                ('get', f'/api/deals/{deal}/generate-document/1/', None, None),
                ('get', f'/api/bookings/{booking}/generate-document/1/', None, None),
            ):
                with self.subTest(scope=scope, url=url):
                    response = getattr(api, method)(url, data, format=fmt) if fmt else api.get(url)
                    self.assertEqual(response.status_code, 403, getattr(response, 'data', ''))
        self.deal.refresh_from_db()
        self.assertNotIn(self.deal.status, ('CANCELLED', 'TERMINATED'))

    def test_department_sees_client_by_its_own_application(self):
        # Чужой клиент, по которому заявку ведёт отдел компании Б, ей виден
        user = self.colleagues['DEPARTMENT']
        Application.objects.create(client=self.client_record, company=self.new, created_by=self.author)
        self.assertTrue(get_filtered_queryset(user, Client.objects.all(), 'CLIENT').exists())

    def test_department_does_not_see_meetings_of_former_company(self):
        Meeting.objects.create(company=self.old, creator=self.author, client=self.client_record,
                               planned_date=timezone.now())
        self.assertFalse(get_filtered_queryset(
            self.colleagues['DEPARTMENT'], Meeting.objects.all(), 'MEETING').exists())
