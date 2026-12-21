"""
Готовые виджеты-списки и план-факт.

Не всё на дашборде — график: «ближайшие встречи», «мои задачи», «последние
договоры» — это короткие списки со ссылками в карточки. Права и отборы у
них те же, что у наборов каталога (через ``scoped_queryset``).

Строка списка одного вида для всех: ``primary`` (главное), ``secondary``,
``date``, ``person``, ``amount``, ``badge`` (подпись и цвет), ``link``.
«Последние договоры» — таблица: столбцы и строки.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Callable

from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone

from apps.calls.models import Call
from apps.finances.currency import Converter
from apps.finances.models import Payment
from apps.realty.models import Project
from apps.reports.models import EmployeePlan, Plan
from apps.reports.views import calculate_metrics
from apps.table_export import tr

from . import catalog
from .engine import (
    Context, can_view, date_filter, period_range, scoped_queryset, text, to_json,
)

OVERDUE = tr('Просрочено', 'Overdue', "Muddati o'tgan")


@dataclass
class ListWidget:
    key: str
    section: str
    title: dict
    description: dict
    resource: str
    build: Callable[['ListQuery', Context], dict]
    chart: str = 'list'  # list | table | plan_fact
    has_period: bool = False
    default_period: str = 'last_7'
    has_mine: bool = True
    mine_default: bool = False
    extra_resources: tuple = ()
    options: dict = field(default_factory=dict)  # {ключ: [(значение, подпись)]}


@dataclass
class ListQuery:
    widget: ListWidget
    mine: bool = False
    limit: int = 8
    period: str = 'last_7'
    start: Any = None
    end: Any = None
    project: int | None = None
    options: dict = field(default_factory=dict)


def _name(user):
    if not user:
        return ''
    return user.get_full_name() or user.username


def _iso(value):
    if value is None:
        return None
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return str(value)


def _base(query: ListQuery, ctx: Context, dataset):
    qs = scoped_queryset(ctx.user, dataset, ctx.as_dict())
    if query.project and dataset.project:
        qs = qs.filter(dataset.project(query.project))
    if query.mine and dataset.owner:
        qs = qs.filter(**{dataset.owner: ctx.user})
    return qs


# --- ближайшие встречи ----------------------------------------------------------

def upcoming_meetings(query: ListQuery, ctx: Context):
    now = timezone.now()
    qs = (_base(query, ctx, catalog.MEETINGS)
          .filter(status='NEW', planned_date__date__gte=ctx.today)
          .select_related('client', 'executor', 'interested_building__project')
          .order_by('planned_date')[:query.limit])
    rows = []
    for meeting in qs:
        building = meeting.interested_building
        rows.append({
            'id': meeting.pk,
            'primary': meeting.client.full_name,
            'secondary': f'{building.project.name} · {building.name}' if building else '',
            'date': _iso(meeting.planned_date), 'date_kind': 'datetime',
            'person': _name(meeting.executor),
            'badge': {'label': text(OVERDUE, ctx.lang), 'color': '#ef5350'} if meeting.planned_date < now else None,
            'link': f'/clients/{meeting.client_id}',
        })
    return {'rows': rows}


# --- открытые задачи ------------------------------------------------------------

PRIORITY_COLORS = catalog.TASK_PRIORITY_COLORS


def open_tasks(query: ListQuery, ctx: Context):
    now = timezone.now()
    qs = (_base(query, ctx, catalog.TASKS)
          .exclude(status__in=catalog.TASK_CLOSED)
          .select_related('assignee', 'client')
          .order_by(timezone_nulls_last('deadline'), '-priority', 'id')[:query.limit])
    rows = []
    for task in qs:
        overdue = bool(task.deadline and task.deadline < now)
        badge = None
        if overdue:
            badge = {'label': text(OVERDUE, ctx.lang), 'color': '#ef5350'}
        elif task.priority in ('HIGH', 'URGENT'):
            badge = {'label': text(catalog.TASK_PRIORITY[task.priority], ctx.lang),
                     'color': PRIORITY_COLORS[task.priority]}
        rows.append({
            'id': task.pk, 'primary': task.title,
            'secondary': task.client.full_name if task.client_id else '',
            'date': _iso(task.deadline), 'date_kind': 'datetime',
            'person': _name(task.assignee), 'badge': badge,
            'link': f'/tasks/{task.pk}',
        })
    return {'rows': rows}


def timezone_nulls_last(field_name):
    from django.db.models import F
    return F(field_name).asc(nulls_last=True)


# --- последние заявки -----------------------------------------------------------

def recent_leads(query: ListQuery, ctx: Context):
    choices = {value: (title, color) for value, title, color in catalog.application_status_choices(ctx.as_dict())}
    qs = (_base(query, ctx, catalog.LEADS)
          .select_related('client', 'created_by', 'lead_source')
          .order_by('-created_at', '-id')[:query.limit])
    rows = []
    for app in qs:
        status_title, color = choices.get(app.status, (app.status, None))
        source = app.lead_source.name if app.lead_source_id else text(catalog.SOURCE_TYPES.get(app.source, ''), ctx.lang)
        rows.append({
            'id': app.pk, 'primary': app.client.full_name, 'secondary': source,
            'date': _iso(app.created_at), 'date_kind': 'datetime',
            'person': _name(app.created_by),
            'badge': {'label': text(status_title, ctx.lang), 'color': color},
            'link': f'/applications/{app.pk}',
        })
    return {'rows': rows}


# --- пропущенные звонки ---------------------------------------------------------

CALLED_BACK = tr('Перезвонили', 'Called back', "Qayta qo'ng'iroq qilindi")
NOT_CALLED_BACK = tr('Не перезвонили', 'Not called back', "Qayta qo'ng'iroq qilinmadi")


def missed_calls(query: ListQuery, ctx: Context):
    start, end = period_range(query.period, ctx.today, query.start, query.end)
    later_contact = Call.objects.filter(
        client_phone=OuterRef('client_phone'), started_at__gt=OuterRef('started_at'),
    ).filter(Q(direction='out') | Q(status=Call.Status.ANSWERED))
    qs = (_base(query, ctx, catalog.CALLS)
          .filter(direction='in').exclude(status=Call.Status.ANSWERED)
          .filter(date_filter(catalog.CALLS.date_fields[0], start, end))
          .annotate(called_back=Exists(later_contact))
          .select_related('client', 'user'))
    if query.options.get('only_unanswered'):
        qs = qs.filter(called_back=False)
    rows = []
    for call in qs.order_by('-started_at')[:query.limit]:
        rows.append({
            'id': call.pk,
            'primary': call.client.full_name if call.client_id else call.client_phone,
            'secondary': call.client_phone if call.client_id else '',
            'date': _iso(call.started_at), 'date_kind': 'datetime',
            'person': _name(call.user),
            'badge': ({'label': text(CALLED_BACK, ctx.lang), 'color': '#4caf50'} if call.called_back
                      else {'label': text(NOT_CALLED_BACK, ctx.lang), 'color': '#ef5350'}),
            'link': f'/clients/{call.client_id}' if call.client_id else '/calls',
        })
    return {'rows': rows}


# --- должники -------------------------------------------------------------------

DAYS = tr('дн.', 'd', 'kun')
PAYMENTS = tr('платежей', 'payments', "to'lov")


def debtors(query: ListQuery, ctx: Context):
    catalog.SCHEDULE.before(ctx)
    qs = _base(query, ctx, catalog.SCHEDULE).filter(status='OVERDUE')
    per_client = defaultdict(lambda: {'amount': Decimal(0), 'count': 0, 'oldest': None})
    for row in qs.values('client', 'currency', 'due_date').annotate(total=Sum('amount')).order_by():
        entry = per_client[row['client']]
        entry['amount'] += ctx.converter(row['total'], row['currency'], row['due_date'])
        entry['oldest'] = min(filter(None, [entry['oldest'], row['due_date']]))
    counts = defaultdict(int)
    for client_id in qs.values_list('client', flat=True):
        counts[client_id] += 1
    top = sorted(per_client.items(), key=lambda item: item[1]['amount'], reverse=True)[:query.limit]
    names = catalog.client_labels([client_id for client_id, _ in top], {})
    rows = []
    for client_id, entry in top:
        days = (ctx.today - entry['oldest']).days if entry['oldest'] else 0
        rows.append({
            'id': client_id, 'primary': names.get(client_id, ''),
            'secondary': f"{counts[client_id]} {text(PAYMENTS, ctx.lang)}",
            'amount': to_json(entry['amount'], 'money'), 'currency': ctx.converter.target,
            'badge': {'label': f"{days} {text(DAYS, ctx.lang)}", 'color': '#ef5350' if days > 30 else '#ffa726'},
            'link': f'/clients/{client_id}',
        })
    return {'rows': rows, 'currency': ctx.converter.target, 'missing_rates': sorted(ctx.converter.missing)}


# --- последние договоры ---------------------------------------------------------

DEAL_COLUMNS = [
    ('contract', tr('Договор', 'Contract', 'Shartnoma'), 'text'),
    ('client', tr('Клиент', 'Client', 'Mijoz'), 'text'),
    ('unit', tr('Объект', 'Unit', 'Obyekt'), 'text'),
    ('amount', tr('Сумма', 'Amount', 'Summa'), 'money'),
    ('paid', tr('Оплачено', 'Paid', "To'langan"), 'money'),
    ('remaining', tr('Осталось', 'Remaining', 'Qolgan'), 'money'),
    ('overdue', tr('Просрочено', 'Overdue', "Muddati o'tgan"), 'money'),
]


def recent_deals(query: ListQuery, ctx: Context):
    deals = list(_base(query, ctx, catalog.CONTRACTING)
                 .select_related('client', 'property__building__project')
                 .order_by('-contracted_on', '-id')[:query.limit])
    show_money = can_view(ctx.user, 'PAYMENT')
    paid = defaultdict(Decimal)
    remaining = defaultdict(Decimal)
    overdue = defaultdict(Decimal)
    oldest = {}
    if show_money and deals:
        currency_of = {deal.pk: deal.currency for deal in deals}
        converters = {}
        rows = (Payment.objects.filter(deal_id__in=list(currency_of), status__in=['PAID', 'PENDING', 'OVERDUE'])
                .values('deal_id', 'status', 'currency').annotate(total=Sum('amount')).order_by())
        for row in rows:
            target = currency_of[row['deal_id']] or ctx.converter.target
            convert = converters.setdefault(target, Converter(target, ctx.company))
            value = convert(row['total'], row['currency'], ctx.today)
            if row['status'] == 'PAID':
                paid[row['deal_id']] += value
            else:
                remaining[row['deal_id']] += value
            if row['status'] == 'OVERDUE':
                overdue[row['deal_id']] += value
        for deal_id, due in (Payment.objects.filter(deal_id__in=list(currency_of), status='OVERDUE')
                             .values_list('deal_id', 'due_date')):
            if deal_id not in oldest or due < oldest[deal_id]:
                oldest[deal_id] = due
    columns = [
        {'key': key, 'title': text(title, ctx.lang), 'kind': kind}
        for key, title, kind in DEAL_COLUMNS
        if show_money or key not in ('paid', 'remaining', 'overdue')
    ]
    result = []
    for deal in deals:
        prop = deal.property
        unit = ''
        if prop:
            unit = f'{prop.building.project.name} · {prop.building.name} · №{prop.unit_number}'
        row = {
            'id': deal.pk, 'link': f'/deals/{deal.pk}', 'currency': deal.currency,
            'contract': deal.contract_number or f'#{deal.pk}',
            'contract_date': _iso(deal.contracted_on),
            'client': deal.client.full_name, 'unit': unit,
            'amount': to_json(deal.contract_price, 'money'),
        }
        if show_money:
            row.update({
                'paid': to_json(paid[deal.pk], 'money'),
                'remaining': to_json(remaining[deal.pk], 'money'),
                'overdue': to_json(overdue[deal.pk], 'money') if overdue[deal.pk] else None,
                'overdue_days': (ctx.today - oldest[deal.pk]).days if deal.pk in oldest else None,
            })
        result.append(row)
    return {'columns': columns, 'rows': result}


# --- план-факт ------------------------------------------------------------------

PLAN_ROWS = [
    ('contracting_units', tr('Договоров, шт.', 'Contracts, pcs', 'Shartnomalar, dona'), 'count'),
    ('contracting_money', tr('Контрактация', 'Contracting', 'Kontraktatsiya'), 'money'),
    ('revenue_money', tr('Поступления', 'Receipts', 'Tushumlar'), 'money'),
]
PLAN_TARGET = {
    'company': tr('План компании (по проектам)', 'Company plan (by project)', "Kompaniya rejasi (loyihalar bo'yicha)"),
    'me': tr('Мой личный план', 'My personal plan', 'Mening shaxsiy rejam'),
}
PLAN_PERIODS = ('month', 'prev_month', 'quarter', 'year')


def _months(start: date, end: date):
    current = start.replace(day=1)
    while current <= end:
        yield current.year, current.month
        current = date(current.year + (current.month == 12), current.month % 12 + 1, 1)


def plan_fact(query: ListQuery, ctx: Context):
    period = query.period if query.period in PLAN_PERIODS else 'month'
    start, end = period_range(period, ctx.today)
    target = query.options.get('target') or 'company'
    months = list(_months(start, end))
    month_q = Q()
    for year, month in months:
        month_q |= Q(year=year, month=month)

    contracting = catalog.CONTRACTING
    receipts = catalog.RECEIPTS
    deals = scoped_queryset(ctx.user, contracting, ctx.as_dict()).filter(
        date_filter(contracting.date_fields[0], start, end))
    paid = scoped_queryset(ctx.user, receipts, ctx.as_dict()).filter(
        date_filter(receipts.date_fields[0], start, end)).exclude(catalog.BOOKING_FEE)

    if target == 'me':
        plans = EmployeePlan.objects.filter(month_q, employee=ctx.user)
        deals = deals.filter(created_by=ctx.user)
        paid = paid.filter(responsible_employee=ctx.user)
    else:
        if not can_view(ctx.user, 'REPORT'):
            return {'error': 'no_access'}
        from apps.realty.views import _filter_by_company_scope
        projects = _filter_by_company_scope(ctx.user, Project.objects.all(), 'company', 'PROJECT')
        if query.project:
            projects = projects.filter(pk=query.project)
        project_ids = list(projects.values_list('pk', flat=True))
        plans = Plan.objects.filter(month_q, project_id__in=project_ids)
        deals = deals.filter(property__building__project__in=project_ids)
        paid = paid.filter(Q(deal__property__building__project__in=project_ids))

    plan = plans.aggregate(units=Sum('contracting_units_plan'), money=Sum('contracting_money_plan'),
                           revenue=Sum('revenue_money_plan'))
    fact = {
        'units': deals.count(),
        'money': ctx.converter.total(deals.values_list('contract_price', 'currency', 'contracted_on')),
        'revenue': ctx.converter.total(paid.values_list('amount', 'currency', 'payment_date')),
    }
    rows = []
    for (key, title, kind), plan_key in zip(PLAN_ROWS, ('units', 'money', 'revenue'), strict=False):
        metrics = calculate_metrics(plan[plan_key], fact[plan_key], start, end, whole_units=kind == 'count')
        rows.append({
            'key': key, 'title': text(title, ctx.lang), 'kind': kind,
            'plan': to_json(metrics['plan'], kind), 'fact': to_json(metrics['fact'], kind),
            'percentage': to_json(metrics['percentage'], 'percent'),
            'forecast': to_json(metrics['forecast'], kind),
            'forecast_percentage': to_json(metrics['forecast_percentage'], 'percent'),
        })
    return {
        'rows': rows, 'target': target, 'currency': ctx.converter.target,
        'missing_rates': sorted(ctx.converter.missing),
        'period': {'key': period, 'from': start.isoformat(), 'to': end.isoformat()},
        'has_plan': any(plan.values()),
    }


LISTS = [
    ListWidget('upcoming_meetings', 'tasks', tr('Ближайшие встречи', 'Upcoming meetings', 'Yaqin uchrashuvlar'),
               tr('Назначенные встречи с сегодняшнего дня', 'Planned meetings from today',
                  'Bugundan boshlab rejalashtirilgan uchrashuvlar'),
               'MEETING', upcoming_meetings),
    ListWidget('open_tasks', 'tasks', tr('Открытые задачи', 'Open tasks', 'Ochiq vazifalar'),
               tr('Сначала просроченные, затем по сроку', 'Overdue first, then by deadline',
                  "Avval muddati o'tganlar, keyin muddat bo'yicha"),
               'TASK', open_tasks, mine_default=True),
    ListWidget('recent_leads', 'leads', tr('Последние заявки', 'Latest leads', "So'nggi arizalar"),
               tr('Новые заявки со статусом и источником', 'New leads with status and source',
                  'Holati va manbasi bilan yangi arizalar'),
               'APPLICATION', recent_leads),
    ListWidget('missed_calls', 'calls', tr('Пропущенные звонки', 'Missed calls', "O'tkazib yuborilgan qo'ng'iroqlar"),
               tr('Входящие без ответа и перезвонили ли клиенту', 'Unanswered incoming calls and whether we called back',
                  "Javobsiz kiruvchi qo'ng'iroqlar va mijozga qayta qo'ng'iroq qilinganmi"),
               'CALL', missed_calls, has_period=True,
               options={'only_unanswered': [(False, tr('Все', 'All', 'Hammasi')),
                                            (True, tr('Только без перезвона', 'Only not called back',
                                                      "Faqat qayta qo'ng'iroq qilinmaganlar"))]}),
    ListWidget('debtors', 'finance', tr('Крупнейшие должники', 'Top debtors', 'Eng katta qarzdorlar'),
               tr('Клиенты с наибольшей просрочкой', 'Clients with the largest overdue amount',
                  "Muddati o'tgan qarzi eng katta mijozlar"),
               'PAYMENT', debtors),
    ListWidget('recent_deals', 'sales', tr('Последние договоры', 'Latest contracts', "So'nggi shartnomalar"),
               tr('Договоры с суммой, оплатой и просрочкой', 'Contracts with amount, payments and overdue',
                  "Summa, to'lov va kechikish bilan shartnomalar"),
               'DEAL', recent_deals, chart='table'),
    ListWidget('plan_fact', 'sales', tr('План-факт', 'Plan vs actual', 'Reja va fakt'),
               tr('Выполнение плана продаж и прогноз на конец периода',
                  'Sales plan progress and forecast for the period end',
                  "Sotuv rejasining bajarilishi va davr oxiriga prognoz"),
               'DEAL', plan_fact, chart='plan_fact', has_period=True, default_period='month', has_mine=False,
               options={'target': [(k, v) for k, v in PLAN_TARGET.items()]}),
]
LIST_BY_KEY = {item.key: item for item in LISTS}


def list_available(user, item: ListWidget) -> bool:
    return all(can_view(user, r) for r in (item.resource, *item.extra_resources))


def run_list(query: ListQuery, ctx: Context) -> dict:
    return query.widget.build(query, ctx)
