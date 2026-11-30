"""
Число запросов к базе не должно расти вместе с числом записей.

Это самая частая и самая дорогая ошибка в проекте: поле сериализатора
обращается к базе, и список из 900 строк превращается в несколько тысяч
запросов. Так было со страницей проекта (2700 запросов), списком платежей
(3600), карточками клиента и заявки.

Проверяется не абсолютное число запросов — оно меняется от любой
безобидной правки, — а главное свойство: при увеличении числа записей
число запросов остаётся тем же. Если тест упал, значит в сериализатор или
во view вернулось обращение к базе «на каждую запись»: ищите `.filter(`,
`.count()`, `.first()` или `str()` от связанного объекта в поле
сериализатора, либо недостающий `select_related` / `prefetch_related`.

Подсказки по уже найденным местам:
* `.filter()` и `.first()` на связанном менеджере **не** используют кеш
  `prefetch_related` — помогает только `.all()`;
* `str(Property)` обращается к дому, а дом — к проекту: нужен
  `select_related('property__building__project')`;
* автор записи журнала выводится как ФИО (`EmployeeNameField`) — журналу
  нужен `select_related('user')`.
"""

import io
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import (Application, ApplicationLog, ApplicationStatus, Client, ClientLog,
                             ClientPhoneNumber, Meeting)
from apps.deals.models import Booking, BookingLog, Deal, DealLog
from apps.finances.models import BeneficiaryAccount, Payment, PaymentType
from apps.realty.models import Building, Layout, Project, Property
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()

