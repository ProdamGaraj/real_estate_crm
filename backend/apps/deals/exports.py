"""
Выгрузка сделок и броней в Excel — из разделов «Сделки» и «Брони», с их
фильтрами.

Суммы оплат по сделке (оплачено, остаток, просрочка) получают только те,
кто видит «Финансы»: в списке сделок на экране их нет, и выгрузка не
должна открывать больше, чем раздел платежей.

Сделки компании бывают в разных валютах (старые — в прежней валюте
сделок), поэтому сводные листы делят суммы по валюте договора, а не
складывают сумы с долларами. Платежи по сделке приводятся к валюте
сделки по курсу на сегодня — так же, как в таблице «Последние договоры»
на дашборде.
"""

from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from apps.common import employee_name
from apps.crm.exports import CLIENT, COMMENT, CREATED, NUMBER, PHONE, TOTAL_COUNT, phones_prefetch, primary_phone
from apps.finances.currency import Converter
from apps.labels import BOOKING_STATUS, DEAL_STATUS, PAYMENT_STATUS, PROPERTY_TYPE
from apps.table_export import Column, Summary, TableExport, count, grouped, local_date, tr

STATUS = tr('Статус', 'Status', 'Holat')
MANAGER = tr('Менеджер', 'Manager', 'Menejer')
PROJECT = tr('Проект', 'Project', 'Loyiha')
BUILDING = tr('Дом', 'Building', 'Bino')
UNIT = tr('№ объекта', 'Unit No.', 'Obyekt №')
PROPERTY_TYPE_TITLE = tr('Тип объекта', 'Unit type', 'Obyekt turi')
FLOOR = tr('Этаж', 'Floor', 'Qavat')
AREA = tr('Площадь, м²', 'Area, m²', 'Maydon, m²')
CURRENCY = tr('Валюта', 'Currency', 'Valyuta')
CONTRACT_NUMBER = tr('№ договора', 'Contract No.', 'Shartnoma №')
CONTRACT_DATE = tr('Дата договора', 'Contract date', 'Shartnoma sanasi')
MONTH = tr('Месяц', 'Month', 'Oy')

PAID = tr('Оплачено', 'Paid', "To'langan")
REMAINING = tr('Остаток к оплате', 'Remaining', 'Qolgan')
OVERDUE = tr('Просрочено', 'Overdue', "Muddati o'tgan")


def money(value):
    return Decimal(value).quantize(Decimal('0.01')) if value is not None else None


def location(prop):
    """Проект, дом и номер объекта — из уже загруженных связей."""
    if prop is None:
        return None, None, None
    building = prop.building
    return building.project.name, building.name, prop.unit_number


def month_of(value):
    return value.replace(day=1) if value else None


def month_label(value):
    return value.strftime('%m.%Y')


# --- Сделки ------------------------------------------------------------------

def deal_context(objects, lang):
    """
    Оплаты по сделкам выгрузки — одним запросом, сгруппированным по сделке,
    статусу и валюте. Статусы «К возврату», «Возвращён» и «Отменён» в оплату
    и остаток не входят: по ним денег от клиента уже не ждут.
    """
    from apps.finances.models import Payment

    today = timezone.localdate()
    paid = defaultdict(Decimal)
    remaining = defaultdict(Decimal)
    overdue = defaultdict(Decimal)
    oldest_overdue = {}
    next_due = {}
    deals = {deal.pk: deal for deal in objects}
    converters = {}

    def convert(deal, amount, currency):
        target = deal.currency or currency
        key = (target, deal.company_id)
        if key not in converters:
            converters[key] = Converter(target, deal.company)
        return converters[key](amount, currency, today)

    ids = list(deals)
    for start in range(0, len(ids), 2000):
        chunk = ids[start:start + 2000]
        rows = (Payment.objects.filter(deal_id__in=chunk, status__in=['PAID', 'PENDING', 'OVERDUE'])
                .values('deal_id', 'status', 'currency').annotate(total=Sum('amount')).order_by())
        for row in rows:
            value = convert(deals[row['deal_id']], row['total'], row['currency'])
            if row['status'] == 'PAID':
                paid[row['deal_id']] += value
            else:
                remaining[row['deal_id']] += value
            if row['status'] == 'OVERDUE':
                overdue[row['deal_id']] += value
        for deal_id, status, due in (Payment.objects
                                     .filter(deal_id__in=chunk, status__in=['PENDING', 'OVERDUE'])
                                     .values_list('deal_id', 'status', 'due_date')):
            if status == 'OVERDUE' and (deal_id not in oldest_overdue or due < oldest_overdue[deal_id]):
                oldest_overdue[deal_id] = due
            if deal_id not in next_due or due < next_due[deal_id]:
                next_due[deal_id] = due

    return {
        'today': today, 'paid': paid, 'remaining': remaining, 'overdue': overdue,
        'oldest_overdue': oldest_overdue, 'next_due': next_due,
    }


