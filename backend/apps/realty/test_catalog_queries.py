"""
Страницы проекта и дома не должны обращаться к базе на каждый объект.

Карточка проекта, список домов и карточка дома разворачивали занятость
(сделка, бронь, очередь, ожидаемый возврат) отдельным запросом на каждый
объект. В доме на 900 объектов — около 2700 запросов на один ответ, и обе
страницы открывались десятки секунд, причём страница проекта запрашивала
эти данные дважды и не показывала их вообще.

Тесты проверяют не абсолютное число запросов, а главное свойство: оно не
растёт вместе с числом объектов в доме. Так проверка не ломается от
безобидных правок и ловит именно возврат запроса «на каждый объект».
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

from apps.crm.models import Client
from apps.deals.models import Booking, Deal
from apps.realty.models import Building, Layout, Project, Property
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class CatalogQueryCountTests(TestCase):
    """Число запросов к базе не зависит от числа объектов в доме."""

    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.company = Company.objects.create(name='Застройщик', code='DEV', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.dept = Department.objects.create(company=self.company, name='Отдел', code='D1')
        self.project = Project.objects.create(name='ЖК', address='Адрес', company=self.company,
                                              price_currency='USD')
        role = Role.objects.create(name='Полные права', code='ALL')
        role.permissions.set(Permission.objects.all())
        user = User.objects.create_user('catalog', password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = self.company, self.dept
        profile.save()
        profile.roles.set([role])
        self.user = User.objects.get(pk=user.pk)
        self.client_obj = Client.objects.create(
            full_name='Клиент', company=self.company, created_by=self.user,
            passport_series='AA', passport_number='1234567', passport_issued_by='ИИБ',
            passport_issued_date=date(2020, 1, 15), pinfl='12345678901234',
        )

    # --- Подготовка данных ---

    def _building_with_units(self, name, units):
        """Дом с заданным числом объектов: часть занята бронью и сделкой."""
        building = Building.objects.create(project=self.project, name=name, floors_count=9)
        layout = Layout.objects.create(building=building, name=f'Планировка {name}')
        Property.objects.bulk_create([
            Property(building=building, property_type='APARTMENT', unit_number=str(i),
                     floor=(i % 9) + 1, area=Decimal('42.00'), price=Decimal('50000.00'),
                     layout=layout)
            for i in range(units)
        ])
        created = list(Property.objects.filter(building=building).order_by('pk'))
        # Занятость: каждый десятый объект в сделке, каждый седьмой — в брони
        # с очередью. Иначе поля занятости возвращали бы None и запросы за
        # ними можно было бы потерять незаметно
        for unit in created[::10]:
            unit.status = Property.PropertyStatus.IN_DEAL
            unit.save(update_fields=['status'])
            Deal.objects.create(company=self.company, client=self.client_obj, property=unit,
                                created_by=self.user, status=Deal.DealStatus.IN_PROGRESS,
                                currency='UZS', initial_price=unit.price,
                                initial_price_per_sqm=Decimal('1'), contract_price=unit.price)
        for unit in created[3::7]:
            if unit.status != Property.PropertyStatus.SELECTION:
                continue
            unit.status = Property.PropertyStatus.BOOKING
            unit.save(update_fields=['status'])
            Booking.objects.create(company=self.company, client=self.client_obj, property=unit,
                                   created_by=self.user, status=Booking.BookingStatus.ACTIVE,
                                   duration_days=3, start_date=timezone.now(),
                                   end_date=timezone.now() + timedelta(days=3),
                                   price=unit.price, currency='UZS')
            Booking.objects.create(company=self.company, client=self.client_obj, property=unit,
                                   created_by=self.user, duration_days=3,
                                   status=Booking.BookingStatus.PENDING_QUEUE,
                                   price=unit.price, currency='UZS')
        return building

    def _api(self):
        client = APIClient()
        client.force_authenticate(self.user)
        return client

    def _queries_for(self, url):
        """Сколько запросов стоит ответ. Первый вызов — прогрев кеша прав."""
        client = self._api()
        warmup = client.get(url)
        self.assertEqual(warmup.status_code, 200, warmup.content[:500])
        with CaptureQueriesContext(connection) as ctx:
            client.get(url)
        return len(ctx.captured_queries)

    # --- Проверки ---

    def test_building_detail_queries_do_not_grow_with_units(self):
        small = self._building_with_units('Малый', 10)
        large = self._building_with_units('Большой', 150)

        small_queries = self._queries_for(
            f'/api/projects/{self.project.id}/buildings/{small.id}/')
        large_queries = self._queries_for(
            f'/api/projects/{self.project.id}/buildings/{large.id}/')

        self.assertEqual(
            small_queries, large_queries,
            f'Карточка дома запрашивает базу на каждый объект: {small_queries} запросов '
            f'на 10 объектов против {large_queries} на 150. Занятость объектов должна '
            f'загружаться на весь список сразу (PropertyOccupancyListSerializer).',
        )

    def test_buildings_list_does_not_serialize_units(self):
        self._building_with_units('Малый', 10)
        small_queries = self._queries_for(f'/api/projects/{self.project.id}/buildings/')
        self._building_with_units('Большой', 150)
        large_queries = self._queries_for(f'/api/projects/{self.project.id}/buildings/')

        self.assertEqual(
            small_queries, large_queries,
            'Список домов проекта снова разворачивает объекты каждого дома: '
            'таблице на странице проекта нужны только поля самого дома.',
        )

    def test_project_detail_does_not_serialize_units(self):
        self._building_with_units('Малый', 10)
        small_queries = self._queries_for(f'/api/projects/{self.project.id}/')
        self._building_with_units('Большой', 150)
        large_queries = self._queries_for(f'/api/projects/{self.project.id}/')

        self.assertEqual(
            small_queries, large_queries,
            'Карточка проекта снова разворачивает объекты всех домов: '
            'страница проекта их не показывает.',
        )

    def test_building_detail_still_reports_occupancy(self):
        """Пакетная загрузка занятости не изменила содержимое ответа."""
        building = self._building_with_units('Проверка', 30)
        response = self._api().get(
            f'/api/projects/{self.project.id}/buildings/{building.id}/')
        self.assertEqual(response.status_code, 200)
        units = {item['unit_number']: item for item in response.data['properties']}
        self.assertEqual(len(units), 30)

        in_deal = [u for u in units.values() if u['status'] == 'IN_DEAL']
        booked = [u for u in units.values() if u['status'] == 'BOOKING']
        self.assertTrue(in_deal, 'в выборке нет объектов в сделке')
        self.assertTrue(booked, 'в выборке нет забронированных объектов')

        for unit in in_deal:
            self.assertIsNotNone(unit['active_deal_id'], unit)
            self.assertIsNone(unit['active_booking_id'], unit)
        for unit in booked:
            self.assertIsNotNone(unit['active_booking_id'], unit)
            self.assertIsNotNone(unit['booking_end_date'], unit)
            self.assertEqual(unit['booking_queue_length'], 1, unit)
            self.assertIsNone(unit['active_deal_id'], unit)

        free = [u for u in units.values() if u['status'] == 'SELECTION']
        for unit in free:
            self.assertIsNone(unit['active_deal_id'], unit)
            self.assertIsNone(unit['active_booking_id'], unit)
            self.assertEqual(unit['booking_queue_length'], 0, unit)
            self.assertIsNone(unit['pending_refund_deal_id'], unit)

        # Валюта прайса и планировка на месте: их поля тоже брались по одному
        self.assertTrue(all(u['price_currency'] == 'USD' for u in units.values()))
        self.assertTrue(all(u['layout'] and u['layout']['name'] for u in units.values()))
