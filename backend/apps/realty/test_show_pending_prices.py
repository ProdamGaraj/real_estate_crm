"""
Обзор ожидающих цен.

Новая цена занятого объекта лежит в `pending_price` и применяется при
освобождении. По экрану это не проверить: карточка показывает ожидающую
цену только в блоке очереди брони, а обещание заказчику — «при отказе
объект вернётся в продажу уже по новой цене» — касается сотен объектов.
"""

import io
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from apps.realty.models import Building, Project, Property
from permissions.models import Company


@override_settings(
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
)
class ShowPendingPricesTests(TestCase):

    def setUp(self):
        self.company = Company.objects.create(name='Компания', code='PEND')
        self.project = Project.objects.create(
            name='Джахон Бозор', address='Андижан', company=self.company,
            price_currency='USD')
        self.building = Building.objects.create(project=self.project, name='BLOCK_1',
                                                floors_count=3)

    def unit(self, number, status, price, pending=None):
        return Property.objects.create(
            building=self.building, property_type='COMMERCIAL', unit_number=number,
            floor=1, area=Decimal('30.00'), price=Decimal(price), status=status,
            pending_price=Decimal(pending) if pending is not None else None)

    def run_report(self, *args):
        out = io.StringIO()
        call_command('show_pending_prices', *args, stdout=out)
        return out.getvalue()

    def test_booked_units_with_a_waiting_price_are_listed(self):
        self.unit('Б-1,36', 'BOOKING', '30000', '34500')
        self.unit('Б-1,37', 'BOOKING', '30000', '34500')

        report = self.run_report('--building', str(self.building.id), '--status', 'BOOKING')

        self.assertIn('Б-1,36', report)
        self.assertIn('34500', report)
        self.assertIn('Занятых объектов: 2, из них с ожидающей ценой: 2', report)

    def test_occupied_units_without_a_waiting_price_are_flagged(self):
        self.unit('Б-1,36', 'BOOKING', '30000', '34500')
        self.unit('В-1,10', 'SOLD', '30000')
        self.unit('В-1,11', 'IN_DEAL', '30000')

        report = self.run_report('--building', str(self.building.id))

        self.assertIn('Занятых объектов: 3, из них с ожидающей ценой: 1', report)
        self.assertIn('У 2 занятых объектов ожидающей цены нет', report)

    def test_missing_lists_exactly_those_units(self):
        self.unit('Б-1,36', 'BOOKING', '30000', '34500')
        self.unit('В-1,10', 'SOLD', '30000')

        report = self.run_report('--building', str(self.building.id), '--missing')

        self.assertIn('В-1,10', report)
        self.assertNotIn('Б-1,36', report.split('без ожидающей цены')[1])

    def test_free_units_are_not_counted_as_occupied(self):
        self.unit('Б-1,40', 'SELECTION', '30000')

        report = self.run_report('--building', str(self.building.id))

        self.assertIn('Занятых объектов: 0', report)
        self.assertNotIn('ожидающей цены нет', report)

    def test_totals_show_what_the_price_list_would_gain(self):
        self.unit('Б-1,36', 'BOOKING', '30000', '34500')
        self.unit('Б-1,37', 'BOOKING', '20000', '23000')

        report = self.run_report('--building', str(self.building.id))

        self.assertIn('50000.00 USD', report)
        self.assertIn('57500.00 USD', report)
        self.assertIn('+7500.00 USD', report)

    def test_report_changes_nothing(self):
        prop = self.unit('Б-1,36', 'BOOKING', '30000', '34500')

        self.run_report('--building', str(self.building.id))

        prop.refresh_from_db()
        self.assertEqual(prop.price, Decimal('30000'))
        self.assertEqual(prop.pending_price, Decimal('34500'))

    def test_scope_is_required(self):
        with self.assertRaises(CommandError):
            call_command('show_pending_prices', stdout=io.StringIO())

    def test_project_scope_covers_every_building(self):
        other = Building.objects.create(project=self.project, name='BLOCK_2', floors_count=2)
        Property.objects.create(
            building=other, property_type='COMMERCIAL', unit_number='Г-2,195',
            floor=2, area=Decimal('25.00'), price=Decimal('25000'),
            status='BOOKING', pending_price=Decimal('28750'))
        self.unit('Б-1,36', 'BOOKING', '30000', '34500')

        report = self.run_report('--project', str(self.project.id))

        self.assertIn('Г-2,195', report)
        self.assertIn('Б-1,36', report)
