"""
Отчёты на данных дашборда: всё, что можно вывести графиком, — ещё и таблицей.

Раздел «Отчёты» строит таблицу по тем же наборам данных, показателям и
разрезам, что и дашборд (catalog.py, engine.py):

* без второго разреза — строки по значениям разреза (менеджер, проект,
  месяц…), столбцы — все показатели набора;
* со вторым разрезом — сводная: строки по первому разрезу, столбцы по
  второму, в клетках выбранный показатель, справа и внизу итоги;
* «Быстрые отчёты» — готовые сочетания с понятными названиями.

Права: раздел «Отчёты» (REPORT) и право просмотра раздела самих данных;
ширина выборки — по области права на отчёты, а не на дашборд. Выгрузка в
Excel — тем же адресом с ``export=excel``: таблица на первом листе,
параметры отчёта на втором.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from django.http import HttpResponse
from django.utils import timezone

from apps.common import excel_ready
from apps.table_export import TOTAL, tr, write_sheet

from .catalog import BY_KEY, DATASETS
from .engine import PERIODS, WidgetQuery, dataset_available, make_context, run, text

MAX_ROWS = 500
MAX_COLUMNS = 40


@dataclass(frozen=True)
class QuickReport:
    key: str
    title: dict
    dataset: str
    group_by: str | None
    period: str = 'month'
    split: str | None = None
    measure: str | None = None
    date_field: str | None = None


QUICK_REPORTS = [
    QuickReport('leads_status', tr('Воронка заявок по статусам', 'Lead funnel by status', "Arizalar voronkasi holatlar bo'yicha"),
                'leads', 'status'),
    QuickReport('leads_source', tr('Заявки по источникам', 'Leads by source', "Arizalar manbalar bo'yicha"),
                'leads', 'lead_source'),
    QuickReport('leads_campaign', tr('Заявки по рекламным кампаниям', 'Leads by campaign', "Arizalar kampaniyalar bo'yicha"),
                'leads', 'campaign'),
    QuickReport('leads_manager', tr('Заявки и конверсия по менеджерам', 'Leads and conversion by manager',
                                    "Arizalar va konversiya menejerlar bo'yicha"), 'leads', 'manager'),
    QuickReport('leads_rejection', tr('Причины отказа', 'Rejection reasons', 'Rad etish sabablari'),
                'leads', 'rejection_reason'),
    QuickReport('leads_month', tr('Заявки по месяцам и источникам', 'Leads by month and source',
                                  "Arizalar oylar va manbalar bo'yicha"),
                'leads', 'month', period='last_12m', split='lead_source', measure='count'),
    QuickReport('clients_manager', tr('Новые клиенты по менеджерам', 'New clients by manager',
                                      "Yangi mijozlar menejerlar bo'yicha"), 'clients', 'manager'),
    QuickReport('contracting_manager', tr('Контрактация по менеджерам', 'Contracting by manager',
                                          "Kontraktatsiya menejerlar bo'yicha"), 'contracting', 'manager'),
    QuickReport('contracting_project', tr('Контрактация по проектам и домам', 'Contracting by project and building',
                                          "Kontraktatsiya loyihalar va binolar bo'yicha"), 'contracting', 'building'),
    QuickReport('contracting_month', tr('Контрактация по месяцам', 'Contracting by month', "Kontraktatsiya oylar bo'yicha"),
                'contracting', 'month', period='last_12m'),
    QuickReport('contracting_type', tr('Продажи по типам объектов', 'Sales by unit type', "Sotuvlar obyekt turlari bo'yicha"),
                'contracting', 'property_type', period='year'),
    QuickReport('deals_status', tr('Сделки по статусам и менеджерам', 'Deals by status and manager',
                                   "Bitimlar holatlar va menejerlar bo'yicha"),
                'deals', 'manager', period='year', split='status', measure='count'),
    QuickReport('bookings_manager', tr('Брони по менеджерам', 'Bookings by manager', "Bronlar menejerlar bo'yicha"),
                'bookings', 'manager', split='status', measure='count'),
    QuickReport('receipts_month', tr('Поступления по месяцам', 'Receipts by month', "Tushumlar oylar bo'yicha"),
                'receipts', 'month', period='last_12m'),
    QuickReport('receipts_project', tr('Поступления по проектам', 'Receipts by project', "Tushumlar loyihalar bo'yicha"),
                'receipts', 'project'),
    QuickReport('receipts_method', tr('Поступления наличными и безналичными', 'Receipts by method',
                                      "Tushumlar to'lov usuli bo'yicha"), 'receipts', 'method'),
    QuickReport('schedule_month', tr('План поступлений по месяцам', 'Expected payments by month',
                                     "Kutilayotgan to'lovlar oylar bo'yicha"), 'schedule', 'month', period='next_6m'),
    QuickReport('debt_aging', tr('Просроченная задолженность по срокам', 'Overdue debt by age',
                                 "Muddati o'tgan qarz muddatlar bo'yicha"), 'schedule', 'aging', period='all'),
    QuickReport('debt_manager', tr('Задолженность по ответственным', 'Debt by responsible',
                                   "Qarz mas'ullar bo'yicha"), 'schedule', 'manager', period='all'),
    QuickReport('debt_client', tr('Должники', 'Debtors', 'Qarzdorlar'), 'schedule', 'client', period='all'),
    QuickReport('inventory_status', tr('Склад по статусам', 'Inventory by status', "Ombor holatlar bo'yicha"),
                'inventory', 'status'),
    QuickReport('inventory_building', tr('Остатки по домам', 'Stock by building', "Qoldiq binolar bo'yicha"),
                'inventory', 'building', split='status', measure='count'),
    QuickReport('inventory_floor', tr('Остатки по этажам', 'Stock by floor', "Qoldiq qavatlar bo'yicha"),
                'inventory', 'floor', split='status', measure='count'),
    QuickReport('calls_employee', tr('Звонки по сотрудникам', 'Calls by employee', "Qo'ng'iroqlar xodimlar bo'yicha"),
                'calls', 'employee'),
    QuickReport('calls_hour', tr('Звонки по часам', 'Calls by hour', "Qo'ng'iroqlar soatlar bo'yicha"), 'calls', 'hour'),
    QuickReport('calls_result', tr('Результаты звонков', 'Call outcomes', "Qo'ng'iroq natijalari"), 'calls', 'result'),
    QuickReport('meetings_executor', tr('Встречи по исполнителям', 'Meetings by executor',
                                        "Uchrashuvlar ijrochilar bo'yicha"), 'meetings', 'executor'),
    QuickReport('tasks_assignee', tr('Задачи по исполнителям', 'Tasks by assignee', "Vazifalar ijrochilar bo'yicha"),
                'tasks', 'assignee'),
    QuickReport('tasks_creator', tr('Кто ставит задачи', 'Tasks by creator', "Vazifa beruvchilar"), 'tasks', 'creator'),
]
QUICK_BY_KEY = {report.key: report for report in QUICK_REPORTS}

SHEET_PARAMS = tr('Параметры', 'Parameters', 'Parametrlar')
PARAM_LABELS = {
    'report': tr('Отчёт', 'Report', 'Hisobot'),
    'dataset': tr('Данные', 'Data', "Ma'lumotlar"),
    'period': tr('Период', 'Period', 'Davr'),
    'project': tr('Проект', 'Project', 'Loyiha'),
    'currency': tr('Валюта сумм', 'Currency', 'Summalar valyutasi'),
    'missing': tr('Нет курса (суммы не учтены)', 'No exchange rate (amounts left out)', "Kurs yo'q (summalar hisobga olinmagan)"),
    'built': tr('Сформирован', 'Generated', 'Tuzilgan'),
}
ALL_PERIOD = tr('Всё время', 'All time', 'Butun davr')
ALL_PROJECTS = tr('Все проекты', 'All projects', 'Barcha loyihalar')


def available_datasets(user):
    return [dataset for dataset in DATASETS if dataset_available(user, dataset)]


def quick_reports(user, lang):
    available = {dataset.key for dataset in available_datasets(user)}
    return [
        {'key': r.key, 'title': text(r.title, lang), 'dataset': r.dataset, 'group_by': r.group_by,
         'split': r.split, 'measure': r.measure, 'period': r.period, 'date_field': r.date_field}
        for r in QUICK_REPORTS if r.dataset in available
    ]


class ReportError(ValueError):
    pass


def _parse_date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ReportError('bad_date') from None


def build_table(user, params, lang) -> dict:
    """Таблица отчёта по параметрам запроса (словарь строк)."""
    dataset = BY_KEY.get(params.get('dataset') or '')
    if dataset is None or not dataset_available(user, dataset):
        raise ReportError('no_access')
    group_by = dataset.dimension(params.get('group_by')) if params.get('group_by') else None
    split = dataset.dimension(params.get('split')) if params.get('split') and group_by else None
    if split is not None and split.key == group_by.key:
        split = None
    period = params.get('period') or 'month'
    if period not in PERIODS:
        period = 'month'
    project = params.get('project')
    try:
        project = int(project) if project not in (None, '') else None
    except (TypeError, ValueError):
        project = None

    if split is not None:
        measure = dataset.measure(params.get('measure') or '') or dataset.measures[0]
        measures = [measure]
    else:
        measures = list(dataset.measures)

    ctx = make_context(user, lang, scope='REPORT')
    query = WidgetQuery(
        dataset=dataset, measures=measures, group_by=group_by, split=split,
        mine=params.get('mine') in ('true', '1', True), limit=MAX_ROWS, split_limit=MAX_COLUMNS,
        date_field=dataset.date_field(params.get('date_field')),
        period=period, start=_parse_date(params.get('from')), end=_parse_date(params.get('to')),
        project=project, sort='auto',
    )
    result = run(query, ctx)
    if group_by is not None and group_by.kind == 'time':
        for category in result['categories']:
            category['label'] = time_label(category['key'], group_by.bucket, lang)
    if split is not None and split.kind == 'time':
        for series in result['series']:
            series['label'] = time_label(series['key'], split.bucket, lang)

    group_title = text(group_by.title, lang) if group_by else ''
    if split is None:
        columns = [{'key': m['key'], 'title': m['title'], 'kind': m['kind']} for m in result['measures']]
        if group_by:
            rows = [
                {'key': category['key'], 'label': category['label'],
                 'values': [series['data'][index] for series in result['series']]}
                for index, category in enumerate(result['categories'])
            ]
        else:
            rows = []
        total = [result['totals'][m['key']] for m in result['measures']]
        row_totals = False
    else:
        kind = result['measures'][0]['kind']
        additive = measures[0].additive
        columns = [{'key': str(series['key']), 'title': series['label'], 'kind': kind} for series in result['series']]
        rows = []
        for index, category in enumerate(result['categories']):
            values = [series['data'][index] for series in result['series']]
            rows.append({'key': category['key'], 'label': category['label'], 'values': values})
        row_totals = additive
        if additive:
            columns.append({'key': '__total__', 'title': text(TOTAL, lang), 'kind': kind})
            for row in rows:
                row['values'].append(_round(sum(v or 0 for v in row['values']), kind))
            total = [_round(sum(row['values'][i] or 0 for row in rows), kind) for i in range(len(columns) - 1)]
            total.append(result['totals'][measures[0].key])
        else:
            total = [None] * len(columns)

    return {
        'dataset': dataset.key,
        'dataset_title': text(dataset.title, lang),
        'group_by': group_by.key if group_by else None,
        'group_title': group_title,
        'split': split.key if split else None,
        'split_title': text(split.title, lang) if split else None,
        'measure': measures[0].key if split else None,
        'measure_title': text(measures[0].title, lang) if split else None,
        'columns': columns,
        'rows': rows,
        'total': total,
        'row_totals': row_totals,
        'truncated': len(rows) >= MAX_ROWS,
        'period': result['period'],
        'currency': result['currency'],
        'missing_rates': result['missing_rates'],
        'snapshot': dataset.snapshot,
    }


MONTHS = {
    'ru': ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь',
           'Ноябрь', 'Декабрь'],
    'en': ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
           'November', 'December'],
    'uz': ['Yanvar', 'Fevral', 'Mart', 'Aprel', 'May', 'Iyun', 'Iyul', 'Avgust', 'Sentabr', 'Oktabr', 'Noyabr',
           'Dekabr'],
}
WEEK_FROM = tr('Неделя с {date}', 'Week of {date}', '{date} dan hafta')


def time_label(key, bucket, lang):
    """Подпись отрезка времени: «Декабрь 2026», «20.12.2026», «Неделя с 14.12.2026»."""
    try:
        day = date.fromisoformat(str(key)[:10])
    except ValueError:
        return str(key)
    if bucket == 'month':
        return f"{MONTHS.get(lang, MONTHS['ru'])[day.month - 1]} {day.year}"
    if bucket == 'week':
        return text(WEEK_FROM, lang).format(date=day.strftime('%d.%m.%Y'))
    return day.strftime('%d.%m.%Y')


def _round(value, kind):
    if kind == 'count':
        return int(round(value))
    return round(float(value), 2)


def excel_response(table: dict, title: str, lang: str, project_name: str | None) -> HttpResponse:
    import pandas as pd

    header = [table['group_title'] or text(TOTAL, lang)] + [column['title'] for column in table['columns']]
    body = [[row['label']] + row['values'] for row in table['rows']]
    body.append([text(TOTAL, lang)] + list(table['total']))
    frame = pd.DataFrame(body, columns=header)

    period = table['period']
    if table['snapshot']:
        period_text = timezone.localdate().strftime('%d.%m.%Y')
    elif period.get('from') or period.get('to'):
        def fmt(value):
            return date.fromisoformat(value).strftime('%d.%m.%Y') if value else '…'
        period_text = f"{fmt(period.get('from'))} — {fmt(period.get('to'))}"
    else:
        period_text = text(ALL_PERIOD, lang)
    params = [
        (PARAM_LABELS['report'], title),
        (PARAM_LABELS['dataset'], table['dataset_title']),
        (PARAM_LABELS['period'], period_text),
        (PARAM_LABELS['project'], project_name or text(ALL_PROJECTS, lang)),
        (PARAM_LABELS['currency'], table['currency']),
    ]
    if table['missing_rates']:
        params.append((PARAM_LABELS['missing'], ', '.join(table['missing_rates'])))
    params.append((PARAM_LABELS['built'], timezone.localtime().strftime('%d.%m.%Y %H:%M')))
    info = pd.DataFrame([[text(label, lang), value] for label, value in params], columns=['', ' '])

    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    stamp = timezone.localtime().strftime('%Y-%m-%d_%H-%M')
    response['Content-Disposition'] = f'attachment; filename=report_{table["dataset"]}_{stamp}.xlsx'
    with pd.ExcelWriter(response, engine='openpyxl') as writer:
        write_sheet(writer, excel_ready(frame), title)
        write_sheet(writer, info, text(SHEET_PARAMS, lang))
    return response
