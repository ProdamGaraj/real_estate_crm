"""
Отбор по каждому столбцу списка.

Правило заказчика: где у списка есть фильтры, их минимальный набор — все
столбцы таблицы. Здесь проверены отборы, добавленные под это правило:
сервер должен их понимать, иначе поле в окне «Фильтры» ничего не делает,
а выгрузка в Excel (она идёт через те же фильтры) их не учитывает.
"""

import io
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.calls.models import Call
from apps.crm.models import Client
from apps.deals.models import Booking, Deal
from apps.finances.models import BeneficiaryAccount, Payment, PaymentType
from apps.realty.models import Building, Project, Property
from apps.tasks.models import Task
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ColumnFilterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.company = Company.objects.create(name='Фильтры', code='COLF', deal_currency='UZS',
                                             supported_currencies=['UZS'])
        department = Department.objects.create(company=cls.company, name='Продажи', code='COLF_D')
        role = Role.objects.create(name='Все права', code='COLF_ALL')
        role.permissions.set(Permission.objects.all())
        cls.user = cls._employee('colf_head', 'Иван', 'Петров', role, department)
        cls.other = cls._employee('colf_manager', 'Ольга', 'Ким', role, department)

        project = Project.objects.create(name='ЖК Нур', address='А', company=cls.company)
        building = Building.objects.create(project=project, name='Блок 1', floors_count=9)
        cls.units = [
            Property.objects.create(building=building, property_type='APARTMENT', unit_number=str(n), floor=1,
                                    area=Decimal('50'), price=Decimal('100000'))
            for n in range(1, 5)
        ]
        cls.azi = Client.objects.create(full_name='Каримов Азиз', company=cls.company)
        cls.madina = Client.objects.create(full_name='Юсупова Мадина', company=cls.company)

    @staticmethod
    def _employee(username, first, last, role, department):
        user = User.objects.create_user(username, password='pass-for-tests', first_name=first, last_name=last)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = role_company(department), department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def setUp(self):
        self.deadline = timezone.now() + timedelta(days=3)
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def ids(self, url, **params):
        response = self.api.get(url, params)
        self.assertEqual(response.status_code, 200, getattr(response, 'data', response))
        data = response.data
        rows = data['results'] if isinstance(data, dict) else data
        return sorted(row['id'] for row in rows)

    def deal(self, unit, client, contract_number):
        return Deal.objects.create(company=self.company, client=client, property=unit, created_by=self.user,
                                   status=Deal.DealStatus.IN_PROGRESS, currency='UZS', initial_price=unit.price,
                                   initial_price_per_sqm=Decimal('1'), contract_price=unit.price,
                                   contract_number=contract_number)

    # ─────────────────────────── платежи ───────────────────────────

    def test_payments_by_payment_type(self):
        deal = self.deal(self.units[0], self.azi, 'Д-1')
        account = BeneficiaryAccount.objects.create(name='Счёт', company=self.company)
        fee = PaymentType.objects.create(name='Взнос', company=self.company)
        monthly = PaymentType.objects.create(name='Ежемесячный', company=self.company)
        first, second = (
            Payment.objects.create(deal=deal, client=self.azi, amount=Decimal('100'), method='CASH',
                                   beneficiary_account=account, payment_type=kind, company=self.company,
                                   due_date=timezone.localdate(), currency='UZS', created_by=self.user)
            for kind in (fee, monthly)
        )
        self.assertEqual(self.ids('/api/finances/payments/', payment_type=fee.pk), [first.pk])
        self.assertEqual(self.ids('/api/finances/payments/', payment_type=f'{fee.pk},{monthly.pk}'),
                         sorted([first.pk, second.pk]))

    # ─────────────────────────── брони ───────────────────────────

    def test_bookings_by_start_duration_and_price(self):
        now = timezone.now()
        short = Booking.objects.create(company=self.company, client=self.azi, property=self.units[1],
                                       created_by=self.user, status=Booking.BookingStatus.ACTIVE, duration_days=3,
                                       start_date=now, end_date=now + timedelta(days=3),
                                       price=Decimal('100000'), currency='UZS')
        long = Booking.objects.create(company=self.company, client=self.madina, property=self.units[2],
                                      created_by=self.user, status=Booking.BookingStatus.ACTIVE, duration_days=14,
                                      start_date=now - timedelta(days=10), end_date=now + timedelta(days=4),
                                      price=Decimal('250000'), currency='UZS')
        url = '/api/bookings/'
        today = timezone.localdate()
        cases = {
            'starts_after': ({'starts_after': today.isoformat()}, [short.pk]),
            'starts_before': ({'starts_before': (today - timedelta(days=5)).isoformat()}, [long.pk]),
            'duration_min': ({'duration_min': 7}, [long.pk]),
            'duration_max': ({'duration_max': 7}, [short.pk]),
            'price_min': ({'price_min': 200000}, [long.pk]),
            'price_max': ({'price_max': 200000}, [short.pk]),
        }
        for name, (params, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.ids(url, **params), expected)

    # ─────────────────────────── звонки ───────────────────────────

    def test_calls_by_client_name_and_talk_range(self):
        now = timezone.now()
        calls = [
            Call.objects.create(company=self.company, user=self.user, source='manual', direction='out',
                                status='answered', client_phone=phone, started_at=now, talk_sec=talk, client=client)
            for phone, talk, client in (('+998901111111', 30, self.azi), ('+998902222222', 600, self.madina))
        ]
        # SQLite в тестах не сравнивает регистр кириллицы, PostgreSQL на проде — сравнивает
        self.assertEqual(self.ids('/api/calls/', client_name='Мадина'), [calls[1].pk])
        self.assertEqual(self.ids('/api/calls/', max_talk=60), [calls[0].pk])

    # ─────────────────────────── задачи ───────────────────────────

    def test_tasks_by_creator_created_date_and_link(self):
        deal = self.deal(self.units[3], self.madina, 'Д-77')
        mine = Task.objects.create(title='Позвонить', description='-', creator=self.user, assignee=self.user,
                                   company=self.company, client=self.azi, deadline=self.deadline)
        theirs = Task.objects.create(title='Договор', description='-', creator=self.other, assignee=self.user,
                                     company=self.company, deal=deal, deadline=self.deadline)
        Task.objects.filter(pk=theirs.pk).update(created_at=timezone.now() - timedelta(days=10))
        today = timezone.localdate()
        url = '/api/tasks/'
        cases = {
            'creator': ({'creator': self.other.pk}, [theirs.pk]),
            'creators': ({'creator': f'{self.user.pk},{self.other.pk}'}, sorted([mine.pk, theirs.pk])),
            # «Создана по сегодня» включает весь сегодняшний день
            'created_at_before_today': ({'created_at_before': today.isoformat()}, sorted([mine.pk, theirs.pk])),
            'created_at_after': ({'created_at_after': (today - timedelta(days=2)).isoformat()}, [mine.pk]),
            'created_at_before': ({'created_at_before': (today - timedelta(days=5)).isoformat()}, [theirs.pk]),
            'link_contract': ({'link': 'Д-77'}, [theirs.pk]),
            'link_client': ({'link': 'Азиз'}, [mine.pk]),
            'link_deal_client': ({'link': 'Мадина'}, [theirs.pk]),
        }
        for name, (params, expected) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.ids(url, **params), expected)

    def test_task_creators_offered_for_the_filter(self):
        Task.objects.create(title='Т', description='-', creator=self.other, assignee=self.user, company=self.company,
                            deadline=self.deadline)
        response = self.api.get('/api/tasks/', {'people': 'options', 'field': 'creator'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['id'] for row in response.data], [self.other.pk])


def role_company(department):
    return department.company