def deal_unit(deal):
    return location(deal.property)


def price_per_m2(deal):
    area = deal.property.area if deal.property_id and deal.property else None
    if not deal.contract_price or not area:
        return None
    return money(deal.contract_price / area)


def discount(deal):
    if deal.initial_price is None or deal.contract_price is None:
        return None
    value = deal.initial_price - deal.contract_price
    return money(value) if value > 0 else None


def paid_share(deal, ctx):
    total = ctx['paid'][deal.pk] + ctx['remaining'][deal.pk]
    return round(float(100 * ctx['paid'][deal.pk] / total), 1) if total else None


def overdue_days(deal, ctx):
    oldest = ctx['oldest_overdue'].get(deal.pk)
    return (ctx['today'] - oldest).days if oldest else None


def deal_summary(by, order='count'):
    """
    Сводная по сделкам: количество по статусам и суммы — отдельно по каждой
    валюте договора. Оплаты — только для тех, кто видит «Финансы».
    """
    def build(objects, ctx):
        from permissions.backends import get_user_max_scope

        measures = [count(TOTAL_COUNT)] + [
            count(title, lambda deal, code=code: deal.status == code) for code, title in DEAL_STATUS.items()
        ] + [
            (tr('Сумма договоров', 'Contract amount', 'Shartnomalar summasi'),
             lambda items: money(sum((deal.contract_price or 0 for deal in items), Decimal(0)))),
            (AREA, lambda items: money(sum((deal.property.area for deal in items if deal.property), Decimal(0)))),
        ]
        user = ctx.get('user')
        if user is None or get_user_max_scope(user, 'PAYMENT') is not None:
            measures += [
                (PAID, lambda items: money(sum((ctx['paid'][deal.pk] for deal in items), Decimal(0)))),
                (REMAINING, lambda items: money(sum((ctx['remaining'][deal.pk] for deal in items), Decimal(0)))),
                (OVERDUE, lambda items: money(sum((ctx['overdue'][deal.pk] for deal in items), Decimal(0)))),
            ]
        keys = by + [(CURRENCY, lambda deal: deal.currency)]
        return grouped(objects, keys, measures, ctx['lang'], order=order)
    return build


def contracted_on(deal):
    """Дата договора, иначе дата закрытия, иначе создания — как в контрактации на дашборде."""
    return deal.contract_date or local_date(deal.closed_at) or local_date(deal.created_at)


