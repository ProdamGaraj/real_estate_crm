"""
Границы компаний на записи: что сотрудник компании А может сделать с данными Б.

Чтение разделено одним механизмом — `get_filtered_queryset`. На записи
единого рубежа нет: каждое поле-ссылка проверяется само за себя, и там, где
проверку забыли, чужая запись проходила по идентификатору.

Аудит 07.12.2026 нашёл четыре таких места: наблюдатели задачи, ответственный
за платёж, интересующие проекты заявки и компания новой записи. Здесь они
закреплены вместе с теми, что уже работали, — чтобы набор проверялся целиком
и дыра не открылась заново.
"""

import io
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Application, ApplicationStatus, Client, Meeting
from apps.deals.models import Deal
from apps.finances.models import BeneficiaryAccount, Payment
from apps.realty.models import Building, Discount, Project, Property
from apps.tasks.models import Task
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class CompanyBoundariesTests(TestCase):
    """Сотрудник компании «Альфа» против данных компании «Бета»."""

    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.alpha = Company.objects.create(name='Альфа', code='A', deal_currency='UZS',
                                            supported_currencies=['UZS'])
        self.beta = Company.objects.create(name='Бета', code='B', deal_currency='UZS',
                                           supported_currencies=['UZS'])
        self.dept_a = Department.objects.create(company=self.alpha, name='Отдел А', code='DA')
        self.dept_b = Department.objects.create(company=self.beta, name='Отдел Б', code='DB')

        self.user_a = self._employee('alpha', self.alpha, self.dept_a)
        self.user_b = self._employee('beta', self.beta, self.dept_b)

        self.project_a = self._project(self.alpha, 'ЖК А')
        self.project_b = self._project(self.beta, 'ЖК Б')
        self.unit_a = self._unit(self.project_a, 'А-1')

        self.client_a = self._client('Клиент А', self.alpha, '11111111111111')
        self.client_b = self._client('Клиент Б', self.beta, '22222222222222')

        self.account_a = BeneficiaryAccount.objects.create(
            name='Счёт А', company=self.alpha, details='реквизиты')
        self.discount_b = Discount.objects.create(
            name='Скидка Бета', company=self.beta, percentage_value=Decimal('5'),
            start_date=date.today(), end_date=date.today() + timedelta(days=30))

        self.api = APIClient()
        self.api.force_authenticate(self.user_a)

    # ─────────────────────────── данные ───────────────────────────

    def _employee(self, username, company, department):
        role = Role.objects.create(name=username, code='BOUND_%s' % username.upper())
        role.permissions.set(Permission.objects.filter(scope__in=['OWN', 'DEPARTMENT', 'COMPANY']))
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = company, department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def _project(self, company, name):
        return Project.objects.create(name=name, address='А', company=company,
                                      price_currency='UZS', deal_currency='UZS')

    def _unit(self, project, number):
        building = Building.objects.create(project=project, name='Дом', floors_count=5)
        return Property.objects.create(
            building=building, property_type=Property.PropertyType.APARTMENT,
            unit_number=number, floor=1, area=Decimal('50.00'), price=Decimal('40000.00'),
            status=Property.PropertyStatus.SELECTION)

    def _client(self, name, company, pinfl):
        return Client.objects.create(
            full_name=name, company=company, passport_series='AA',
            passport_number='1234567', passport_issued_by='ИИБ',
            passport_issued_date=date(2020, 1, 15), pinfl=pinfl)

    def _deal(self):
        return Deal.objects.create(
            client=self.client_a, property=self.unit_a, company=self.alpha,
            status=Deal.DealStatus.IN_PROGRESS, currency='UZS',
            contract_price=Decimal('40000.00'), initial_price=Decimal('40000.00'),
            initial_price_per_sqm=Decimal('800.00'))

    # ─────────────────────── чтение ───────────────────────

    def test_lists_do_not_leak_other_companies(self):
        for url in ('/api/clients/', '/api/projects/', '/api/deals/'):
            body = str(self.api.get(url).data)
            self.assertNotIn('Клиент Б', body, url)
            self.assertNotIn('ЖК Б', body, url)

    # ─────────────────── найденные дыры ───────────────────

    def test_task_watcher_from_another_company_is_refused(self):
        """
        Наблюдатель входит в фильтр видимости задач.

        Сотрудник чужой компании, добавленный наблюдателем, начинал видеть
        задачу целиком — с описанием и комментариями.
        """
        response = self.api.post('/api/tasks/', {
            'title': 'Задача А', 'description': 'описание', 'priority': 'NORMAL',
            'deadline': (date.today() + timedelta(days=3)).isoformat(),
            'assignee_id': self.user_a.id, 'watcher_ids': [self.user_b.id],
        }, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('не принадлежат вашей компании', str(response.data))
        self.assertFalse(Task.objects.filter(watchers=self.user_b).exists())

    def test_task_watcher_from_the_same_company_works(self):
        mate = self._employee('alpha2', self.alpha, self.dept_a)
        response = self.api.post('/api/tasks/', {
            'title': 'Задача А', 'description': 'описание', 'priority': 'NORMAL',
            'deadline': (date.today() + timedelta(days=3)).isoformat(),
            'assignee_id': self.user_a.id, 'watcher_ids': [mate.id],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(Task.objects.filter(watchers=mate).exists())

    def test_payment_responsible_from_another_company_is_refused(self):
        deal = self._deal()
        payment = Payment.objects.create(
            deal=deal, client=self.client_a, company=self.alpha, amount=Decimal('100.00'),
            currency='UZS', method='CASHLESS', due_date=date.today(),
            beneficiary_account=self.account_a)

        response = self.api.patch('/api/finances/payments/%s/' % payment.id,
                                  {'responsible_employee_id': self.user_b.id}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        payment.refresh_from_db()
        self.assertIsNone(payment.responsible_employee_id)

    def test_application_with_a_project_of_another_company_is_refused(self):
        status_row = ApplicationStatus.objects.filter(code='NEW').first()
        response = self.api.post('/api/applications/', {
            'client_id': self.client_a.id, 'source': 'OFFICE',
            'status': status_row.code if status_row else 'NEW',
            'interested_projects': [self.project_b.id],
        }, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('не найдены или недоступны', str(response.data))
        self.assertFalse(Application.objects.exists())

    def test_application_with_an_own_project_works(self):
        status_row = ApplicationStatus.objects.filter(code='NEW').first()
        response = self.api.post('/api/applications/', {
            'client_id': self.client_a.id, 'source': 'OFFICE',
            'status': status_row.code if status_row else 'NEW',
            'interested_projects': [self.project_a.id],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)

    # ─────────────── компания новой записи ───────────────

    def test_application_belongs_to_the_company_of_its_client(self):
        """Не компании автора: администратор заводит заявки по чужим клиентам."""
        admin = User.objects.create_user('root', password='pass-for-tests')
        admin.profile.is_system_admin = True
        admin.profile.company = self.beta
        admin.profile.save()
        api = APIClient()
        api.force_authenticate(User.objects.get(pk=admin.pk))

        status_row = ApplicationStatus.objects.filter(code='NEW').first()
        response = api.post('/api/applications/', {
            'client_id': self.client_a.id, 'source': 'OFFICE',
            'status': status_row.code if status_row else 'NEW',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Application.objects.get().company, self.alpha)

    def test_meeting_belongs_to_the_company_of_its_client(self):
        admin = User.objects.create_user('root2', password='pass-for-tests')
        admin.profile.is_system_admin = True
        admin.profile.company = self.beta
        admin.profile.save()
        api = APIClient()
        api.force_authenticate(User.objects.get(pk=admin.pk))

        response = api.post('/api/meetings/', {
            'client_id': self.client_a.id, 'executor_id': self.user_a.id,
            'planned_date': (date.today() + timedelta(days=1)).isoformat()},
            format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Meeting.objects.get().company, self.alpha)

    def test_meeting_of_the_company_is_visible_to_it(self):
        """
        Видимость считалась по компании создателя и исполнителя.

        Встреча компании, заведённая администратором, ей не показывалась.
        """
        admin = User.objects.create_user('root3', password='pass-for-tests')
        admin.profile.is_system_admin = True
        admin.profile.company = self.beta
        admin.profile.save()
        Meeting.objects.create(
            client=self.client_a, company=self.alpha, creator=admin, executor=admin,
            planned_date=timezone.now() + timedelta(days=1))

        body = str(self.api.get('/api/meetings/').data)
        self.assertIn('Клиент А', body)

    # ─────────────── то, что уже держалось ───────────────

    def test_discount_of_another_company_is_refused(self):
        deal = self._deal()
        response = self.api.patch('/api/deals/%s/' % deal.id,
                                  {'applied_discounts_ids': [self.discount_b.id]}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        deal.refresh_from_db()
        self.assertFalse(deal.applied_discounts.exists())

    def test_relative_from_another_company_is_refused(self):
        response = self.api.patch('/api/clients/%s/' % self.client_a.id,
                                  {'relatives': [self.client_b.id]}, format='json')
        self.assertEqual(response.status_code, 400, response.data)

    def test_meeting_executor_from_another_company_is_refused(self):
        response = self.api.post('/api/meetings/', {
            'client_id': self.client_a.id, 'executor_id': self.user_b.id,
            'planned_date': (date.today() + timedelta(days=1)).isoformat()},
            format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Meeting.objects.exists())

    def test_payment_deal_is_read_only(self):
        """Поле молча игнорировалось и отвечало 200 — теперь оно только для чтения."""
        deal = self._deal()
        payment = Payment.objects.create(
            deal=deal, client=self.client_a, company=self.alpha, amount=Decimal('100.00'),
            currency='UZS', method='CASHLESS', due_date=date.today(),
            beneficiary_account=self.account_a)
        foreign = Deal.objects.create(
            client=self.client_b, property=self._unit(self.project_b, 'Б-1'),
            company=self.beta, status=Deal.DealStatus.IN_PROGRESS, currency='UZS',
            contract_price=Decimal('40000.00'), initial_price=Decimal('40000.00'),
            initial_price_per_sqm=Decimal('800.00'))

        self.api.patch('/api/finances/payments/%s/' % payment.id,
                       {'deal': foreign.id}, format='json')
        payment.refresh_from_db()
        self.assertEqual(payment.deal_id, deal.id)