SMALL, LARGE = 4, 24


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class QueryBudgetTests(TestCase):
    """Один и тот же набор экранов на двух объёмах данных."""

    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.small = cls._dataset(SMALL)
        cls.large = cls._dataset(LARGE)

    # ------------------------------------------------------------ данные

    @classmethod
    def _dataset(cls, scale):
        """Комплект данных, где всё вложенное встречается `scale` раз."""
        tag = f'q{scale}'
        company = Company.objects.create(name=f'Компания {tag}', code=tag.upper(),
                                         deal_currency='UZS', supported_currencies=['UZS'])
        dept = Department.objects.create(company=company, name='Отдел', code=f'D{tag}')
        role = Role.objects.create(name=f'Роль {tag}', code=f'R{tag}'.upper())
        role.permissions.set(Permission.objects.all())
        user = User.objects.create_user(f'user{tag}', password='pass-for-tests',
                                        first_name='Иван', last_name='Петров')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = company, dept
        profile.save()
        profile.roles.set([role])
        user = User.objects.get(pk=user.pk)

        project = Project.objects.create(name=f'ЖК {tag}', address='Адрес', company=company,
                                         price_currency='USD')
        building = Building.objects.create(project=project, name='BLOCK_1', floors_count=9)
        layout = Layout.objects.create(building=building, name='Планировка')
        Property.objects.bulk_create([
            Property(building=building, property_type='APARTMENT', unit_number=str(i), floor=1,
                     area=Decimal('40.00'), price=Decimal('10000.00'), layout=layout)
            for i in range(scale + 2)
        ])
        units = list(Property.objects.filter(building=building).order_by('pk'))

        account = BeneficiaryAccount.objects.create(name='Счёт', company=company)
        payment_type = PaymentType.objects.create(name='Взнос', company=company)
        ApplicationStatus.objects.create(company=company, name='Новая')

        # Клиенты: у каждого по два телефона — список берёт основной
        Client.objects.bulk_create([
            Client(full_name=f'Клиент {tag}-{i}', company=company, created_by=user,
                   passport_series='AA', passport_number=f'{2000000 + i}',
                   passport_issued_by='ИИБ', passport_issued_date=date(2020, 1, 15),
                   pinfl=f'{20000000000000 + i}')
            for i in range(scale)
        ])
        clients = list(Client.objects.filter(company=company).order_by('pk'))
        ClientPhoneNumber.objects.bulk_create(
            [ClientPhoneNumber(client=c, phone_number=f'+9989{c.pk:08d}') for c in clients]
            + [ClientPhoneNumber(client=c, phone_number=f'+9988{c.pk:08d}') for c in clients])

        head = clients[0]
        ClientLog.objects.bulk_create(
            [ClientLog(client=head, user=user, action=f'Действие {i}') for i in range(scale)])
        Meeting.objects.bulk_create(
            [Meeting(client=head, planned_date=timezone.now() + timedelta(days=1),
                     company=company, creator=user, executor=user) for _ in range(scale)])
        Application.objects.bulk_create([
            Application(client=clients[i % len(clients)], source='INTERNET', status='Новая',
                        company=company, created_by=user)
            for i in range(scale)
        ])
        application = Application.objects.filter(company=company).order_by('pk').first()
        ApplicationLog.objects.bulk_create(
            [ApplicationLog(application=application, user=user, action=f'Действие {i}')
             for i in range(scale)])

        # Сделки: у первой — график на `scale` платежей и журнал
        Deal.objects.bulk_create([
            Deal(company=company, client=clients[i % len(clients)], property=units[i],
                 created_by=user, status=Deal.DealStatus.IN_PROGRESS, currency='UZS',
                 initial_price=units[i].price, initial_price_per_sqm=Decimal('1'),
                 contract_price=units[i].price, contract_number=f'{tag}-{i}')
            for i in range(scale)
        ])
        deals = list(Deal.objects.filter(company=company).order_by('pk'))
        Property.objects.filter(pk__in=[d.property_id for d in deals]).update(
            status=Property.PropertyStatus.IN_DEAL)
        Payment.objects.bulk_create([
            Payment(deal=deals[0], client=deals[0].client, amount=Decimal('100.00'),
                    method='CASH', beneficiary_account=account, payment_type=payment_type,
                    due_date=date.today() + timedelta(days=30 * (n + 1)),
                    company=company, created_by=user, currency='UZS')
            for n in range(scale)
        ])
        DealLog.objects.bulk_create(
            [DealLog(deal=deals[0], user=user, action=f'Действие {i}') for i in range(scale)])

        # Брони: действующая на свободном объекте и очередь за ней
        free = units[scale]
        booking = Booking.objects.create(
            company=company, client=head, property=free, created_by=user,
            status=Booking.BookingStatus.ACTIVE, duration_days=3, start_date=timezone.now(),
            end_date=timezone.now() + timedelta(days=3), price=free.price, currency='UZS')
        Property.objects.filter(pk=free.pk).update(status=Property.PropertyStatus.BOOKING)
        BookingLog.objects.bulk_create(
            [BookingLog(booking=booking, user=user, action=f'Действие {i}') for i in range(scale)])
        for _ in range(scale):
            Booking.objects.create(company=company, client=head, property=free, created_by=user,
                                   status=Booking.BookingStatus.PENDING_QUEUE, duration_days=3,
                                   price=free.price, currency='UZS')

        return {
            'user': user, 'project': project, 'building': building, 'client': head,
            'deal': deals[0], 'booking': booking, 'application': application,
            'payment': Payment.objects.filter(deal=deals[0]).first(),
        }

    # ------------------------------------------------------------ замер

    def _queries(self, data, url_template):
        url = url_template.format(**{k: v.id for k, v in data.items() if hasattr(v, 'id')})
        client = APIClient()
        client.force_authenticate(data['user'])
        warmup = client.get(url)
        self.assertEqual(warmup.status_code, 200, f'{url}: {warmup.content[:300]}')
        with CaptureQueriesContext(connection) as captured:
            client.get(url)
        return len(captured.captured_queries)

    def assert_flat(self, url_template, hint):
        small = self._queries(self.small, url_template)
        large = self._queries(self.large, url_template)
        self.assertEqual(
            small, large,
            f'{url_template}: запросов {small} на {SMALL} записях и {large} на {LARGE}. '
            f'Число запросов выросло вместе с данными — {hint}',
        )

    # ------------------------------------------------------------ списки

    def test_clients_list(self):
        self.assert_flat('/api/clients/',
                         'основной телефон берётся запросом на каждого клиента')

    def test_applications_list(self):
        self.assert_flat('/api/applications/', 'заявка тянет связи по одной')

    def test_meetings_list(self):
        self.assert_flat('/api/meetings/',
                         'у встречи разворачивается клиент или журнал по одному')

    def test_deals_list(self):
        self.assert_flat('/api/deals/',
                         'str(Property) тянет дом и проект на каждую сделку')

    def test_bookings_list(self):
        self.assert_flat('/api/bookings/',
                         'расчётные даты или место в очереди считаются поштучно')

    def test_payments_list(self):
        self.assert_flat('/api/finances/payments/',
                         'телефон клиента или вложенная сделка берутся на каждый платёж')

    def test_tasks_list(self):
        self.assert_flat('/api/tasks/', 'у задачи считаются комментарии или подзадачи')

    # ------------------------------------------------------------ карточки

    def test_client_card(self):
        self.assert_flat('/api/clients/{client}/',
                         'встречи, заявки или журнал клиента тянут связи по одной')

    def test_application_card(self):
        self.assert_flat('/api/applications/{application}/',
                         'встречи заявки или журнал тянут связи по одной')

    def test_deal_card(self):
        self.assert_flat('/api/deals/{deal}/',
                         'график платежей или журнал сделки тянут связи по одной')

    def test_booking_card(self):
        self.assert_flat('/api/bookings/{booking}/',
                         'очередь брони или её журнал тянут связи по одной')

    def test_building_card(self):
        self.assert_flat('/api/projects/{project}/buildings/{building}/',
                         'занятость объектов считается на каждый объект '
                         '(см. apps/realty/test_catalog_queries.py)')

    def test_project_card(self):
        self.assert_flat('/api/projects/{project}/',
                         'карточка проекта разворачивает объекты домов')
