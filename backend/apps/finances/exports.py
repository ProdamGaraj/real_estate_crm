"""
Выгрузка платежей в Excel — из списка «Финансы → Платежи», с его фильтрами
и сортировкой.

Платёж бывает частью графика по договору или взносом за бронь; объект и
проект берутся у сделки, а у взноса без сделки — у брони. Суммы в сводных
листах делятся по валюте платежа: складывать сумы с долларами нельзя.
"""

from decimal import Decimal

from django.utils import timezone

from apps.common import employee_name
from apps.crm.exports import CLIENT, NUMBER, PHONE, TOTAL_COUNT, phones_prefetch, primary_phone
from apps.labels import PAYMENT_METHOD, PAYMENT_STATUS
from apps.table_export import Column, Summary, TableExport, count, grouped, tr

from .currency import money

CURRENCY = tr('Валюта', 'Currency', 'Valyuta')
PROJECT = tr('Проект', 'Project', 'Loyiha')
MONTH = tr('Месяц', 'Month', 'Oy')
KIND = {
    'contract': tr('По договору', 'Contract payment', "Shartnoma bo'yicha"),
    'booking': tr('Взнос по брони', 'Booking fee', "Bron to'lovi"),
}
RESPONSIBLE = tr('Ответственный', 'Responsible', "Mas'ul")


def unit_of(payment):
    """Объект платежа: у сделки, у взноса без сделки — у брони."""
    owner = payment.deal or payment.booking
    return owner.property if owner is not None else None


def place(payment, part):
    prop = unit_of(payment)
    if prop is None:
        return None
    if part == 'unit':
        return prop.unit_number
    building = prop.building
    return building.name if part == 'building' else building.project.name


def kind(payment):
    return 'booking' if payment.deal_id is None and payment.booking_id is not None else 'contract'


def overdue_days(payment, ctx):
    if payment.status != 'OVERDUE':
        return None
    return (ctx['today'] - payment.due_date).days


def total(items, status=None):
    return sum((p.amount for p in items if status is None or p.status in status), Decimal(0))


MEASURES = [
    count(TOTAL_COUNT),
    (tr('Сумма', 'Amount', 'Summa'), lambda items: total(items)),
    (PAYMENT_STATUS['PAID'], lambda items: total(items, ('PAID',))),
    (tr('Не оплачено', 'Unpaid', "To'lanmagan"), lambda items: total(items, ('PENDING', 'OVERDUE'))),
    (PAYMENT_STATUS['OVERDUE'], lambda items: total(items, ('OVERDUE',))),
    count(tr('Платежей просрочено', 'Overdue payments', "Muddati o'tgan to'lovlar"),
          lambda payment: payment.status == 'OVERDUE'),
]


def summary(key, title, by, order='count'):
    return Summary(key, title, lambda objects, ctx: grouped(
        objects, by + [(CURRENCY, lambda payment: payment.currency)], MEASURES, ctx['lang'], order=order))