DEALS_EXPORT = TableExport(
    name='deals',
    resource='DEAL',
    columns=[
        Column('id', NUMBER, lambda deal, ctx: deal.id),
        Column('contract_number', CONTRACT_NUMBER, lambda deal, ctx: deal.contract_number),
        Column('contract_date', CONTRACT_DATE, lambda deal, ctx: deal.contract_date),
        Column('status', STATUS, lambda deal, ctx: DEAL_STATUS.get(deal.status, deal.status)),
        Column('client', CLIENT, lambda deal, ctx: deal.client.full_name if deal.client else None),
        Column('phone', PHONE, lambda deal, ctx: primary_phone(deal.client)),
        Column('project', PROJECT, lambda deal, ctx: deal_unit(deal)[0]),
        Column('building', BUILDING, lambda deal, ctx: deal_unit(deal)[1]),
        Column('unit', UNIT, lambda deal, ctx: deal_unit(deal)[2]),
        Column('property_type', PROPERTY_TYPE_TITLE,
               lambda deal, ctx: PROPERTY_TYPE.get(deal.property.property_type) if deal.property else None,
               default=False),
        Column('floor', FLOOR, lambda deal, ctx: deal.property.floor if deal.property else None, default=False),
        Column('area', AREA, lambda deal, ctx: deal.property.area if deal.property else None),
        Column('contract_price', tr('Стоимость по договору', 'Contract price', "Shartnoma bo'yicha narx"),
               lambda deal, ctx: deal.contract_price),
        Column('currency', CURRENCY, lambda deal, ctx: deal.currency),
        Column('price_m2', tr('Цена за м²', 'Price per m²', 'm² narxi'), lambda deal, ctx: price_per_m2(deal)),
        Column('initial_price', tr('Стоимость до скидок', 'Price before discounts', 'Chegirmagacha narx'),
               lambda deal, ctx: deal.initial_price, default=False),
        Column('discount', tr('Скидка', 'Discount', 'Chegirma'), lambda deal, ctx: discount(deal), default=False),
        Column('discounts', tr('Применённые скидки', 'Applied discounts', "Qo'llangan chegirmalar"),
               lambda deal, ctx: ', '.join(item.name for item in deal.applied_discounts.all()) or None,
               default=False),
        Column('payment_plan', tr('План оплаты', 'Payment plan', "To'lov rejasi"),
               lambda deal, ctx: deal.payment_plan.name if deal.payment_plan else None, default=False),
        Column('payment_type', tr('Тип оплаты', 'Payment type', "To'lov turi"),
               lambda deal, ctx: deal.payment_type.name if deal.payment_type else None, default=False),
        Column('purchase_purpose', tr('Цель приобретения', 'Purchase purpose', 'Xarid maqsadi'),
               lambda deal, ctx: deal.purchase_purpose.name if deal.purchase_purpose else None, default=False),
        Column('paid', PAID, lambda deal, ctx: money(ctx['paid'][deal.pk]), requires='PAYMENT'),
        Column('remaining', REMAINING, lambda deal, ctx: money(ctx['remaining'][deal.pk]), requires='PAYMENT'),
        Column('overdue', OVERDUE, lambda deal, ctx: money(ctx['overdue'][deal.pk]) or None, requires='PAYMENT'),
        Column('overdue_days', tr('Дней просрочки', 'Days overdue', 'Kechikish kunlari'), overdue_days,
               requires='PAYMENT'),
        Column('paid_share', tr('Оплачено, %', 'Paid, %', "To'langan, %"), paid_share, requires='PAYMENT',
               default=False),
        Column('next_due', tr('Ближайший платёж', 'Next payment due', "Yaqin to'lov"),
               lambda deal, ctx: ctx['next_due'].get(deal.pk), requires='PAYMENT', default=False),
        Column('manager', MANAGER, lambda deal, ctx: employee_name(deal.created_by)),
        Column('created_at', CREATED, lambda deal, ctx: deal.created_at),
        Column('client_signature_date', tr('Подписан клиентом', 'Signed by client', 'Mijoz imzolagan'),
               lambda deal, ctx: deal.client_signature_date, default=False),
        Column('company_signature_date', tr('Подписан компанией', 'Signed by company', 'Kompaniya imzolagan'),
               lambda deal, ctx: deal.company_signature_date, default=False),
        Column('closed_at', tr('Дата закрытия', 'Closed on', 'Yopilgan sana'),
               lambda deal, ctx: deal.closed_at, default=False),
        Column('termination_date', tr('Дата расторжения', 'Termination date', 'Bekor qilingan sana'),
               lambda deal, ctx: deal.termination_date, default=False),
        Column('cancellation_reason', tr('Причина отмены', 'Cancellation reason', 'Bekor qilish sababi'),
               lambda deal, ctx: deal.cancellation_reason, default=False),
        Column('notes', COMMENT, lambda deal, ctx: deal.notes or None, default=False),
        Column('application', tr('№ заявки', 'Lead No.', 'Ariza №'), lambda deal, ctx: deal.application_id,
               default=False),
    ],
    summaries=[
        Summary('by_manager', tr('По менеджерам', 'By manager', "Menejerlar bo'yicha"),
                deal_summary([(MANAGER, lambda deal: employee_name(deal.created_by))])),
        Summary('by_project', tr('По проектам', 'By project', "Loyihalar bo'yicha"),
                deal_summary([(PROJECT, lambda deal: deal_unit(deal)[0])])),
        Summary('by_status', tr('По статусам', 'By status', "Holatlar bo'yicha"),
                deal_summary([(STATUS, lambda deal: deal.status, lambda code: DEAL_STATUS.get(code, code))])),
        Summary('by_month', tr('По месяцам договора', 'By contract month', "Shartnoma oylari bo'yicha"),
                deal_summary([(MONTH, lambda deal: month_of(contracted_on(deal)), month_label)], order='key')),
    ],
    # Список на экране уже грузит клиента, объект с домом и проектом и
    # менеджера; файлу нужны ещё телефоны, справочники и скидки
    prepare=lambda queryset: queryset.select_related(
        'company', 'payment_plan', 'payment_type', 'purchase_purpose',
    ).prefetch_related(phones_prefetch('client__'), 'applied_discounts'),
    context=deal_context,
)


