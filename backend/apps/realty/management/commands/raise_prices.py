"""
Подъём цен на заданный процент по дому или ЖК.

Застройщик поднимает прайс повторно, и каждый раз — от уже поднятой цены.
Через «Скачать шаблон / Загрузить Excel» это сделать нельзя: в шаблоне
лежит `price`, а у занятого объекта новая цена хранится в `pending_price`
и в `price` попадёт только при освобождении. Умножив столбец шаблона,
получишь ровно ту цену, которая уже записана ожидающей, — второй подъём
по занятым объектам просто не состоится.

Поэтому основанием берётся ожидающая цена, если она есть, иначе текущая.
Дальше — как при загрузке прайса: свободному объекту цена применяется
сразу, занятому ложится в ожидающие и применится при освобождении,
когда снимут бронь или расторгнут договор. Проданные входят в подъём
наравне с остальными: их цена не меняется, но ожидающая записывается,
иначе расторжение вернёт объект в продажу по цене до подъёма.

    python manage.py raise_prices --building 26 --percent 15
    python manage.py raise_prices --building 26 --percent 15 --apply

Пробный запуск выполняет ту же работу в транзакции и откатывает её,
поэтому числа в нём совпадают с настоящим запуском.
"""

from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.realty.models import Building, Project, Property
from apps.realty.services import apply_pending_prices_bulk, set_pending_price

# По умолчанию поднимаем все статусы, проданные в том числе. Цену
# проданного объекта подъём не меняет — она зафиксирована договором, — но
# записывает ему ожидающую цену. Без неё расторжение договора возвращает
# объект в продажу по цене до подъёма: 05.12.2026 так вернулся A-2,28
# по 18 630 вместо 21 424,50, и заказчик это заметил.
ALL_STATUSES = [code for code, _ in Property.PropertyStatus.choices]

# Цена ниже этого порога — почти наверняка заполнитель (на проде есть
# объекты по 1.00). Команда их не пропускает, но показывает отдельно
SUSPICIOUS_BELOW = Decimal('1000')


class Command(BaseCommand):
    help = ('Поднимает цены объектов на заданный процент. Основание — ожидающая цена, '
            'если она есть, иначе текущая. Без --apply только показывает, что изменится')

    def add_arguments(self, parser):
        parser.add_argument('--building', type=int, help='ID дома')
        parser.add_argument('--project', type=int, help='ID ЖК (все его дома)')
        parser.add_argument('--percent', type=Decimal, required=True,
                            help='На сколько процентов поднять, например 15')
        parser.add_argument('--statuses', nargs='+', default=ALL_STATUSES,
                            help='Статусы объектов (по умолчанию все: '
                                 f'{" ".join(ALL_STATUSES)}). Сузить список стоит только '
                                 'с пониманием: объект, оставшийся без новой цены, вернётся '
                                 'в продажу по старой')
        parser.add_argument('--skip-below', type=Decimal, default=None,
                            help='Не трогать объекты дешевле этой цены')
        parser.add_argument('--apply', action='store_true',
                            help='Записать изменения (без ключа — пробный запуск)')

    def handle(self, *args, building, project, percent, statuses, skip_below, apply, **options):
        out = self.stdout

        if building is None and project is None:
            raise CommandError('Укажите --building или --project.')
        if percent <= -100:
            raise CommandError('Процент должен быть больше -100.')

        valid = {code for code, _ in Property.PropertyStatus.choices}
        unknown = [s for s in statuses if s not in valid]
        if unknown:
            raise CommandError(
                f'Неизвестные статусы: {", ".join(unknown)}. Допустимо: {", ".join(sorted(valid))}.')

        scope = Property.objects.all()
        where = []
        if building is not None:
            row = Building.objects.filter(pk=building).select_related('project').first()
            if row is None:
                raise CommandError(f'Дом {building} не найден.')
            scope = scope.filter(building=row)
            where.append(f'дом №{row.pk} «{row.name}» (ЖК «{row.project.name}»)')
        if project is not None:
            row = Project.objects.filter(pk=project).first()
            if row is None:
                raise CommandError(f'ЖК {project} не найден.')
            scope = scope.filter(building__project=row)
            where.append(f'ЖК №{row.pk} «{row.name}», валюта прайса {row.price_currency}')

        targets = scope.filter(status__in=statuses).order_by('unit_number')
        if skip_below is not None:
            targets = targets.exclude(price__lt=skip_below)

        factor = Decimal(1) + percent / Decimal(100)
        out.write(self.style.WARNING('ПОДЪЁМ ЦЕН' if apply else 'ПРОБНЫЙ ЗАПУСК — ничего не изменится'))
        out.write(f'Где: {"; ".join(where)}')
        out.write(f'Статусы: {", ".join(statuses)}')
        out.write(f'Процент: {percent} (множитель {factor})')
        if skip_below is not None:
            out.write(f'Пропускаем дешевле: {skip_below}')
        out.write(f'Объектов под подъём: {targets.count()}')

        by_status = Counter()
        from_pending = 0
        unchanged = 0
        suspicious = []
        examples = []

        with transaction.atomic():
            for prop in targets.select_related('building'):
                base = prop.pending_price if prop.pending_price is not None else prop.price
                if base is None:
                    continue
                if prop.pending_price is not None:
                    from_pending += 1
                if base < SUSPICIOUS_BELOW:
                    suspicious.append((prop.unit_number, prop.status, base))

                new_price = (base * factor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                note = (f'Подъём прайса на {percent}% от '
                        f'{"ожидающей" if prop.pending_price is not None else "текущей"} цены {base}.')
                if set_pending_price(prop, new_price, None, note=note):
                    by_status[prop.status] += 1
                    if len(examples) < 5:
                        examples.append((prop.unit_number, prop.status, base, new_price))
                else:
                    unchanged += 1

            applied = apply_pending_prices_bulk(
                scope, None, reason=f'подъём прайса на {percent}%')

            if not apply:
                transaction.set_rollback(True)

        total = sum(by_status.values())
        out.write('')
        out.write('Результат:' if apply else 'Будет сделано:')
        out.write(f'  Новая цена записана: {total}')
        for status, number in sorted(by_status.items()):
            out.write(f'      {status}: {number}')
        out.write(f'  Применено сразу (объект свободен): {applied}')
        out.write(f'  Отложено до освобождения: {max(total - applied, 0)}')
        out.write(f'  Основанием была ожидающая цена: {from_pending}')
        if unchanged:
            out.write(f'  Без изменений (цена уже такая): {unchanged}')

        if examples:
            out.write('  Примеры:')
            for unit, status, base, new_price in examples:
                out.write(f'      {unit} ({status}): {base} -> {new_price}')

        if suspicious:
            out.write(self.style.WARNING(
                f'  ВНИМАНИЕ: объектов с ценой ниже {SUSPICIOUS_BELOW}: {len(suspicious)}. '
                'Похоже на заполнитель — процент от них бессмыслен:'))
            for unit, status, base in suspicious[:10]:
                out.write(f'      {unit} ({status}): {base}')
            out.write('      Исключить их можно ключом --skip-below')

        if apply:
            out.write(self.style.SUCCESS('Готово. Цены в каталоге пересчитаны.'))
        else:
            out.write(self.style.WARNING(
                'Ничего не изменено. Чтобы поднять цены, повторите команду с --apply'))
