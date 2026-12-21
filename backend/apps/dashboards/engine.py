"""
Расчёт данных виджета дашборда.

Виджет — это вопрос к одному набору данных каталога (``catalog.py``):
«какие показатели, в разрезе чего, за какой период, с какими отборами».
Отсюда один и тот же расчёт рисуется числом, столбиками, линией, кругом
или таблицей — вид выбирает сотрудник, данные от вида не зависят.

Права. Набор доступен, только если у сотрудника есть просмотр его раздела
(заявки, сделки, платежи…). Записи отбираются так же, как в самом разделе
(``get_filtered_queryset``), но не шире области дашборда: менеджер с
дашбордом «только свои» не увидит на нём цифры всей компании, даже если в
разделе ему открыто больше. Так же работал прежний дашборд.

Деньги. Суммы бывают в разных валютах. Они группируются в базе по
(разрез, валюта, дата) и приводятся к валюте сделок компании по курсу на
дату события — как в отчётах план-факт. Валюты без курса не складываются
молча: они возвращаются списком ``missing_rates``.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Callable

from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, F, Q, Sum
from django.db.models.functions import (
    ExtractHour, ExtractIsoWeekDay, TruncDate, TruncMonth, TruncWeek,
)
from django.utils import timezone

from apps.finances.currency import Converter, company_base_currency, user_company
from apps.table_export import EMPTY, tr
from permissions.backends import get_filtered_queryset, get_user_max_scope

# ---------------------------------------------------------------------------
# Периоды
# ---------------------------------------------------------------------------

PERIODS = {
    'today': tr('Сегодня', 'Today', 'Bugun'),
    'yesterday': tr('Вчера', 'Yesterday', 'Kecha'),
    'week': tr('Эта неделя', 'This week', 'Shu hafta'),
    'last_7': tr('Последние 7 дней', 'Last 7 days', "So'nggi 7 kun"),
    'month': tr('Этот месяц', 'This month', 'Shu oy'),
    'last_30': tr('Последние 30 дней', 'Last 30 days', "So'nggi 30 kun"),
    'prev_month': tr('Прошлый месяц', 'Last month', "O'tgan oy"),
    'quarter': tr('Этот квартал', 'This quarter', 'Shu chorak'),
    'year': tr('Этот год', 'This year', 'Shu yil'),
    'last_12m': tr('Последние 12 месяцев', 'Last 12 months', "So'nggi 12 oy"),
    'next_30': tr('Следующие 30 дней', 'Next 30 days', 'Keyingi 30 kun'),
    'next_6m': tr('Следующие 6 месяцев', 'Next 6 months', 'Keyingi 6 oy'),
    'all': tr('За всё время', 'All time', 'Butun davr'),
    'custom': tr('Свой период', 'Custom range', "O'z davri"),
}

OTHER = tr('Остальные', 'Other', 'Boshqalar')


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _add_months(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 + months
    year, month = divmod(month_index, 12)
    return date(year, month + 1, 1)


def _parse_date(value) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def period_range(key: str, today: date, start=None, end=None) -> tuple[date | None, date | None]:
    """Границы периода включительно; (None, None) — без ограничения."""
    if key == 'today':
        return today, today
    if key == 'yesterday':
        day = today - timedelta(days=1)
        return day, day
    if key == 'week':
        monday = today - timedelta(days=today.weekday())
        return monday, monday + timedelta(days=6)
    if key == 'last_7':
        return today - timedelta(days=6), today
    if key == 'last_30':
        return today - timedelta(days=29), today
    if key == 'prev_month':
        first = _add_months(today.replace(day=1), -1)
        return first, _month_end(first)
    if key == 'quarter':
        first = date(today.year, (today.month - 1) // 3 * 3 + 1, 1)
        return first, _month_end(_add_months(first, 2))
    if key == 'year':
        return date(today.year, 1, 1), date(today.year, 12, 31)
    if key == 'last_12m':
        return _add_months(today.replace(day=1), -11), _month_end(today)
    if key == 'next_30':
        return today, today + timedelta(days=29)
    if key == 'next_6m':
        return today.replace(day=1), _month_end(_add_months(today.replace(day=1), 5))
    if key == 'all':
        return None, None
    if key == 'custom':
        start, end = _parse_date(start), _parse_date(end)
        if start and end and start > end:
            start, end = end, start
        if start or end:
            return start, end
    # «Этот месяц» — и по умолчанию, и для неизвестного ключа
    return today.replace(day=1), _month_end(today)


def previous_range(start: date, end: date) -> tuple[date, date]:
    """Такой же отрезок перед периодом: месяц — прошлый месяц, иначе те же дни."""
    if start.day == 1 and end == _month_end(end):
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        first = _add_months(start, -months)
        return first, _month_end(_add_months(first, months - 1))
    days = (end - start).days + 1
    return start - timedelta(days=days), start - timedelta(days=1)


# ---------------------------------------------------------------------------
# Описание наборов данных
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Part:
    """
    Слагаемое показателя.

    Либо агрегат базы (``fn`` над ``field``), либо денежная сумма
    ``money = (сумма, валюта, дата курса)`` — её приводят к валюте компании.
    ``where`` отбирает строки только для этого слагаемого.
    """
    fn: str = 'count'  # count | count_distinct | sum | avg
    field: str = 'id'
    where: Any = None  # Q или функция ctx -> Q
    money: tuple[str, str, str | None] | None = None


@dataclass(frozen=True)
class Measure:
    key: str
    title: dict
    # count | money | percent | seconds | minutes | area | number
    kind: str = 'count'
    parts: dict = field(default_factory=lambda: {'value': Part()})
    combine: Callable[[dict], Any] | None = None
    # Можно ли складывать значения разных групп (для «Остальных» и долей круга)
    additive: bool = True


@dataclass(frozen=True)
class Dimension:
    """
    Разрез. ``expr`` — путь к полю или выражение базы; подписи и цвета
    берутся из ``choices`` (перечни) или ``labels`` (справочники: люди,
    проекты). Разрез с ``choices`` можно использовать и как отбор.
    """
    key: str
    title: dict
    expr: Any = None
    kind: str = 'category'  # category | time | ordinal
    labels: Callable[[set, dict], dict] | None = None
    choices: Callable[[dict], list] | None = None  # [(value, title, color)]
    filter_field: str | None = None
    bucket: str | None = None  # day | week | month — для времени
    # Выражение, зависящее от сегодняшней даты (например, срок просрочки)
    make: Callable[[dict], Any] | None = None


@dataclass(frozen=True)
class DateField:
    key: str
    title: dict
    field: str
    is_datetime: bool = True


@dataclass
class Dataset:
    key: str
    section: str
    title: dict
    description: dict
    model: Any
    resource: str
    measures: list[Measure]
    dimensions: list[Dimension] = field(default_factory=list)
    date_fields: list[DateField] = field(default_factory=list)
    # Постоянный отбор набора (например, только оплаченные платежи)
    base: Callable[[Any, dict], Any] | None = None
    owner: str | None = None  # чьё — для отбора «только мои»
    owner_title: dict | None = None
    project: Callable[[int], Q] | None = None  # условие «в этом проекте»
    default_period: str = 'month'
    snapshot: bool = False  # состояние на сейчас, без периода
    link: str = ''
    # Перед расчётом: например, освежить просрочку платежей
    before: Callable[[Any], None] | None = None
    extra_resources: tuple = ()

    def measure(self, key):
        return next((m for m in self.measures if m.key == key), None)

    def dimension(self, key):
        for dim in self.all_dimensions():
            if dim.key == key:
                return dim
        return None

    def date_field(self, key=None):
        if not self.date_fields:
            return None
        return next((d for d in self.date_fields if d.key == key), self.date_fields[0])

    def all_dimensions(self):
        """Разрезы набора и временные разрезы по каждой его дате."""
        dims = list(self.dimensions)
        for spec in self.date_fields[:1]:
            dims.extend(time_dimensions(spec))
        return dims


TIME_TITLES = {
    'day': tr('По дням', 'By day', "Kunlar bo'yicha"),
    'week': tr('По неделям', 'By week', "Haftalar bo'yicha"),
    'month': tr('По месяцам', 'By month', "Oylar bo'yicha"),
    'hour': tr('По часам суток', 'By hour of day', "Soatlar bo'yicha"),
    'weekday': tr('По дням недели', 'By weekday', "Hafta kunlari bo'yicha"),
}
WEEKDAYS = {
    1: tr('Пн', 'Mon', 'Du'), 2: tr('Вт', 'Tue', 'Se'), 3: tr('Ср', 'Wed', 'Ch'),
    4: tr('Чт', 'Thu', 'Pa'), 5: tr('Пт', 'Fri', 'Ju'), 6: tr('Сб', 'Sat', 'Sh'),
    7: tr('Вс', 'Sun', 'Ya'),
}


def time_dimensions(spec: DateField) -> list[Dimension]:
    """
    Временные разрезы строятся по выбранной в виджете дате, поэтому выражение
    подставляется при расчёте (см. ``_dimension_expr``).
    """
    dims = [
        Dimension('day', TIME_TITLES['day'], kind='time', bucket='day'),
        Dimension('week', TIME_TITLES['week'], kind='time', bucket='week'),
        Dimension('month', TIME_TITLES['month'], kind='time', bucket='month'),
        Dimension('weekday', TIME_TITLES['weekday'], kind='ordinal', bucket='weekday'),
    ]
    if spec.is_datetime:
        dims.append(Dimension('hour', TIME_TITLES['hour'], kind='ordinal', bucket='hour'))
    return dims


def _dimension_expr(dim: Dimension, date_spec: DateField | None, ctx: 'Context'):
    if dim.make:
        return dim.make(ctx.as_dict())
    if dim.bucket in ('day', 'week', 'month', 'hour', 'weekday'):
        if date_spec is None:
            return None
        name = date_spec.field
        if dim.bucket == 'day':
            return TruncDate(name) if date_spec.is_datetime else F(name)
        if dim.bucket == 'week':
            return TruncWeek(name, output_field=_date_output())
        if dim.bucket == 'month':
            return TruncMonth(name, output_field=_date_output())
        if dim.bucket == 'hour':
            return ExtractHour(name)
        return ExtractIsoWeekDay(name)
    if isinstance(dim.expr, str):
        return F(dim.expr)
    return dim.expr


def _date_output():
    from django.db.models import DateField as ModelDateField
    return ModelDateField()


# ---------------------------------------------------------------------------
# Подписи
# ---------------------------------------------------------------------------

def user_labels(ids, ctx):
    users = get_user_model().objects.filter(pk__in=[i for i in ids if i is not None])
    return {u.pk: (u.get_full_name() or u.username) for u in users}


def model_labels(model, attr='name'):
    def labels(ids, ctx):
        rows = model.objects.filter(pk__in=[i for i in ids if i is not None])
        return {row.pk: getattr(row, attr) for row in rows}
    return labels


def static_choices(mapping: dict, colors: dict | None = None):
    """Перечень: {значение: подпись} — порядок словаря и есть порядок на графике."""
    def choices(ctx):
        return [(value, title, (colors or {}).get(value)) for value, title in mapping.items()]
    return choices


def text(value, lang):
    if isinstance(value, dict):
        return value.get(lang) or value.get('ru') or ''
    return '' if value is None else str(value)


# ---------------------------------------------------------------------------
# Права и выборка
# ---------------------------------------------------------------------------

def can_view(user, resource: str) -> bool:
    return get_user_max_scope(user, resource) is not None


def dataset_available(user, dataset: Dataset) -> bool:
    return all(can_view(user, r) for r in (dataset.resource, *dataset.extra_resources))


def scoped_queryset(user, dataset: Dataset, ctx):
    """Записи набора в пределах прав сотрудника и области дашборда."""
    manager = dataset.model._default_manager
    if dataset.resource == 'PROPERTY':
        # Объекты — склад компании: «своих» у них нет, отбор как в разделе
        from apps.realty.views import _filter_by_company_scope
        allowed = _filter_by_company_scope(user, manager.all(), 'building__project__company', 'PROPERTY')
    else:
        allowed = get_filtered_queryset(
            user, manager.all(), dataset.resource,
            # Область — по разделу, откуда смотрят: дашборд или отчёты
            max_scope=get_user_max_scope(user, ctx.get('scope') or 'DASHBOARD'),
        )
    base = manager.all()
    if dataset.base:
        base = dataset.base(base, ctx)
    if allowed.query.is_empty():
        return base.none()
    if allowed.query.where:
        # Через подзапрос: отбор прав соединяет таблицы (заявки клиента,
        # отдел автора) и иначе размножал бы строки при подсчёте сумм
        base = base.filter(pk__in=allowed.values('pk'))
    return base.order_by()


def date_filter(spec: DateField, start, end) -> Q:
    name = f'{spec.field}__date' if spec.is_datetime else spec.field
    q = Q()
    if start:
        q &= Q(**{f'{name}__gte': start})
    if end:
        q &= Q(**{f'{name}__lte': end})
    return q


# ---------------------------------------------------------------------------
# Расчёт
# ---------------------------------------------------------------------------

AGGREGATES = {
    'count': lambda f, where: Count(f, filter=where),
    'count_distinct': lambda f, where: Count(f, filter=where, distinct=True),
    'sum': lambda f, where: Sum(f, filter=where),
    'avg': lambda f, where: Avg(f, filter=where),
}


@dataclass
class Context:
    user: Any
    lang: str
    today: date
    company: Any
    converter: Converter
    # Чьё право задаёт ширину выборки: DASHBOARD для дашборда, REPORT для отчётов
    scope: str = 'DASHBOARD'

    def as_dict(self):
        return {
            'user': self.user, 'lang': self.lang, 'today': self.today,
            'company': self.company, 'company_id': getattr(self.company, 'pk', None),
            'now': timezone.now(), 'scope': self.scope,
        }


def make_context(user, lang, scope='DASHBOARD') -> Context:
    company = user_company(user)
    return Context(
        user=user, lang=lang, today=timezone.localdate(), company=company,
        converter=Converter(company_base_currency(company), company), scope=scope,
    )


def _number(value):
    if value is None:
        return 0
    return value


def compute_parts(qs, group_exprs: list, measures: list[Measure], ctx: Context) -> dict:
    """
    Значения слагаемых по группам: {(g0, g1): {'мера__часть': значение}}.

    Агрегаты базы считаются одним запросом на все показатели, каждая
    денежная часть — своим запросом с разбивкой по валюте и дате.
    """
    annotations = {f'g{i}': expr for i, expr in enumerate(group_exprs)}
    group_keys = list(annotations)
    results: dict = defaultdict(dict)

    sql = {}
    money_parts = []
    for measure in measures:
        for name, part in measure.parts.items():
            key = f'{measure.key}__{name}'
            if part.money:
                money_parts.append((key, part))
            else:
                sql[key] = AGGREGATES[part.fn](part.field, _where(part, ctx))

    if sql:
        if group_keys:
            rows = qs.annotate(**annotations).values(*group_keys).annotate(**sql).order_by()
        else:
            rows = [qs.aggregate(**sql)]
        for row in rows:
            results[tuple(row[k] for k in group_keys)].update({k: row[k] for k in sql})

    for key, part in money_parts:
        amount, currency, on = part.money
        where = _where(part, ctx)
        part_qs = qs.filter(where) if where is not None else qs
        extra = {'zcur': F(currency)}
        if on:
            extra['zon'] = F(on)
        rows = (part_qs.annotate(**annotations, **extra)
                .values(*group_keys, *extra).annotate(zsum=Sum(amount)).order_by())
        for row in rows:
            gkey = tuple(row[k] for k in group_keys)
            value = ctx.converter(row['zsum'], row['zcur'], row.get('zon') or ctx.today)
            results[gkey][key] = results[gkey].get(key, Decimal(0)) + value
    return results


def _where(part: Part, ctx: 'Context'):
    """Условие слагаемого; функция — если оно зависит от текущего момента."""
    if part.where is None or isinstance(part.where, Q):
        return part.where
    return part.where(ctx.as_dict())


def measure_value(measure: Measure, values: dict):
    parts = {name: values.get(f'{measure.key}__{name}') for name in measure.parts}
    if measure.combine:
        return measure.combine({k: (v if v is not None else 0) for k, v in parts.items()})
    if len(parts) == 1:
        value = next(iter(parts.values()))
        part = next(iter(measure.parts.values()))
        return value if part.fn == 'avg' else _number(value)
    return None


def ratio(numerator, denominator, scale=100):
    numerator, denominator = Decimal(numerator or 0), Decimal(denominator or 0)
    if not denominator:
        return None
    return numerator / denominator * scale


def to_json(value, kind):
    if value is None:
        return None
    if kind in ('count',):
        return int(round(value))
    if kind == 'percent':
        return round(float(value), 1)
    if kind in ('seconds', 'minutes'):
        return round(float(value), 1)
    return round(float(value), 2)


def _json_key(value):
    if isinstance(value, datetime):
        value = timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _time_buckets(bucket, start, end, present):
    """Все отрезки периода — чтобы на графике были и дни без событий."""
    present = sorted(p for p in present if p is not None)
    if start is None and present:
        start = present[0]
    if end is None and present:
        end = present[-1]
    if not start or not end:
        return present
    if isinstance(start, datetime):
        start = start.date()
    if isinstance(end, datetime):
        end = end.date()
    buckets = []
    if bucket == 'day':
        current = start
        while current <= end and len(buckets) < 800:
            buckets.append(current)
            current += timedelta(days=1)
    elif bucket == 'week':
        current = start - timedelta(days=start.weekday())
        while current <= end and len(buckets) < 300:
            buckets.append(current)
            current += timedelta(days=7)
    else:
        current = start.replace(day=1)
        while current <= end and len(buckets) < 240:
            buckets.append(current)
            current = _add_months(current, 1)
    return buckets


def _normalize_time(value):
    if isinstance(value, datetime):
        return timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    return value


def label_map(dim: Dimension, raw_values, ctx: Context) -> dict:
    """{значение: (подпись, цвет)} для разреза."""
    lang = ctx.lang
    result = {}
    if dim.choices:
        for value, title, color in dim.choices(ctx.as_dict()):
            result[value] = (text(title, lang), color)
    elif dim.labels:
        for value, title in dim.labels(set(raw_values), ctx.as_dict()).items():
            result[value] = (text(title, lang), None)
    if dim.bucket == 'weekday':
        result = {k: (text(v, lang), None) for k, v in WEEKDAYS.items()}
    if dim.bucket == 'hour':
        result = {h: (f'{h:02d}:00', None) for h in range(24)}
    for value in raw_values:
        if value not in result:
            result[value] = (text(EMPTY, lang) if value in (None, '') else str(value), None)
    return result


def choice_order(dim: Dimension, ctx: Context) -> list:
    if dim.choices:
        return [value for value, _, _ in dim.choices(ctx.as_dict())]
    return []


@dataclass
class WidgetQuery:
    dataset: Dataset
    measures: list[Measure]
    group_by: Dimension | None = None
    split: Dimension | None = None
    where: dict = field(default_factory=dict)
    mine: bool = False
    limit: int = 10
    date_field: DateField | None = None
    period: str = 'month'
    start: Any = None
    end: Any = None
    project: int | None = None
    compare: bool = False
    sort: str = 'auto'  # auto (перечни — по порядку, прочее — по значению) | value | label
    # Сколько значений второго разреза показывать до «Остальных»: на графике
    # больше восьми серий не читаются, в таблице отчёта — можно больше
    split_limit: int = 8


def filtered_queryset(query: WidgetQuery, ctx: Context, start, end):
    dataset = query.dataset
    qs = scoped_queryset(ctx.user, dataset, ctx.as_dict())
    if query.project and dataset.project:
        qs = qs.filter(dataset.project(query.project))
    if query.mine and dataset.owner:
        qs = qs.filter(**{dataset.owner: ctx.user})
    for dim_key, values in (query.where or {}).items():
        dim = dataset.dimension(dim_key)
        if dim is None or not values:
            continue
        field_name = dim.filter_field or (dim.expr if isinstance(dim.expr, str) else None)
        if not field_name:
            continue
        clean = [v for v in values if v not in (None, '')]
        condition = Q(**{f'{field_name}__in': clean}) if clean else Q()
        if len(clean) != len(values):
            condition |= Q(**{f'{field_name}__isnull': True})
        qs = qs.filter(condition)
    if query.date_field and not dataset.snapshot and (start or end):
        qs = qs.filter(date_filter(query.date_field, start, end))
    return qs


def run(query: WidgetQuery, ctx: Context) -> dict:
    dataset = query.dataset
    if dataset.before:
        dataset.before(ctx)
    if dataset.snapshot:
        start = end = None
    else:
        start, end = period_range(query.period, ctx.today, query.start, query.end)
    qs = filtered_queryset(query, ctx, start, end)
    measures = query.measures

    totals_raw = compute_parts(qs, [], measures, ctx).get((), {})
    totals = {m.key: to_json(measure_value(m, totals_raw), m.kind) for m in measures}

    compare = None
    if query.compare and start and end and not dataset.snapshot:
        prev_start, prev_end = previous_range(start, end)
        prev_qs = filtered_queryset(query, ctx, prev_start, prev_end)
        prev_raw = compute_parts(prev_qs, [], measures, ctx).get((), {})
        compare = {
            'totals': {m.key: to_json(measure_value(m, prev_raw), m.kind) for m in measures},
            'from': prev_start.isoformat(), 'to': prev_end.isoformat(),
        }

    categories, series = [], []
    bucket = None
    if query.group_by:
        categories, series, bucket = _grouped(query, qs, ctx, start, end)

    return {
        'measures': [{'key': m.key, 'title': text(m.title, ctx.lang), 'kind': m.kind} for m in measures],
        'totals': totals,
        'compare': compare,
        'categories': categories,
        'series': series,
        'bucket': bucket,
        'period': {
            'key': None if dataset.snapshot else query.period,
            'from': start.isoformat() if start else None,
            'to': end.isoformat() if end else None,
        },
        'currency': ctx.converter.target,
        'missing_rates': sorted(ctx.converter.missing),
    }


def _grouped(query: WidgetQuery, qs, ctx: Context, start, end):
    dim, split = query.group_by, query.split
    measures = query.measures
    exprs = [_dimension_expr(dim, query.date_field, ctx)]
    if split:
        exprs.append(_dimension_expr(split, query.date_field, ctx))
    raw = compute_parts(qs, exprs, measures, ctx)

    if dim.kind == 'time':
        raw = _merge_keys(raw, lambda key: (_normalize_time(key[0]), *key[1:]))

    # Значение показателя по (категория, серия)
    def value(measure, key):
        values = raw.get(key)
        return measure_value(measure, values) if values else None

    present = {key[0] for key in raw}
    first = measures[0]
    additive = all(m.additive for m in measures)

    # --- порядок и состав категорий
    other_keys: set = set()
    if dim.kind == 'time':
        keys = _time_buckets(dim.bucket, start, end, present)
    elif dim.kind == 'ordinal':
        if dim.bucket == 'hour':
            keys = list(range(24))
        elif dim.bucket == 'weekday':
            keys = list(range(1, 8))
        else:  # этажи и прочие числа — по возрастанию
            keys = sorted(present, key=lambda v: (v is None, v))
    else:
        def category_total(category):
            total = Decimal(0)
            for key in raw:
                if key[0] == category:
                    total += Decimal(str(_number(value(first, key))))
            return total
        totals = {category: category_total(category) for category in present}
        order = choice_order(dim, ctx)
        if query.sort == 'label':
            labels = label_map(dim, present, ctx)
            keys = sorted(present, key=lambda k: labels[k][0].lower())
        elif order and query.sort == 'auto':
            # Перечни (статусы) — в своём порядке: так читается воронка
            keys = [k for k in order if k in present] + sorted(
                (k for k in present if k not in order), key=lambda k: str(k))
        else:
            keys = sorted(present, key=lambda k: totals[k], reverse=True)
        # Виджеты дашборда ограничены 50 ещё при сохранении (config.py), отчёт — до 1000 строк
        limit = max(1, min(int(query.limit or 10), 1000))
        if len(keys) > limit:
            other_keys = set(keys[limit:]) if additive else set()
            keys = keys[:limit]

    labels = label_map(dim, set(keys) | present, ctx)
    categories = [
        {'key': _json_key(k), 'label': labels.get(k, (str(k), None))[0], 'color': labels.get(k, (None, None))[1]}
        for k in keys
    ]
    if other_keys:
        categories.append({'key': '__other__', 'label': text(OTHER, ctx.lang), 'color': '#9e9e9e'})

    def cell(measure, category_keys, split_key=None):
        """Значение клетки; «Остальные» складываются только у слагаемых мер."""
        total = None
        for category in category_keys:
            key = (category,) if split is None else (category, split_key)
            if key not in raw:
                continue
            if len(category_keys) == 1:
                return value(measure, key)
            part = value(measure, key)
            total = (total or 0) + Decimal(str(_number(part)))
        return total

    series = []
    if split is None:
        for measure in measures:
            data = [cell(measure, [k]) for k in keys]
            if other_keys:
                data.append(cell(measure, sorted(other_keys, key=str)))
            filled = [to_json(v if v is not None else (0 if measure.additive else None), measure.kind) for v in data]
            series.append({
                'key': measure.key, 'label': text(measure.title, ctx.lang),
                'measure': measure.key, 'kind': measure.kind, 'color': None, 'data': filled,
            })
    else:
        split_present = {key[1] for key in raw}
        split_totals = defaultdict(Decimal)
        for key in raw:
            split_totals[key[1]] += Decimal(str(_number(value(first, key))))
        if split.kind == 'ordinal':
            split_keys = sorted(split_present, key=lambda v: (v is None, v))
        elif split.kind == 'time':
            split_keys = sorted(split_present, key=lambda v: (v is None, v))
        else:
            order = choice_order(split, ctx)
            if order:
                split_keys = [k for k in order if k in split_present] + [k for k in split_present if k not in order]
            else:
                split_keys = sorted(split_present, key=lambda k: split_totals[k], reverse=True)
        split_other = set()
        split_limit = max(1, query.split_limit)
        if len(split_keys) > split_limit and first.additive:
            split_other = set(split_keys[split_limit:])
            split_keys = split_keys[:split_limit]
        split_labels = label_map(split, split_present, ctx)
        all_category_keys = list(keys)
        for split_key in split_keys:
            data = [cell(first, [k], split_key) for k in all_category_keys]
            if other_keys:
                data.append(cell(first, sorted(other_keys, key=str), split_key))
            label, color = split_labels.get(split_key, (str(split_key), None))
            series.append({
                'key': _json_key(split_key), 'label': label, 'measure': first.key, 'kind': first.kind,
                'color': color,
                'data': [to_json(v if v is not None else (0 if first.additive else None), first.kind) for v in data],
            })
        if split_other:
            data = []
            for category_keys in [[k] for k in all_category_keys] + ([sorted(other_keys, key=str)] if other_keys else []):
                total = Decimal(0)
                for split_key in split_other:
                    part = cell(first, category_keys, split_key)
                    total += Decimal(str(_number(part)))
                data.append(to_json(total, first.kind))
            series.append({
                'key': '__other__', 'label': text(OTHER, ctx.lang), 'measure': first.key,
                'kind': first.kind, 'color': '#9e9e9e', 'data': data,
            })
    bucket = dim.bucket if dim.kind == 'time' else None
    return categories, series, bucket


def _merge_keys(raw: dict, normalize) -> dict:
    merged: dict = defaultdict(dict)
    for key, values in raw.items():
        target = merged[normalize(key)]
        for name, value in values.items():
            if value is None:
                target.setdefault(name, None)
            elif target.get(name) is None:
                target[name] = value
            else:
                target[name] = target[name] + value
    return merged
