"""
Задачи, привязанные к сделке, брони, встрече и платежу.

Задача из карточки сделки (брони, встречи) получает и клиента — так она
видна в ленте клиента; карточки разных клиентов в одной задаче, чужая
карточка и несовпадающий клиент отклоняются. Список задач отдаёт подписи
связей без лишних запросов.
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
from rest_framework.test import APIClient

from apps.crm.models import Client, Meeting
from apps.deals.models import Booking, Deal
from apps.finances.models import BeneficiaryAccount, Payment
from apps.realty.models import Building, Project, Property
from apps.tasks.models import Task
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class TaskLinkTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.company = Company.objects.create(name='Альфа', code='TL_A', deal_currency='UZS')
        self.department = Department.objects.create(company=self.company, name='Продажи', code='TL_D')
        role = Role.objects.create(name='tl', code='TL')
        role.permissions.set(Permission.objects.filter(
            resource__in=['TASK', 'CLIENT', 'APPLICATION', 'DEAL', 'BOOKING', 'MEETING', 'PAYMENT'],
            scope__in=['COMPANY', 'OWN']))
        self.user = User.objects.create_user('tl_user', password='pass-for-tests', first_name='Анна')
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.company, profile.department = self.company, self.department
        profile.save()
        profile.roles.set([role])
        self.user = User.objects.get(pk=self.user.pk)

        self.client_a = Client.objects.create(full_name='Каримов Азиз', company=self.company)
        self.client_b = Client.objects.create(full_name='Юсупова Дилноза', company=self.company)
        project = Project.objects.create(name='ЖК', address='А', company=self.company)
        self.building = Building.objects.create(project=project, name='1', floors_count=9)
        self.deal = self.make_deal(self.client_a, 'A-77')
        self.deal_b = self.make_deal(self.client_b, 'B-1')
        other = Company.objects.create(name='Бета', code='TL_B')
        foreign_client = Client.objects.create(full_name='Чужой', company=other)
        self.foreign_deal = Deal.objects.create(
            company=other, client=foreign_client, property=self.unit('F'), currency='UZS',
            initial_price=Decimal('1'), initial_price_per_sqm=Decimal('1'))
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def unit(self, number):
        return Property.objects.create(building=self.building, property_type='APARTMENT', unit_number=number,
                                       floor=1, area=Decimal('40'), price=Decimal('100'))

    def make_deal(self, client, number):
        return Deal.objects.create(company=self.company, client=client, property=self.unit(number), currency='UZS',
                                   initial_price=Decimal('100'), initial_price_per_sqm=Decimal('1'),
                                   contract_number=number, created_by=self.user)

    def create(self, **links):
        payload = {'title': 'Позвонить', 'description': '-', 'assignee_id': self.user.pk,
                   'deadline': (timezone.now() + timedelta(days=1)).isoformat(), **links}
        return self.api.post('/api/tasks/', payload, format='json')

    def test_task_from_deal_gets_the_client(self):
        response = self.create(deal=self.deal.pk)
        self.assertEqual(response.status_code, 201, response.data)
        task = Task.objects.get(pk=response.data['id'])
        self.assertEqual(task.client_id, self.client_a.pk)
        kinds = {link['kind']: link['label'] for link in response.data['links']}
        self.assertEqual(kinds['deal'], 'A-77')
        self.assertEqual(kinds['client'], 'Каримов Азиз')

    def test_links_of_different_clients_or_foreign_cards_are_refused(self):
        self.assertEqual(self.create(deal=self.deal.pk, client=self.client_b.pk).status_code, 400)
        booking = Booking.objects.create(company=self.company, client=self.client_b, property=self.unit('9'),
                                         status='CANCELLED', duration_days=3, created_by=self.user)
        self.assertEqual(self.create(deal=self.deal.pk, booking=booking.pk).status_code, 400)
        self.assertEqual(self.create(deal=self.foreign_deal.pk).status_code, 400)

    def test_meeting_and_payment_links_and_filters(self):
        meeting = Meeting.objects.create(client=self.client_a, company=self.company, executor=self.user,
                                         creator=self.user, planned_date=timezone.now() + timedelta(days=2))
        account = BeneficiaryAccount.objects.create(name='Счёт', company=self.company)
        payment = Payment.objects.create(company=self.company, deal=self.deal, client=self.client_a,
                                         amount=Decimal('1500000'), currency='UZS', method='CASH',
                                         beneficiary_account=account, due_date=timezone.localdate())
        by_meeting = self.create(meeting=meeting.pk).data['id']
        by_payment = self.create(payment=payment.pk).data['id']
        by_deal = self.create(deal=self.deal_b.pk).data['id']

        def ids(**params):
            response = self.api.get('/api/tasks/', params)
            rows = response.data['results'] if isinstance(response.data, dict) else response.data
            return {row['id'] for row in rows}

        self.assertEqual(ids(meeting=meeting.pk), {by_meeting})
        self.assertEqual(ids(payment=payment.pk), {by_payment})
        self.assertEqual(ids(deal=self.deal_b.pk), {by_deal})
        # Все три — и в задачах клиента
        self.assertEqual(ids(client=self.client_a.pk), {by_meeting, by_payment})
        links = self.api.get(f'/api/tasks/{by_payment}/').data['links']
        payment_link = next(link for link in links if link['kind'] == 'payment')
        self.assertIn('1 500 000 UZS', payment_link['label'])

    def test_list_query_count_does_not_grow_with_links(self):
        def queries(rows):
            Task.objects.all().delete()
            for _ in range(rows):
                self.create(deal=self.deal.pk)
            with CaptureQueriesContext(connection) as captured:
                self.api.get('/api/tasks/')
            return len(captured)

        queries(1)
        self.assertEqual(queries(2), queries(6))
