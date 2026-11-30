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

    # --- предпросмотр: применится ли цена при снятии брони ---------------

    def booking(self, prop, status, client, start=None, days=5):
        from datetime import timedelta

        from django.utils import timezone

        from apps.deals.models import Booking

        start = start or timezone.now()
        return Booking.objects.create(
            company=self.company, client=client, property=prop,
            duration_days=days, start_date=start, end_date=start + timedelta(days=days),
            price=prop.price, currency='USD', status=status)

    def make_client(self, name='Клиент'):
        from apps.crm.models import Client

        return Client.objects.create(full_name=name, company=self.company)

    def test_single_booking_releases_the_unit_and_applies_the_price(self):
        from apps.deals.models import Booking

        prop = self.unit('Б-1,36', 'BOOKING', '30000', '34500')
        self.booking(prop, Booking.BookingStatus.ACTIVE, self.make_client())

        report = self.run_report('--building', str(self.building.id), '--on-release')

        self.assertIn('цена применится, объект вернётся в «Подбор»', report)
        self.assertIn('Применится при освобождении: 1', report)

    def test_queue_behind_the_booking_still_applies_the_price_first(self):
        from apps.deals.models import Booking

        prop = self.unit('Б-1,36', 'BOOKING', '30000', '34500')
        self.booking(prop, Booking.BookingStatus.ACTIVE, self.make_client('Первый'))
        self.booking(prop, Booking.BookingStatus.PENDING_QUEUE, self.make_client('Второй'))

        report = self.run_report('--building', str(self.building.id), '--on-release')

        self.assertIn('цена применится, затем активируется следующая бронь', report)
        self.assertIn('в очереди 1', report)
        self.assertIn('Применится при освобождении: 1', report)

    def test_unit_held_by_a_deal_keeps_waiting(self):
        from decimal import Decimal

        from django.utils import timezone

        from apps.deals.models import Deal

        prop = self.unit('Б-1,37', 'IN_DEAL', '30000', '34500')
        deal = Deal.objects.create(
            company=self.company, client=self.make_client(), property=prop,
            initial_price=Decimal('30000'), initial_price_per_sqm=Decimal('1000'),
            contract_number='Д-1', contract_date=timezone.localdate())

        report = self.run_report('--building', str(self.building.id), '--on-release')

        self.assertIn(f'объект держит сделка №{deal.id}', report)
        self.assertIn('Останется ждать дальше: 1', report)

    def test_preview_changes_nothing(self):
        from apps.deals.models import Booking

        prop = self.unit('Б-1,36', 'BOOKING', '30000', '34500')
        self.booking(prop, Booking.BookingStatus.ACTIVE, self.make_client())

        self.run_report('--building', str(self.building.id), '--on-release')

        prop.refresh_from_db()
        self.assertEqual(prop.price, Decimal('30000'))
        self.assertEqual(prop.pending_price, Decimal('34500'))
        self.assertEqual(prop.status, 'BOOKING')

    def test_cancelling_the_booking_really_applies_the_price(self):
        # Предпросмотр обещает — проверяем, что так и происходит
        from apps.deals.booking import resettle_property
        from apps.deals.models import Booking

        prop = self.unit('Б-1,36', 'BOOKING', '30000', '34500')
        booking = self.booking(prop, Booking.BookingStatus.ACTIVE, self.make_client())

        Booking.objects.filter(pk=booking.pk).update(
            status=Booking.BookingStatus.CANCELLED)
        resettle_property(prop)

        prop.refresh_from_db()
        self.assertEqual(prop.price, Decimal('34500'))
        self.assertIsNone(prop.pending_price)
        self.assertEqual(prop.status, 'SELECTION')
