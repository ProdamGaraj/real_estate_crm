"""
Быстрая сборка строк списка платежей отдаёт ровно то же, что сериализатор.

Список «Финансы» собирается не через DRF, а из `values()` (см.
payment_rows.py): так он не создаёт шесть объектов модели на каждую строку.
Цена такого решения — форматы значений написаны руками, поэтому они сверяются
с `PaymentRowSerializer` поле в поле. Если расходится — значит быстрый путь
начал врать, и это важнее любой экономии времени.

Здесь же проверяется постраничная выдача и сортировка на стороне сервера:
без устойчивого порядка платежи с одинаковым сроком повторялись бы на
соседних страницах, а без серверной сортировки щелчок по заголовку столбца
сортировал бы только видимую страницу.
"""

import io
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.crm.models import Client
from apps.deals.models import Deal
from apps.finances.models import BeneficiaryAccount, Payment, PaymentType
from apps.finances.payment_rows import format_payment_rows, payment_row_values
from apps.finances.serializers import PaymentRowSerializer
from apps.realty.models import Building, Project, Property
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PaymentRowsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.company = Company.objects.create(name='Касса', code='CASH', deal_currency='UZS',
                                             supported_currencies=['UZS', 'USD'])
        dept = Department.objects.create(company=cls.company, name='Отдел', code='D1')
        role = Role.objects.create(name='Все права', code='CASH_ALL')
        role.permissions.set(Permission.objects.all())

        # Сотрудник с ФИО и сотрудник без него: во втором случае показывается логин
        cls.user = cls._employee('kassir', dept, role, 'Шохиста', 'Каримова')
        cls.nameless = cls._employee('nameless', dept, role, '', '')

        project = Project.objects.create(name='ЖК', address='А', company=cls.company,
                                         price_currency='USD')
        building = Building.objects.create(project=project, name='B1', floors_count=9)
        account = BeneficiaryAccount.objects.create(name='Счёт', company=cls.company)
        payment_type = PaymentType.objects.create(name='Первый взнос', company=cls.company)

        client = Client.objects.create(
            full_name='Клиент Один', company=cls.company, created_by=cls.user,
            passport_series='AA', passport_number='1234567', passport_issued_by='ИИБ',
            passport_issued_date=date(2020, 1, 15), pinfl='1' * 14)
        unit = Property.objects.create(building=building, property_type='APARTMENT',
                                       unit_number='1', floor=1, area=Decimal('40'),
                                       price=Decimal('10000'))
        deal = Deal.objects.create(company=cls.company, client=client, property=unit,
                                   created_by=cls.user, status=Deal.DealStatus.IN_PROGRESS,
                                   currency='UZS', initial_price=Decimal('10000'),
                                   initial_price_per_sqm=Decimal('1'),
                                   contract_price=Decimal('10000'), contract_number='D-1')

        today = date.today()
        # Разные сочетания: с сделкой и без, с типом и без, разные валюты,
        # «круглая» сумма и сумма с копейками, оба вида сотрудников
        Payment.objects.create(deal=deal, client=client, amount=Decimal('1234567.89'),
                               method='CASH', beneficiary_account=account,
                               payment_type=payment_type, due_date=today,
                               company=cls.company, created_by=cls.user,
                               responsible_employee=cls.user, currency='UZS')
        Payment.objects.create(deal=None, client=client, amount=Decimal('1000'),
                               method='CASHLESS', beneficiary_account=account,
                               payment_type=None, due_date=today - timedelta(days=1),
                               company=cls.company, created_by=cls.nameless,
                               responsible_employee=None, currency='USD')
        # Две записи с одинаковым сроком — проверка устойчивого порядка страниц
        for _n in range(6):
            Payment.objects.create(deal=deal, client=client, amount=Decimal('10.50'),
                                   method='CASH', beneficiary_account=account,
                                   payment_type=payment_type,
                                   due_date=today + timedelta(days=5),
                                   company=cls.company, created_by=cls.user,
                                   responsible_employee=cls.user, currency='UZS')

        # Второй клиент и второй тип платежа: без них сортировка по названию
        # связанной таблицы — сплошная ничья и ничего не проверяет
        other_client = Client.objects.create(
            full_name='Аббос Абдуллаев', company=cls.company, created_by=cls.user,
            passport_series='BB', passport_number='7654321', passport_issued_by='ИИБ',
            passport_issued_date=date(2019, 3, 10), pinfl='2' * 14)
        other_type = PaymentType.objects.create(name='Аванс', company=cls.company)
        Payment.objects.create(deal=None, client=other_client, amount=Decimal('500.00'),
                               method='CASH', beneficiary_account=account,
                               payment_type=other_type, due_date=today + timedelta(days=2),
                               company=cls.company, created_by=cls.user,
                               responsible_employee=cls.user, currency='UZS')

    @classmethod
    def _employee(cls, username, dept, role, first, last):
        user = User.objects.create_user(username, password='pass-for-tests',
                                        first_name=first, last_name=last)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = cls.company, dept
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def api(self):
        client = APIClient()
        client.force_authenticate(self.user)
        return client

    # ------------------------------------------------------- совпадение

    def test_fast_rows_match_serializer_field_by_field(self):
        """Быстрая сборка и DRF дают одинаковые строки."""
        queryset = Payment.objects.order_by('-due_date', '-id')
        fast = format_payment_rows(payment_row_values(queryset))
        slow = PaymentRowSerializer(queryset, many=True).data

        self.assertEqual(len(fast), len(slow))
        self.assertEqual(len(fast), Payment.objects.count())
        for fast_row, slow_row in zip(fast, slow, strict=True):
            self.assertEqual(set(fast_row), set(slow_row), 'разный набор полей')
            for field in slow_row:
                self.assertEqual(
                    fast_row[field], slow_row[field],
                    f"поле '{field}' разошлось: быстрый путь {fast_row[field]!r}, "
                    f"сериализатор {slow_row[field]!r}",
                )

    def test_amount_is_string_with_two_decimals(self):
        """Сумма — строка с копейками: клиентская часть форматирует её сама."""
        rows = {r['id']: r for r in format_payment_rows(payment_row_values(Payment.objects.all()))}
        amounts = {r['amount'] for r in rows.values()}
        self.assertIn('1234567.89', amounts)
        self.assertIn('1000.00', amounts)
        self.assertIn('10.50', amounts)

    def test_employee_name_falls_back_to_login(self):
        rows = format_payment_rows(payment_row_values(
            Payment.objects.filter(created_by=self.nameless)))
        self.assertEqual(rows[0]['created_by'], 'nameless')
        self.assertIsNone(rows[0]['responsible_employee'], 'пустой сотрудник — это None')
        self.assertIsNone(rows[0]['deal'], 'платёж без сделки')
        self.assertIsNone(rows[0]['payment_type'], 'платёж без типа')

    # ------------------------------------------------------- выдача

    def test_without_page_returns_everything(self):
        """Старое поведение сохранено: без ?page отдаётся весь список."""
        response = self.api().get('/api/finances/payments/')
        self.assertEqual(response.status_code, 200)
        self.assertIsInstance(response.data, list)
        self.assertEqual(len(response.data), Payment.objects.count())

    def test_pagination_splits_without_losing_or_repeating(self):
        total = Payment.objects.count()
        seen, page = [], 1
        while True:
            response = self.api().get(f'/api/finances/payments/?page={page}&page_size=3')
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data['count'], total)
            seen.extend(row['id'] for row in response.data['results'])
            if not response.data['next']:
                break
            page += 1
            self.assertLess(page, 20, 'страницы не кончаются')
        self.assertEqual(len(seen), total, 'строк по страницам меньше или больше, чем всего')
        self.assertEqual(len(set(seen)), total, 'строки повторяются между страницами')

    def test_ordering_applies_to_whole_selection(self):
        """Сортировка серверная: первая страница — самые дорогие платежи."""
        response = self.api().get(
            '/api/finances/payments/?page=1&page_size=2&ordering=-amount')
        self.assertEqual(response.status_code, 200)
        amounts = [Decimal(row['amount']) for row in response.data['results']]
        self.assertEqual(amounts, sorted(amounts, reverse=True))
        self.assertEqual(amounts[0], Decimal('1234567.89'),
                         'на первой странице должен быть самый крупный платёж')

    def test_ordering_by_related_field(self):
        """
        Сортировка по полям связанных таблиц (клиент, тип платежа).

        Эти имена передаёт таблица на экране: столбцы «Клиент» и «Тип
        платежа» сортируются по названию. Неразрешённое имя DRF молча
        игнорирует, поэтому проверяем, что порядок действительно меняется.
        """
        cases = [
            ('client__full_name', lambda row: (row['client'] or {}).get('full_name')),
            ('payment_type__name', lambda row: row['payment_type']),
        ]
        for field, value_of in cases:
            with self.subTest(field=field):
                ascending = self.api().get(
                    f'/api/finances/payments/?page=1&page_size=50&ordering={field}')
                descending = self.api().get(
                    f'/api/finances/payments/?page=1&page_size=50&ordering=-{field}')
                self.assertEqual(ascending.status_code, 200)
                self.assertEqual(descending.status_code, 200)

                # Пустые значения пропускаем: SQLite ставит NULL в начало
                # возрастающего порядка, PostgreSQL — в конец. Продукту это
                # безразлично, а тест иначе зависел бы от того, на чём запущен
                forward = [v for v in (value_of(r) for r in ascending.data['results']) if v]
                backward = [v for v in (value_of(r) for r in descending.data['results']) if v]

                self.assertEqual(sorted(forward), forward,
                                 f'по возрастанию {field} порядок не соблюдён — '
                                 f'поле не принято в ordering_fields')
                self.assertEqual(sorted(backward, reverse=True), backward,
                                 f'по убыванию {field} порядок не соблюдён')
                self.assertGreater(len(set(forward)), 1,
                                   'в выборке должно быть больше одного значения, '
                                   'иначе сортировка ничего не проверяет')

    def test_filters_still_apply(self):
        response = self.api().get('/api/finances/payments/?page=1&page_size=50&status=PENDING')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['results'])
        self.assertTrue(all(row['status'] == 'PENDING' for row in response.data['results']))
