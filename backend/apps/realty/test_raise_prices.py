"""
Повторный подъём прайса командой `raise_prices`.

Главное, ради чего команда появилась: второй подъём должен считаться от
уже поднятой цены. У занятого объекта новая цена лежит в `pending_price`,
а в шаблоне Excel — старая `price`; умножив шаблон, застройщик получил бы
ровно ту цену, которая уже записана ожидающей, и второй подъём по
забронированным объектам не состоялся бы.
"""

import io
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from apps.realty.models import Building, Project, Property, PropertyLog
from apps.realty.services import release_property
from permissions.models import Company


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class RaisePricesTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name='Andijan', code='AND')
        self.project = Project.objects.create(name='Jahon bozori', address='А',
                                              company=self.company, price_currency='USD',
                                              deal_currency='UZS')
        self.building = Building.objects.create(project=self.project, name='BLOCK_1',
                                                floors_count=9)

    def unit(self, number, price, status, pending=None):
        return Property.objects.create(
            building=self.building, property_type=Property.PropertyType.APARTMENT,
            unit_number=number, floor=2, area=Decimal('54.30'),
            price=Decimal(price), status=status,
            pending_price=Decimal(pending) if pending is not None else None,
        )

    def raise_prices(self, percent=15, apply=True, **kwargs):
        buffer = io.StringIO()
        options = {'building': self.building.pk, 'percent': Decimal(str(percent)),
                   'stdout': buffer}
        if apply:
            options['apply'] = True
        options.update(kwargs)
        call_command('raise_prices', **options)
        return buffer.getvalue()

    # ─────────────────────────── основное ───────────────────────────

    def test_free_unit_gets_the_new_price_at_once(self):
        free = self.unit('А-1,01', '40000.00', Property.PropertyStatus.SELECTION)
        self.raise_prices()
        free.refresh_from_db()
        self.assertEqual(free.price, Decimal('46000.00'))
        self.assertIsNone(free.pending_price)

    def test_reserved_unit_is_free_enough_for_the_new_price(self):
        reserved = self.unit('А-1,02', '40000.00', Property.PropertyStatus.RESERVE)
        self.raise_prices()
        reserved.refresh_from_db()
        self.assertEqual(reserved.price, Decimal('46000.00'))

    def test_booked_unit_keeps_its_price_and_remembers_the_new_one(self):
        booked = self.unit('А-1,03', '40000.00', Property.PropertyStatus.BOOKING)
        self.raise_prices()
        booked.refresh_from_db()
        self.assertEqual(booked.price, Decimal('40000.00'))
        self.assertEqual(booked.pending_price, Decimal('46000.00'))

    def test_second_raise_counts_from_the_pending_price(self):
        """Ради этого команда и нужна: 40000 -> 46000 -> 52900, а не снова 46000."""
        booked = self.unit('А-1,03', '40000.00', Property.PropertyStatus.BOOKING,
                           pending='46000.00')
        output = self.raise_prices()

        booked.refresh_from_db()
        self.assertEqual(booked.price, Decimal('40000.00'))
        self.assertEqual(booked.pending_price, Decimal('52900.00'))
        self.assertIn('Основанием была ожидающая цена: 1', output)

    def test_released_unit_goes_back_to_sale_at_the_twice_raised_price(self):
        booked = self.unit('А-1,03', '40000.00', Property.PropertyStatus.BOOKING,
                           pending='46000.00')
        self.raise_prices()

        booked.refresh_from_db()
        release_property(booked, actor=None, reason='бронь снята')
        booked.refresh_from_db()
        self.assertEqual(booked.status, Property.PropertyStatus.SELECTION)
        self.assertEqual(booked.price, Decimal('52900.00'))
        self.assertIsNone(booked.pending_price)

    def test_sold_unit_is_raised_by_default(self):
        """
        Ради этого статус и включён по умолчанию.

        Цена проданного объекта не меняется — она зафиксирована договором, —
        но ожидающая записывается: без неё расторжение вернуло бы объект
        в продажу по цене до подъёма.
        """
        sold = self.unit('А-1,05', '100000.00', Property.PropertyStatus.SOLD)
        self.raise_prices()
        sold.refresh_from_db()
        self.assertEqual(sold.price, Decimal('100000.00'))
        self.assertEqual(sold.pending_price, Decimal('115000.00'))

    def test_terminated_deal_returns_the_unit_at_the_raised_price(self):
        sold = self.unit('А-1,05', '100000.00', Property.PropertyStatus.SOLD)
        self.raise_prices()

        sold.refresh_from_db()
        release_property(sold, actor=None, reason='договор расторгнут')
        sold.refresh_from_db()
        self.assertEqual(sold.status, Property.PropertyStatus.SELECTION)
        self.assertEqual(sold.price, Decimal('115000.00'))
        self.assertIsNone(sold.pending_price)

    def test_sold_unit_can_be_excluded_on_purpose(self):
        sold = self.unit('А-1,05', '100000.00', Property.PropertyStatus.SOLD)
        free = self.unit('А-1,09', '40000.00', Property.PropertyStatus.SELECTION)
        self.raise_prices(statuses=['SELECTION', 'RESERVE', 'BOOKING', 'IN_DEAL'])
        sold.refresh_from_db()
        free.refresh_from_db()
        self.assertIsNone(sold.pending_price)
        self.assertEqual(free.price, Decimal('46000.00'))

    # ─────────────────────────── частности ───────────────────────────

    def test_kopecks_are_kept(self):
        unit = self.unit('А-1,06', '129425.00', Property.PropertyStatus.SELECTION)
        self.raise_prices()
        unit.refresh_from_db()
        self.assertEqual(unit.price, Decimal('148838.75'))

    def test_placeholder_price_is_reported(self):
        self.unit('А-1,07', '1.00', Property.PropertyStatus.RESERVE)
        output = self.raise_prices()
        self.assertIn('объектов с ценой ниже', output)
        self.assertIn('А-1,07', output)

    def test_placeholder_price_can_be_skipped(self):
        cheap = self.unit('А-1,07', '1.00', Property.PropertyStatus.RESERVE)
        normal = self.unit('А-1,08', '40000.00', Property.PropertyStatus.SELECTION)
        self.raise_prices(skip_below=Decimal('1000'))
        cheap.refresh_from_db()
        normal.refresh_from_db()
        self.assertEqual(cheap.price, Decimal('1.00'))
        self.assertEqual(normal.price, Decimal('46000.00'))

    def test_dry_run_changes_nothing(self):
        free = self.unit('А-1,01', '40000.00', Property.PropertyStatus.SELECTION)
        booked = self.unit('А-1,03', '40000.00', Property.PropertyStatus.BOOKING)
        output = self.raise_prices(apply=False)

        free.refresh_from_db()
        booked.refresh_from_db()
        self.assertEqual(free.price, Decimal('40000.00'))
        self.assertIsNone(booked.pending_price)
        self.assertIn('Новая цена записана: 2', output)
        self.assertIn('Ничего не изменено', output)

    def test_every_change_is_written_to_the_log(self):
        self.unit('А-1,01', '40000.00', Property.PropertyStatus.SELECTION)
        self.raise_prices()
        actions = [log.action for log in PropertyLog.objects.all()]
        self.assertTrue(any('Подъём прайса на 15%' in a for a in actions), actions)
        self.assertTrue(any('Цена из прайса применена' in a for a in actions), actions)

    def test_units_of_another_building_are_not_touched(self):
        other_building = Building.objects.create(project=self.project, name='BLOCK_2',
                                                 floors_count=9)
        stranger = Property.objects.create(
            building=other_building, property_type=Property.PropertyType.APARTMENT,
            unit_number='Б-1,01', floor=1, area=Decimal('50.00'),
            price=Decimal('40000.00'), status=Property.PropertyStatus.SELECTION)
        self.raise_prices()
        stranger.refresh_from_db()
        self.assertEqual(stranger.price, Decimal('40000.00'))

    def test_whole_project_can_be_raised(self):
        other_building = Building.objects.create(project=self.project, name='BLOCK_2',
                                                 floors_count=9)
        stranger = Property.objects.create(
            building=other_building, property_type=Property.PropertyType.APARTMENT,
            unit_number='Б-1,01', floor=1, area=Decimal('50.00'),
            price=Decimal('40000.00'), status=Property.PropertyStatus.SELECTION)
        buffer = io.StringIO()
        call_command('raise_prices', project=self.project.pk, percent=Decimal('15'),
                     apply=True, stdout=buffer)
        stranger.refresh_from_db()
        self.assertEqual(stranger.price, Decimal('46000.00'))

    def test_running_twice_raises_twice(self):
        """Команда не идемпотентна намеренно: это повышение, а не выравнивание."""
        free = self.unit('А-1,01', '40000.00', Property.PropertyStatus.SELECTION)
        self.raise_prices()
        self.raise_prices()
        free.refresh_from_db()
        self.assertEqual(free.price, Decimal('52900.00'))

    # ─────────────────────────── отказы ───────────────────────────

    def test_unknown_building_stops_the_command(self):
        with self.assertRaises(CommandError):
            self.raise_prices(building=99999)

    def test_unknown_status_stops_the_command(self):
        unit = self.unit('А-1,01', '40000.00', Property.PropertyStatus.SELECTION)
        with self.assertRaises(CommandError):
            self.raise_prices(statuses=['ПРОДАНО'])
        unit.refresh_from_db()
        self.assertEqual(unit.price, Decimal('40000.00'))

    def test_scope_is_required(self):
        with self.assertRaises(CommandError):
            call_command('raise_prices', percent=Decimal('15'), stdout=io.StringIO())