PAYMENTS_EXPORT = TableExport(
    name='payments',
    resource='PAYMENT',
    columns=[
        Column('id', NUMBER, lambda p, ctx: p.id),
        Column('client', CLIENT, lambda p, ctx: p.client.full_name if p.client else None),
        Column('phone', PHONE, lambda p, ctx: primary_phone(p.client), default=False),
        Column('deal', tr('№ сделки', 'Deal No.', 'Bitim №'), lambda p, ctx: p.deal_id),
        Column('contract_number', tr('№ договора', 'Contract No.', 'Shartnoma №'),
               lambda p, ctx: (p.deal.contract_number if p.deal else p.booking.contract_number if p.booking else None)),
        Column('kind', tr('Назначение', 'Purpose', 'Maqsad'), lambda p, ctx: KIND[kind(p)]),
        Column('project', PROJECT, lambda p, ctx: place(p, 'project')),
        Column('building', tr('Дом', 'Building', 'Bino'), lambda p, ctx: place(p, 'building'), default=False),
        Column('unit', tr('№ объекта', 'Unit No.', 'Obyekt №'), lambda p, ctx: place(p, 'unit'), default=False),
        Column('payment_type', tr('Тип платежа', 'Payment type', "To'lov turi"),
               lambda p, ctx: p.payment_type.name if p.payment_type else None),
        Column('amount', tr('Сумма', 'Amount', 'Summa'), lambda p, ctx: p.amount),
        Column('currency', CURRENCY, lambda p, ctx: p.currency),
        Column('due_date', tr('Дата к оплате', 'Due date', "To'lov sanasi"), lambda p, ctx: p.due_date),
        Column('payment_date', tr('Дата оплаты', 'Paid on', "To'langan sana"), lambda p, ctx: p.payment_date),
        Column('status', tr('Статус', 'Status', 'Holat'), lambda p, ctx: PAYMENT_STATUS.get(p.status, p.status)),
        Column('overdue_days', tr('Дней просрочки', 'Days overdue', 'Kechikish kunlari'), overdue_days),
        Column('method', tr('Вид оплаты', 'Method', "To'lov usuli"),
               lambda p, ctx: PAYMENT_METHOD.get(p.method, p.method) if p.method else None),
        Column('account', tr('Счёт получателя', 'Beneficiary account', 'Qabul qiluvchi hisob'),
               lambda p, ctx: p.beneficiary_account.name if p.beneficiary_account else None, default=False),
        Column('entered_amount', tr('Введённая сумма', 'Entered amount', 'Kiritilgan summa'),
               lambda p, ctx: p.entered_amount, default=False),
        Column('entered_currency', tr('Валюта ввода', 'Entered currency', 'Kiritilgan valyuta'),
               lambda p, ctx: p.entered_currency or None, default=False),
        Column('responsible', RESPONSIBLE, lambda p, ctx: employee_name(p.responsible_employee)),
        Column('created_by', tr('Кем создан', 'Created by', 'Kim yaratgan'),
               lambda p, ctx: employee_name(p.created_by), default=False),
        Column('created_at', tr('Создан', 'Created', 'Yaratilgan'), lambda p, ctx: p.created_at),
    ],
    summaries=[
        summary('by_status', tr('По статусам', 'By status', "Holatlar bo'yicha"),
                [(tr('Статус', 'Status', 'Holat'), lambda p: p.status, lambda code: PAYMENT_STATUS.get(code, code))]),
        summary('by_month', tr('По месяцам оплаты', 'By due month', "To'lov oylari bo'yicha"),
                [(MONTH, lambda p: p.due_date.replace(day=1), lambda value: value.strftime('%m.%Y'))], order='key'),
        summary('by_responsible', tr('По ответственным', 'By responsible', "Mas'ullar bo'yicha"),
                [(RESPONSIBLE, lambda p: employee_name(p.responsible_employee))]),
        summary('by_project', tr('По проектам', 'By project', "Loyihalar bo'yicha"),
                [(PROJECT, lambda p: place(p, 'project'))]),
    ],
    prepare=lambda queryset: queryset.select_related(
        'client', 'payment_type', 'beneficiary_account', 'responsible_employee', 'created_by',
        'deal__property__building__project', 'booking__property__building__project',
    ).prefetch_related(phones_prefetch('client__')),
    context=lambda objects, lang: {'today': timezone.localdate()},
)


# --- Задолженность ------------------------------------------------------------
# Строка — уже сведённый видом договор (словарь из DebtListView), а не модель:
# долг складывается из нескольких просроченных платежей в Python

BOOKING_ROW = tr('Бронь №{id}', 'Booking #{id}', 'Bron №{id}')


def debt_contract(row, ctx):
    if row['deal']:
        return row['deal']['contract_number'] or f"№{row['deal']['id']}"
    return BOOKING_ROW[ctx['lang']].format(id=row['booking_id'])


DEBT_EXPORT = TableExport(
    name='debts',
    resource='PAYMENT',
    columns=[
        Column('contract', tr('Договор', 'Contract', 'Shartnoma'), debt_contract),
        Column('client', CLIENT, lambda row, ctx: row['client']['full_name']),
        Column('phone', PHONE, lambda row, ctx: row['client']['phone']),
        Column('property', tr('Объект', 'Unit', 'Obyekt'), lambda row, ctx: row['property']),
        Column('debt', tr('Долг', 'Debt', 'Qarz'), lambda row, ctx: money(row['debt'])),
        Column('currency', CURRENCY, lambda row, ctx: row['currency']),
        Column('debt_in_base', tr('Долг в валюте компании', 'Debt in company currency',
                                  'Kompaniya valyutasidagi qarz'),
               lambda row, ctx: money(row['debt_in_base'])),
        Column('days_overdue', tr('Дней просрочки', 'Days overdue', 'Kechikish kunlari'),
               lambda row, ctx: row['days_overdue']),
        Column('oldest_due_date', tr('С какого числа', 'Overdue since', 'Qaysi sanadan'),
               lambda row, ctx: row['oldest_due_date']),
        Column('count', tr('Просроченных платежей', 'Overdue payments', "Muddati o'tgan to'lovlar"),
               lambda row, ctx: row['count']),
        Column('responsible', RESPONSIBLE, lambda row, ctx: row['responsible']),
    ],
    summaries=[
        Summary('by_responsible', tr('По ответственным', 'By responsible', "Mas'ullar bo'yicha"),
                lambda rows, ctx: grouped(
                    rows, [(RESPONSIBLE, lambda row: row['responsible'])],
                    [(tr('Договоров', 'Contracts', 'Shartnomalar'), len),
                     (tr('Долг в валюте компании', 'Debt in company currency', 'Kompaniya valyutasidagi qarz'),
                      lambda items: money(sum((row['debt_in_base'] for row in items), Decimal(0))))],
                    ctx['lang'])),
    ],
)
