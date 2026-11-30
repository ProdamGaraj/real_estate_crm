# -*- coding: utf-8 -*-
"""
Какие объекты ждут новую цену.

Цена занятого объекта не меняется сразу: новая цена из прайса ложится
в `pending_price` и применяется, когда объект освобождается — снята бронь,
отменена или расторгнута сделка. Пока объект занят, в карточке видна старая
цена, и проверить «а новая-то проставлена?» по экрану нельзя: карточка
показывает ожидающую цену только в блоке очереди брони.

Команда ничего не меняет — только показывает.

    python manage.py show_pending_prices --building 26
    python manage.py show_pending_prices --project 4 --status BOOKING
    python manage.py show_pending_prices --building 26 --missing
"""

import collections
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

from apps.realty.models import Building, Project, Property

# Статусы, при которых объект занят: ожидающая цена применится, когда он
# освободится
OCCUPIED = ('BOOKING', 'IN_DEAL', 'SOLD', 'RESERVE')


class Command(BaseCommand):
    help = 'Показывает объекты с ожидающей ценой (ничего не меняет)'

    def add_arguments(self, parser):
        parser.add_argument('--building', type=int, help='ID дома')
        parser.add_argument('--project', type=int, help='ID проекта')
        parser.add_argument('--status', help='Только объекты в этом статусе, например BOOKING')
        parser.add_argument('--missing', action='store_true',
                            help='Показать занятые объекты БЕЗ ожидающей цены')
        parser.add_argument('--on-release', action='store_true',
                            help='Что будет с ценой, когда объект освободится')
        parser.add_argument('--limit', type=int, default=60,
                            help='Сколько строк печатать (по умолчанию 60)')

    def handle(self, *args, **options):
        objects = self._scope(options)
        status = (options['status'] or '').upper()
        if status:
            objects = objects.filter(status=status)

        objects = list(objects.select_related('building__project').order_by('unit_number'))
        if not objects:
            self.stdout.write(self.style.WARNING('Под условие не подошёл ни один объект.'))
            return

        currency = objects[0].building.project.price_currency
        self.stdout.write(f'Объектов под условие: {len(objects)}, валюта прайса {currency}')

        waiting = [p for p in objects if p.pending_price is not None]
        self._summary(objects, waiting)

        if options['missing']:
            self._print_missing(objects, options['limit'])
        elif options['on_release']:
            self._print_on_release(waiting, options['limit'])
        else:
            self._print_waiting(waiting, options['limit'], currency)

    def _scope(self, options):
        if options['building']:
            house = Building.objects.filter(pk=options['building']).first()
            if house is None:
                raise CommandError(f"Дом {options['building']} не найден.")
            return Property.objects.filter(building=house)
        if options['project']:
            project = Project.objects.filter(pk=options['project']).first()
            if project is None:
                raise CommandError(f"Проект {options['project']} не найден.")
            return Property.objects.filter(building__project=project)
        raise CommandError('Укажите --building или --project.')

    def _summary(self, objects, waiting):
        by_status = collections.Counter(p.status for p in objects)
        with_pending = collections.Counter(p.status for p in waiting)

        self.stdout.write('')
        self.stdout.write('=== по статусам ===')
        self.stdout.write('  %-12s %8s %12s %12s' % ('статус', 'всего', 'ждут цену', 'без цены'))
        for value, total in sorted(by_status.items()):
            pending = with_pending.get(value, 0)
            line = '  %-12s %8s %12s %12s' % (value, total, pending, total - pending)
            if value in OCCUPIED and pending < total:
                self.stdout.write(self.style.WARNING(line))
            else:
                self.stdout.write(line)

        occupied = [p for p in objects if p.status in OCCUPIED]
        occupied_waiting = [p for p in occupied if p.pending_price is not None]
        self.stdout.write('')
        self.stdout.write(
            f'Занятых объектов: {len(occupied)}, из них с ожидающей ценой: '
            f'{len(occupied_waiting)}'
        )
        if occupied and len(occupied_waiting) < len(occupied):
            self.stdout.write(self.style.WARNING(
                f'  У {len(occupied) - len(occupied_waiting)} занятых объектов ожидающей цены '
                f'нет: при освобождении они вернутся в продажу по текущей цене.'
            ))

    def _print_waiting(self, waiting, limit, currency):
        if not waiting:
            self.stdout.write('')
            self.stdout.write(self.style.WARNING('Ожидающих цен нет ни у одного объекта.'))
            return

        self.stdout.write('')
        self.stdout.write('=== объекты с ожидающей ценой ===')
        self.stdout.write('  %-12s %-10s %16s %16s  %s'
                          % ('объект', 'статус', 'цена сейчас', 'ожидающая', 'проставлена'))
        for prop in waiting[:limit]:
            moment = (prop.pending_price_set_at.strftime('%d.%m.%Y')
                      if prop.pending_price_set_at else '—')
            self.stdout.write('  %-12s %-10s %16s %16s  %s' % (
                prop.unit_number, prop.status, prop.price, prop.pending_price, moment))
        if len(waiting) > limit:
            self.stdout.write(f'  … и ещё {len(waiting) - limit}')

        every_now = sum((p.price or Decimal(0) for p in waiting), Decimal(0))
        every_next = sum((p.pending_price for p in waiting), Decimal(0))
        self.stdout.write('')
        self.stdout.write(f'Сумма по показанным объектам сейчас:    {every_now} {currency}')
        self.stdout.write(f'Станет после применения ожидающих цен:  {every_next} {currency}')
        self.stdout.write(f'Разница:                                '
                          f'{every_next - every_now:+} {currency}')

    def _print_on_release(self, waiting, limit):
        """
        Что произойдёт с ценой, когда объект освободится.

        Повторяет ветвление `resettle_property`, ничего не меняя: по
        каждому занятому объекту с ожидающей ценой видно, применится она
        при снятии брони или объект останется занятым.
        """
        from apps.deals.booking import booking_queue
        from apps.deals.occupancy import live_deal, pending_refund_deal

        self.stdout.write('')
        self.stdout.write('=== что будет, когда объект освободится ===')
        if not waiting:
            self.stdout.write(self.style.WARNING('Ожидающих цен нет.'))
            return

        applies = blocked = 0
        for prop in waiting[:limit]:
            deal = live_deal(prop)
            queued = booking_queue(prop).count()
            if deal is not None:
                verdict = self.style.WARNING(
                    f'цена не применится: объект держит сделка №{deal.id}')
                blocked += 1
            elif pending_refund_deal(prop) is not None:
                verdict = self.style.WARNING(
                    'цена не применится: ждём возврата платежей по расторгнутой сделке')
                blocked += 1
            elif queued:
                verdict = self.style.SUCCESS(
                    f'цена применится, затем активируется следующая бронь '
                    f'(в очереди {queued})')
                applies += 1
            else:
                verdict = self.style.SUCCESS(
                    'цена применится, объект вернётся в «Подбор»')
                applies += 1
            self.stdout.write(f'  {prop.unit_number:<12} {prop.status:<10} '
                              f'{prop.price} → {prop.pending_price}')
            self.stdout.write(f'    {verdict}')

        if len(waiting) > limit:
            self.stdout.write(f'  … и ещё {len(waiting) - limit}')
        self.stdout.write('')
        self.stdout.write(f'Применится при освобождении: {applies}')
        if blocked:
            self.stdout.write(self.style.WARNING(
                f'Останется ждать дальше: {blocked} — объект держит сделка '
                f'или незакрытый возврат'))

    def _print_missing(self, objects, limit):
        missing = [p for p in objects
                   if p.status in OCCUPIED and p.pending_price is None]
        self.stdout.write('')
        self.stdout.write('=== занятые объекты без ожидающей цены ===')
        if not missing:
            self.stdout.write(self.style.SUCCESS('  Таких нет: у всех занятых цена проставлена.'))
            return
        for prop in missing[:limit]:
            self.stdout.write('  %-12s %-10s цена %s' % (
                prop.unit_number, prop.status, prop.price))
        if len(missing) > limit:
            self.stdout.write(f'  … и ещё {len(missing) - limit}')