# --- Брони -------------------------------------------------------------------

def booking_context(objects, lang):
    """Места в очереди и расчётные даты — сразу на всю выгрузку, как в списке."""
    from .booking import projected_schedules, queue_positions

    property_ids = [booking.property_id for booking in objects]
    return {
        'positions': queue_positions(property_ids),
        'schedules': projected_schedules(property_ids),
    }


def queue_place(booking, ctx):
    if booking.status == 'ACTIVE':
        return 0
    return ctx['positions'].get(booking.id) if booking.status == 'PENDING_QUEUE' else None


def projected(booking, ctx, key):
    """Расчётная дата брони в очереди; у действующей даты настоящие."""
    entry = ctx['schedules'].get(booking.property_id, {}).get(booking.id) or {}
    return entry.get(key) if entry.get('projected') else None


def fee(booking):
    """Взнос за бронь — один платёж (уже загружен)."""
    return next(iter(booking.payments.all()), None)


def booking_unit(booking):
    return location(booking.property)


def booking_summary(by, order='count'):
    def build(objects, ctx):
        measures = [count(TOTAL_COUNT)] + [
            count(title, lambda booking, code=code: booking.status == code)
            for code, title in BOOKING_STATUS.items()
        ] + [
            count(tr('Взнос оплачен', 'Fee paid', "Bron to'lovi to'langan"),
                  lambda booking: (fee(booking) is not None and fee(booking).status == 'PAID')),
        ]
        return grouped(objects, by, measures, ctx['lang'], order=order)
    return build


