"""
Выгрузка объектов дома в Excel — со страницы дома, с её отбором (тип
объекта, номер, статус).

Это прайс-лист: номер, этаж, площадь, цена и цена за метр в валюте прайса
проекта. Сводные листы — остатки по статусам, этажам и типам.
"""

from decimal import Decimal

from apps.crm.exports import TOTAL_COUNT
from apps.labels import FINISHING, PROPERTY_STATUS, PROPERTY_TYPE
from apps.table_export import Column, Summary, TableExport, count, grouped, tr

AREA = tr('Площадь, м²', 'Area, m²', 'Maydon, m²')
PRICE = tr('Цена', 'Price', 'Narx')
CURRENCY = tr('Валюта', 'Currency', 'Valyuta')
STATUS = tr('Статус', 'Status', 'Holat')
TYPE = tr('Тип объекта', 'Unit type', 'Obyekt turi')
FLOOR = tr('Этаж', 'Floor', 'Qavat')


def price_m2(prop):
    if not prop.price or not prop.area:
        return None
    return (prop.price / prop.area).quantize(Decimal('0.01'))


def currency(prop):
    return prop.building.project.price_currency


def average_m2(items):
    """Средняя цена метра — сумма цен на сумму площадей, а не среднее средних."""
    area = sum((p.area for p in items), Decimal(0))
    return (sum((p.price for p in items), Decimal(0)) / area).quantize(Decimal('0.01')) if area else None


MEASURES = [
    count(TOTAL_COUNT),
    (AREA, lambda items: sum((p.area for p in items), Decimal(0))),
    (tr('Стоимость по прайсу', 'List value', "Prays bo'yicha qiymat"),
     lambda items: sum((p.price for p in items), Decimal(0))),
    (tr('Средняя цена за м²', 'Average price per m²', "O'rtacha m² narxi"), lambda items: average_m2(items)),
]


def summary(key, title, by, order='count'):
    return Summary(key, title, lambda objects, ctx: grouped(
        objects, by + [(CURRENCY, currency)], MEASURES, ctx['lang'], order=order))


PROPERTIES_EXPORT = TableExport(
    name='units',
    resource='PROPERTY',
    columns=[
        Column('project', tr('Проект', 'Project', 'Loyiha'), lambda p, ctx: p.building.project.name, default=False),
        Column('building', tr('Дом', 'Building', 'Bino'), lambda p, ctx: p.building.name, default=False),
        Column('unit_number', tr('№ объекта', 'Unit No.', 'Obyekt №'), lambda p, ctx: p.unit_number),
        Column('property_type', TYPE, lambda p, ctx: PROPERTY_TYPE.get(p.property_type, p.property_type)),
        Column('entrance', tr('Подъезд', 'Entrance', "Yo'lak"), lambda p, ctx: p.entrance or None),
        Column('floor', FLOOR, lambda p, ctx: p.floor),
        Column('riser', tr('Стояк', 'Riser', 'Stoyak'), lambda p, ctx: p.riser or None, default=False),
        Column('area', AREA, lambda p, ctx: p.area),
        Column('status', STATUS, lambda p, ctx: PROPERTY_STATUS.get(p.status, p.status)),
        Column('price', PRICE, lambda p, ctx: p.price),
        Column('currency', CURRENCY, lambda p, ctx: currency(p)),
        Column('price_m2', tr('Цена за м²', 'Price per m²', 'm² narxi'), lambda p, ctx: price_m2(p)),
        Column('finishing', tr('Отделка', 'Finishing', "Ta'mir"), lambda p, ctx: FINISHING[bool(p.has_finishing)]),
        Column('pending_price', tr('Новая цена (после освобождения)', 'New price (once free)',
                                   "Yangi narx (bo'shagach)"),
               lambda p, ctx: p.pending_price, default=False),
        Column('layout', tr('Планировка', 'Layout', 'Planirovka'),
               lambda p, ctx: p.layout.name if p.layout else None, default=False),
        Column('description', tr('Описание', 'Description', 'Tavsif'), lambda p, ctx: p.description or None,
               default=False),
    ],
    summaries=[
        summary('by_status', tr('По статусам', 'By status', "Holatlar bo'yicha"),
                [(STATUS, lambda p: p.status, lambda code: PROPERTY_STATUS.get(code, code))]),
        summary('by_floor', tr('По этажам', 'By floor', "Qavatlar bo'yicha"), [(FLOOR, lambda p: p.floor)],
                order='key'),
        summary('by_type', tr('По типам', 'By type', "Turlar bo'yicha"),
                [(TYPE, lambda p: p.property_type, lambda code: PROPERTY_TYPE.get(code, code))]),
    ],
    prepare=lambda queryset: queryset.select_related('building__project', 'layout'),
)