BOOKINGS_EXPORT = TableExport(
    name='bookings',
    resource='BOOKING',
    columns=[
        Column('id', NUMBER, lambda b, ctx: b.id),
        Column('status', STATUS, lambda b, ctx: BOOKING_STATUS.get(b.status, b.status)),
        Column('queue', tr('Место в очереди', 'Queue position', "Navbatdagi o'rni"), queue_place),
        Column('client', CLIENT, lambda b, ctx: b.client.full_name if b.client else None),
        Column('phone', PHONE, lambda b, ctx: primary_phone(b.client)),
        Column('project', PROJECT, lambda b, ctx: booking_unit(b)[0]),
        Column('building', BUILDING, lambda b, ctx: booking_unit(b)[1]),
        Column('unit', UNIT, lambda b, ctx: booking_unit(b)[2]),
        Column('property_type', PROPERTY_TYPE_TITLE,
               lambda b, ctx: PROPERTY_TYPE.get(b.property.property_type) if b.property else None, default=False),
        Column('area', AREA, lambda b, ctx: b.property.area if b.property else None, default=False),
        Column('duration_days', tr('Срок, дней', 'Term, days', 'Muddat, kun'), lambda b, ctx: b.duration_days),
        Column('start_date', tr('Начало брони', 'Booking start', 'Bron boshlanishi'), lambda b, ctx: b.start_date),
        Column('end_date', tr('Окончание брони', 'Booking end', 'Bron tugashi'), lambda b, ctx: b.end_date),
        Column('projected_start', tr('Расчётное начало (очередь)', 'Projected start (queue)',
                                     'Taxminiy boshlanish (navbat)'),
               lambda b, ctx: projected(b, ctx, 'start_date'), default=False),
        Column('projected_end', tr('Расчётное окончание (очередь)', 'Projected end (queue)',
                                   'Taxminiy tugash (navbat)'),
               lambda b, ctx: projected(b, ctx, 'end_date'), default=False),
        Column('price', tr('Цена брони', 'Booked price', 'Bron narxi'), lambda b, ctx: b.price),
        Column('currency', CURRENCY, lambda b, ctx: b.currency or None),
        Column('fee_amount', tr('Взнос', 'Booking fee', "Bron to'lovi"),
               lambda b, ctx: fee(b).amount if fee(b) else None),
        Column('fee_currency', tr('Валюта взноса', 'Fee currency', "To'lov valyutasi"),
               lambda b, ctx: fee(b).currency if fee(b) else None, default=False),
        Column('fee_status', tr('Взнос: статус', 'Fee status', "To'lov holati"),
               lambda b, ctx: PAYMENT_STATUS.get(fee(b).status, fee(b).status) if fee(b) else None),
        Column('fee_due', tr('Взнос: срок', 'Fee due', "To'lov muddati"),
               lambda b, ctx: fee(b).due_date if fee(b) else None, default=False),
        Column('fee_paid', tr('Взнос: дата оплаты', 'Fee paid on', "To'langan sana"),
               lambda b, ctx: fee(b).payment_date if fee(b) else None, default=False),
        Column('contract_number', CONTRACT_NUMBER, lambda b, ctx: b.contract_number),
        Column('contract_date', CONTRACT_DATE, lambda b, ctx: b.contract_date, default=False),
        Column('deal', tr('№ сделки', 'Deal No.', 'Bitim №'), lambda b, ctx: b.deal_id),
        Column('manager', MANAGER, lambda b, ctx: employee_name(b.created_by)),
        Column('created_at', CREATED, lambda b, ctx: b.created_at),
        Column('cancellation_reason', tr('Причина снятия', 'Cancellation reason', 'Bekor qilish sababi'),
               lambda b, ctx: b.cancellation_reason, default=False),
        Column('application', tr('№ заявки', 'Lead No.', 'Ariza №'), lambda b, ctx: b.application_id,
               default=False),
    ],
    summaries=[
        Summary('by_manager', tr('По менеджерам', 'By manager', "Menejerlar bo'yicha"),
                booking_summary([(MANAGER, lambda b: employee_name(b.created_by))])),
        Summary('by_project', tr('По проектам', 'By project', "Loyihalar bo'yicha"),
                booking_summary([(PROJECT, lambda b: booking_unit(b)[0])])),
        Summary('by_day', tr('По дням', 'By day', "Kunlar bo'yicha"),
                booking_summary([(tr('Дата', 'Date', 'Sana'), lambda b: local_date(b.created_at))], order='key')),
    ],
    prepare=lambda queryset: queryset.prefetch_related(phones_prefetch('client__')),
    context=booking_context,
)
