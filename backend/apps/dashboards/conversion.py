"""
Отчёты «Конверсия» и «Звонки по сотрудникам».

Сделаны по образцу экранов MemorCRM, которые заказчик прислал 20.12.2026:
плитки итогов, конверсии и таблица по менеджерам, где каждое число
открывает список записей, из которых оно сложилось.

Показатели за период и чьи они:

* Лид — заявки, созданные в периоде, у ответственного. Делятся без остатка
  по полю «Качество лида»: Качественный — вариант с отметкой «качественный»,
  Некачественный — любая другая причина, Необработанный — качество ещё не
  указано. Заявки, которым его не указали, хотя они уже ушли дальше первых
  этапов (в том числе заведённые до появления поля), относятся по этапу:
  закрытые неудачей — к некачественным, остальные — к качественным.
* Звонок и Контакт установлен в «Конверсии» — только исходящие звонки и
  состоявшиеся из них: так считает MemorCRM, и доля показывает дозвон.
  Время разговора — по всем звонкам, как и там.
* В «Звонках сотрудников» — все звонки, состоявшиеся разговоры и
  собеседники (разные номера, с кем был разговор). Всё — у сотрудника звонка.
* Визит — состоявшаяся встреча у исполнителя, по фактической дате, а если
  её нет — по плановой. Повторный визит — у клиента уже была состоявшаяся
  встреча раньше.
* Продажа — договор контрактации (сделка «В работе» или «Успешно закрыта»
  по дате договора) у автора сделки.

Конверсии — отношения этих чисел за один и тот же период, как в MemorCRM:
«Визит ÷ Лид» сравнивает визиты месяца с лидами месяца, а не прослеживает
каждый лид до визита. Цвет доли — по порогам компании (``ConversionSettings``).

Сравнение (``compare=prev|year``) — с таким же отрезком раньше. Если период
ещё идёт, берутся те же прошедшие дни: 1–23 декабря против 1–23 ноября, а не
против всего ноября.

Права — те же, что у отчётов: раздел «Отчёты» и просмотр раздела данных;
показатели раздела без права просмотра не считаются и не показываются.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from django.contrib.auth import get_user_model
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.db.models.functions import Coalesce, TruncDate
from django.http import HttpResponse
from django.utils import timezone

from apps.calls.models import Call
from apps.common import employee_name, excel_ready
from apps.crm import funnel
from apps.crm.models import Application, LeadOption, Meeting
from apps.table_export import TOTAL, tr, write_sheet

from . import catalog
from .engine import PERIODS, dataset_available, period_range, previous_range, ratio, scoped_queryset, text
from .models import ConversionSettings

# Этапы, на которых качество лида ещё не выясняли, и неудачные
EARLY = (funnel.NEW, funnel.QUALIFICATION, funnel.NO_ANSWER)
FAILED = (Application.ApplicationStatusChoices.JUNK, Application.ApplicationStatusChoices.CLOSED_LOST)
NOT_RATED = Q(lead_quality__isnull=True)
ANSWERED = Q(status=Call.Status.ANSWERED)
COMPLETED = 'COMPLETED'
# Список за числом — для просмотра, а не для выгрузки всей базы
MAX_ITEMS = 500
NO_OWNER = tr('Ответственный не назначен', 'No responsible person', "Mas'ul tayinlanmagan")


@dataclass(frozen=True)
class Metric:
    key: str
    title: dict
    source: str
    hint: dict | None = None


METRICS = [
    Metric('leads', tr('Лид', 'Leads', 'Lid'), 'leads'),
    # Подсказки к делению лидов собираются из названий статусов компании (lead_hints)
    Metric('qualified', tr('Качественный лид', 'Qualified leads', 'Sifatli lid'), 'leads'),
    Metric('junk', tr('Некачественный лид', 'Unqualified leads', 'Sifatsiz lid'), 'leads'),
    Metric('unprocessed', tr('Необработанный лид', 'Unprocessed leads', 'Ishlov berilmagan lid'), 'leads'),
    Metric('dialed', tr('Звонок', 'Calls', "Qo'ng'iroq"), 'calls',
           tr('Исходящие звонки', 'Outgoing calls', "Chiquvchi qo'ng'iroqlar")),
    Metric('dialed_contact', tr('Контакт установлен', 'Contact made', "Aloqa o'rnatildi"), 'calls',
           tr('Исходящие звонки, на которые ответили', 'Outgoing calls that were answered',
              "Javob berilgan chiquvchi qo'ng'iroqlar")),
    Metric('calls', tr('Всего звонков', 'Total calls', "Jami qo'ng'iroqlar"), 'calls'),
    Metric('incoming', tr('Входящие', 'Incoming', 'Kiruvchi'), 'calls'),
    Metric('outgoing', tr('Исходящие', 'Outgoing', 'Chiquvchi'), 'calls'),
    Metric('contact', tr('Разговор состоялся', 'Answered', "Suhbat bo'lib o'tdi"), 'calls',
           tr('Входящие и исходящие', 'Incoming and outgoing', 'Kiruvchi va chiquvchi')),
    Metric('missed', tr('Без разговора', 'Not answered', 'Suhbatsiz'), 'calls',
           tr('Не дозвонились или пропустили', 'No answer or missed', "Javob berilmagan yoki o'tkazib yuborilgan")),
    Metric('people', tr('Собеседников', 'People talked to', 'Suhbatdoshlar'), 'calls',
           tr('Разных номеров, с кем был разговор', 'Distinct numbers with an answered call',
              "Suhbat bo'lgan turli raqamlar")),
    Metric('talk_minutes', tr('Время разговора (мин)', 'Talk time (min)', 'Suhbat vaqti (daq)'), 'calls',
           tr('Входящие и исходящие', 'Incoming and outgoing', 'Kiruvchi va chiquvchi')),
    Metric('visits', tr('Визит', 'Visits', 'Tashrif'), 'visits',
           tr('Состоявшиеся встречи', 'Meetings held', "Bo'lib o'tgan uchrashuvlar")),
    Metric('repeat_visits', tr('Повторный визит', 'Repeat visits', 'Takroriy tashrif'), 'visits',
           tr('У клиента уже был визит раньше', 'The client had visited before', 'Mijoz avval ham kelgan')),
    Metric('sales', tr('Продажа', 'Sales', 'Sotuv'), 'sales',
           tr('Договоры по дате договора', 'Contracts by contract date', "Shartnomalar shartnoma sanasi bo'yicha")),
]
METRIC_BY_KEY = {metric.key: metric for metric in METRICS}

# Что показывает «Конверсия» — на экране и в Excel, в этом порядке
CONVERSION_COLUMNS = ['leads', 'qualified', 'junk', 'unprocessed', 'dialed', 'dialed_contact', 'visits',
                      'repeat_visits', 'sales', 'talk_minutes']

# Конверсии: числитель ÷ знаменатель
RATIOS = [
    ('qualified_share', tr('Качественный лид', 'Qualified leads', 'Sifatli lid'), 'qualified', 'leads'),
    ('contact_share', tr('Контакт установлен', 'Contact made', "Aloqa o'rnatildi"), 'dialed_contact', 'dialed'),
    ('visit_from_lead', tr('Визит из лида', 'Visit from lead', 'Liddan tashrif'), 'visits', 'leads'),
    ('sale_from_visit', tr('Продажа из визита', 'Sale from visit', 'Tashrifdan sotuv'), 'sales', 'visits'),
    ('sale_from_lead', tr('Продажа из лида', 'Sale from lead', 'Liddan sotuv'), 'sales', 'leads'),
]

# Доля от «good» — зелёная, от «warn» — жёлтая, ниже — красная. Начальные
# значения подобраны по цветам на экранах MemorCRM; компания меняет их в отчёте
DEFAULT_THRESHOLDS = {
    'qualified_share': {'warn': 25, 'good': 50},
    'contact_share': {'warn': 25, 'good': 50},
    'visit_from_lead': {'warn': 5, 'good': 10},
    'sale_from_visit': {'warn': 15, 'good': 30},
    'sale_from_lead': {'warn': 1, 'good': 3},
}

COMPARE = {
    'none': tr('Не сравнивать', 'No comparison', 'Solishtirmaslik'),
    'prev': tr('С предыдущим периодом', 'Previous period', 'Oldingi davr bilan'),
    'year': tr('С прошлым годом', 'Same period last year', "O'tgan yil bilan"),
}

SOURCES = {
    'leads': (catalog.LEADS, 'created_by'),
    'calls': (catalog.CALLS, 'user'),
    'visits': (catalog.MEETINGS, 'executor'),
    'sales': (catalog.CONTRACTING, 'created_by'),
}


class ConversionError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Пороги цветов
# ---------------------------------------------------------------------------

def load_thresholds(company_id) -> dict:
    """Пороги компании; чего она не меняла — начальные."""
    saved = ConversionSettings.objects.filter(company_id=company_id).values_list('thresholds', flat=True).first() or {}
    return {key: saved.get(key) or default for key, default in DEFAULT_THRESHOLDS.items()}


def clean_thresholds(raw) -> dict:
    """Проверяет присланные пороги; ошибка — ``ConversionError``."""
    if not isinstance(raw, dict) or not raw or set(raw) - set(DEFAULT_THRESHOLDS):
        raise ConversionError('invalid_thresholds')
    result = {}
    for key, pair in raw.items():
        try:
            warn, good = (round(float(pair[name]), 1) for name in ('warn', 'good'))
        except (TypeError, KeyError, ValueError, OverflowError):
            raise ConversionError('invalid_thresholds') from None
        # Сравнение отсекает и NaN
        if not 0 <= warn <= good <= 100:
            raise ConversionError('invalid_thresholds')
        result[key] = {'warn': warn, 'good': good}
    return result


# ---------------------------------------------------------------------------
# Отбор
# ---------------------------------------------------------------------------

def parse_people(value):
    """``people=3,7,none`` — сотрудники; ``none`` — записи без ответственного."""
    ids, with_none = [], False
    for token in str(value or '').split(','):
        token = token.strip()
        if token == 'none':
            with_none = True
        elif token.isdigit():
            ids.append(int(token))
    return ids, with_none


def _owner_filter(field, ids, with_none):
    if not ids and not with_none:
        return Q()
    q = Q(**{f'{field}__in': ids}) if ids else Q(pk__in=[])
    if with_none:
        q |= Q(**{f'{field}__isnull': True})
    return q


def _visit_at():
    return Coalesce('actual_date', 'planned_date')


def source_queryset(source, ctx, start, end):
    """Записи источника в пределах прав и периода; None — нет права на раздел."""
    dataset, _owner = SOURCES[source]
    if not dataset_available(ctx['user'], dataset):
        return None
    qs = scoped_queryset(ctx['user'], dataset, ctx)
    if source == 'leads':
        if start:
            qs = qs.filter(created_at__date__gte=start)
        if end:
            qs = qs.filter(created_at__date__lte=end)
    elif source == 'calls':
        if start:
            qs = qs.filter(started_at__date__gte=start)
        if end:
            qs = qs.filter(started_at__date__lte=end)
    elif source == 'visits':
        earlier = Meeting.objects.filter(
            client=OuterRef('client'), status=COMPLETED, is_deleted=False,
        ).annotate(at=_visit_at()).filter(at__lt=OuterRef('visit_at'))
        qs = qs.filter(status=COMPLETED).annotate(
            visit_at=_visit_at(), visit_on=TruncDate(_visit_at()),
            is_repeat=Exists(earlier),
        )
        if start:
            qs = qs.filter(visit_on__gte=start)
        if end:
            qs = qs.filter(visit_on__lte=end)
    elif source == 'sales':
        if start:
            qs = qs.filter(contracted_on__gte=start)
        if end:
            qs = qs.filter(contracted_on__lte=end)
    return qs


# Условие каждого показателя внутри своего источника
METRIC_WHERE = {
    'leads': Q(),
    'qualified': Q(lead_quality__is_qualified=True) | (NOT_RATED & ~Q(status__in=(*EARLY, *FAILED))),
    'junk': Q(lead_quality__is_qualified=False) | (NOT_RATED & Q(status__in=FAILED)),
    'unprocessed': NOT_RATED & Q(status__in=EARLY),
    'calls': Q(),
    'dialed': Q(direction=Call.Direction.OUT),
    'dialed_contact': Q(direction=Call.Direction.OUT) & ANSWERED,
    'incoming': Q(direction=Call.Direction.IN),
    'outgoing': Q(direction=Call.Direction.OUT),
    'contact': ANSWERED,
    'missed': ~ANSWERED,
    'people': ANSWERED,
    'talk_minutes': ANSWERED,
    'visits': Q(),
    'repeat_visits': Q(is_repeat=True),
    'sales': Q(),
}


def _aggregates(source):
    if source == 'leads':
        return {
            'leads': Count('pk'),
            'qualified': Count('pk', filter=METRIC_WHERE['qualified']),
            'junk': Count('pk', filter=METRIC_WHERE['junk']),
            'unprocessed': Count('pk', filter=METRIC_WHERE['unprocessed']),
        }
    if source == 'calls':
        return {
            'calls': Count('pk'),
            'dialed': Count('pk', filter=METRIC_WHERE['dialed']),
            'dialed_contact': Count('pk', filter=METRIC_WHERE['dialed_contact']),
            'incoming': Count('pk', filter=METRIC_WHERE['incoming']),
            'outgoing': Count('pk', filter=METRIC_WHERE['outgoing']),
            'contact': Count('pk', filter=ANSWERED),
            'missed': Count('pk', filter=~ANSWERED),
            'people': Count('client_phone', filter=ANSWERED & ~Q(client_phone=''), distinct=True),
            'talk_sec': Coalesce(Sum('talk_sec'), 0),
        }
    if source == 'visits':
        return {
            'visits': Count('pk'),
            'repeat_visits': Count('pk', filter=Q(is_repeat=True)),
        }
    return {'sales': Count('pk')}


# ---------------------------------------------------------------------------
# Таблица
# ---------------------------------------------------------------------------

QUALITY_IS = tr('Качество лида', 'Lead quality', 'Lid sifati')
QUALITY_OTHER = tr('любая другая причина', 'any other reason', 'boshqa istalgan sabab')
QUALITY_NONE = tr('Качество ещё не указано, этап', 'Not rated yet, stage', "Sifat hali ko'rsatilmagan, bosqich")


def status_names(ctx):
    """Код статуса → название у компании («JUNK» у заказчика зовётся «Неуспешный»)."""
    return {code: name for code, name, _color in catalog.application_status_choices(ctx)}


def lead_hints(ctx):
    """Подсказки к делению лидов — словами из справочников компании."""
    lang, names = ctx['lang'], status_names(ctx)
    good = [f'«{option.label(lang)}»' for option in LeadOption.objects.filter(
        field=LeadOption.Field.LEAD_QUALITY, is_qualified=True, is_active=True,
    ).filter(Q(company_id=ctx.get('company_id')) | Q(company__isnull=True))]
    early = ', '.join(f'«{names[code]}»' for code in EARLY if code in names)
    quality = text(QUALITY_IS, lang)
    return {
        'qualified': f'{quality}: {", ".join(good)}' if good else quality,
        'junk': f'{quality}: {text(QUALITY_OTHER, lang)}',
        'unprocessed': f'{text(QUALITY_NONE, lang)} {early}',
    }


def _ratios(values):
    result = {}
    for key, _title, numerator, denominator in RATIOS:
        num, den = values.get(numerator), values.get(denominator)
        # Без знаменателя доли нет: None, а не 0 — экран покажет его серым
        value = None if num is None or den is None else ratio(num or 0, den or 0)
        result[key] = None if value is None else round(float(value), 1)
    return result


def _finish(values):
    """Секунды разговора — в минуты; средняя длительность — по состоявшимся."""
    talk_sec = values.pop('talk_sec', None)
    if talk_sec is not None:
        values['talk_sec'] = talk_sec
        values['talk_minutes'] = round(talk_sec / 60)
        contact = values.get('contact') or 0
        values['avg_talk_sec'] = round(talk_sec / contact) if contact else 0
    return values


def _year_ago(day):
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 февраля
        return day.replace(year=day.year - 1, day=28)


def compare_range(mode, start, end, today):
    """С каким отрезком сравнивать; None — не с чем (период без границ)."""
    if mode not in ('prev', 'year') or not start or not end:
        return None
    if mode == 'prev':
        before_start, before_end = previous_range(start, end)
    else:
        before_start, before_end = _year_ago(start), _year_ago(end)
    if start <= today < end:
        if mode == 'prev':
            before_end = min(before_end, before_start + (today - start))
        else:
            before_end = _year_ago(today)
    return before_start, before_end


def _collect(ctx, start, end, ids, with_none):
    """Числа одного отрезка: доступные источники, по сотрудникам, итог."""
    available, per_owner, totals = {}, {}, {}
    for source, (_dataset, owner) in SOURCES.items():
        qs = source_queryset(source, ctx, start, end)
        available[source] = qs is not None
        if qs is None:
            continue
        aggregates = _aggregates(source)
        # Строки — по всем сотрудникам периода: из них же варианты кнопки
        # «Менеджеры», иначе после выбора в ней остались бы только выбранные
        for row in qs.values(owner).annotate(**aggregates).order_by():
            person = row.pop(owner)
            per_owner.setdefault(person, {}).update(row)
        # Итог отдельным запросом: «собеседников» нельзя сложить по строкам —
        # один номер мог говорить с двумя менеджерами
        totals.update(qs.filter(_owner_filter(owner, ids, with_none)).aggregate(**aggregates))
    return available, per_owner, totals


def build_report(ctx, params) -> dict:
    lang = ctx['lang']
    period = params.get('period') or 'month'
    if period not in PERIODS:
        period = 'month'
    start, end = period_range(period, ctx['today'], params.get('from'), params.get('to'))
    ids, with_none = parse_people(params.get('people'))

    available, per_owner, totals = _collect(ctx, start, end, ids, with_none)
    before = compare_range(params.get('compare'), start, end, ctx['today'])
    before_owner, before_totals = {}, {}
    if before:
        _available, before_owner, before_totals = _collect(ctx, *before, ids, with_none)
        # Кто работал только в прошлом отрезке, тоже нужен: иначе строки не сойдутся с итогом
        for person in before_owner:
            per_owner.setdefault(person, {})

    metric_keys = [m.key for m in METRICS if available[m.source]]

    def complete(values):
        for key in metric_keys:
            values.setdefault(key, 0)
        if available['calls']:
            values.setdefault('talk_sec', 0)
        return _finish(values)

    def previous(values):
        values = complete(dict(values))
        return {'values': values, 'ratios': _ratios(values)}

    names = {user.pk: employee_name(user) for user in get_user_model().objects.filter(
        pk__in=[pk for pk in per_owner if pk is not None])}

    def name(person):
        return names.get(person) if person is not None else text(NO_OWNER, lang)

    def chosen(person):
        if not ids and not with_none:
            return True
        return person in ids if person is not None else with_none

    people = sorted(
        ({'key': 'none' if person is None else str(person), 'name': name(person), 'seed': person,
          'count': (values.get('leads') or 0) + (values.get('calls') or 0) + (values.get('visits') or 0)}
         for person, values in per_owner.items()),
        key=lambda option: (option['seed'] is None, -option['count'], option['name'] or ''),
    )
    rows = []
    for person, values in per_owner.items():
        if not chosen(person):
            continue
        values = complete(dict(values))
        rows.append({'user': person, 'name': name(person), 'values': values, 'ratios': _ratios(values),
                     'previous': previous(before_owner.get(person, {})) if before else None})
    # Сначала у кого больше лидов, затем звонков; «без ответственного» — в конце
    rows.sort(key=lambda r: (r['user'] is None, -(r['values'].get('leads') or 0),
                             -(r['values'].get('calls') or 0), r['name'] or ''))
    totals = complete(totals)
    hints = lead_hints(ctx) if available['leads'] else {}
    thresholds = load_thresholds(ctx.get('company_id'))

    return {
        'period': {'key': period, 'from': start.isoformat() if start else None,
                   'to': end.isoformat() if end else None},
        'periods': [{'key': k, 'title': text(v, lang)} for k, v in PERIODS.items()
                    if k not in ('next_30', 'next_6m')],
        'compare': {'key': params.get('compare'), 'from': before[0].isoformat(), 'to': before[1].isoformat(),
                    **previous(before_totals)} if before else None,
        'compare_options': [{'key': k, 'title': text(v, lang)} for k, v in COMPARE.items()],
        'conversion_columns': [k for k in CONVERSION_COLUMNS if available[METRIC_BY_KEY[k].source]],
        'sources': available,
        'metrics': [
            {'key': m.key, 'title': text(m.title, lang), 'source': m.source,
             'hint': hints.get(m.key) or (text(m.hint, lang) if m.hint else '')}
            for m in METRICS if available[m.source]
        ],
        'ratios': [
            {'key': key, 'title': text(title, lang), 'numerator': num, 'denominator': den,
             'formula': f'{text(METRIC_BY_KEY[num].title, lang)} ÷ {text(METRIC_BY_KEY[den].title, lang)}',
             'thresholds': thresholds[key], 'default_thresholds': DEFAULT_THRESHOLDS[key]}
            for key, title, num, den in RATIOS
            if available[METRIC_BY_KEY[num].source] and available[METRIC_BY_KEY[den].source]
        ],
        'rows': rows,
        'people': people,
        'totals': totals,
        'total_ratios': _ratios(totals),
    }


# ---------------------------------------------------------------------------
# Список за числом
# ---------------------------------------------------------------------------

def _phone(client):
    if client is None:
        return ''
    phones = list(client.phone_numbers.all())
    primary = next((p for p in phones if p.is_primary), phones[0] if phones else None)
    return primary.phone_number if primary else ''


def _client_link(client_id, application_id=None):
    if application_id:
        return f'/applications/{application_id}'
    return f'/clients/{client_id}' if client_id else None


def build_items(ctx, params) -> dict:
    lang = ctx['lang']
    metric = METRIC_BY_KEY.get(params.get('metric') or '')
    if metric is None:
        raise ConversionError('unknown_metric')
    period = params.get('period') or 'month'
    if period not in PERIODS:
        period = 'month'
    start, end = period_range(period, ctx['today'], params.get('from'), params.get('to'))

    qs = source_queryset(metric.source, ctx, start, end)
    if qs is None:
        raise ConversionError('no_access')
    _dataset, owner = SOURCES[metric.source]
    person = params.get('user')
    if person == 'none':
        qs = qs.filter(**{f'{owner}__isnull': True})
    elif person and str(person).isdigit():
        qs = qs.filter(**{owner: int(person)})
    else:
        ids, with_none = parse_people(params.get('people'))
        qs = qs.filter(_owner_filter(owner, ids, with_none))
    qs = qs.filter(METRIC_WHERE[metric.key])

    rows = []
    if metric.source == 'leads':
        names = status_names(ctx)
        qs = qs.select_related('client', 'created_by', 'lead_quality').prefetch_related('client__phone_numbers')
        total = qs.count()
        for item in qs.order_by('-created_at')[:MAX_ITEMS]:
            rows.append({
                'id': item.pk, 'date': timezone.localtime(item.created_at).isoformat(),
                'client': item.client.full_name if item.client_id else '', 'phone': _phone(item.client),
                'person': employee_name(item.created_by) if item.created_by_id else '',
                'status': ' · '.join(filter(None, [
                    names.get(item.status) or item.status,
                    item.lead_quality.label(lang) if item.lead_quality else '',
                ])),
                'link': f'/applications/{item.pk}',
            })
    elif metric.source == 'calls':
        qs = qs.select_related('client', 'user')
        if metric.key == 'people':
            # Каждый собеседник один раз — его последний разговор
            latest = {}
            for item in qs.order_by('-started_at')[:MAX_ITEMS * 4]:
                latest.setdefault(item.client_phone, item)
            items, total = list(latest.values())[:MAX_ITEMS], len(latest)
        else:
            total = qs.count()
            items = qs.order_by('-started_at')[:MAX_ITEMS]
        for item in items:
            rows.append({
                'id': item.pk, 'date': timezone.localtime(item.started_at).isoformat(),
                'client': item.client.full_name if item.client_id else '', 'phone': item.client_phone,
                'person': employee_name(item.user) if item.user_id else '',
                'status': f'{item.get_direction_display()} · {item.get_status_display()}',
                'duration_sec': item.talk_sec,
                'link': _client_link(item.client_id, item.application_id),
            })
    elif metric.source == 'visits':
        qs = qs.select_related('client', 'executor').prefetch_related('client__phone_numbers')
        total = qs.count()
        for item in qs.order_by('-visit_at')[:MAX_ITEMS]:
            rows.append({
                'id': item.pk, 'date': timezone.localtime(item.visit_at).isoformat() if item.visit_at else None,
                'client': item.client.full_name if item.client_id else '', 'phone': _phone(item.client),
                'person': employee_name(item.executor) if item.executor_id else '',
                'status': text(METRIC_BY_KEY['repeat_visits'].title, lang) if item.is_repeat else '',
                'link': _client_link(item.client_id, item.application_id),
            })
    else:
        qs = qs.select_related('client', 'created_by', 'property__building').prefetch_related(
            'client__phone_numbers')
        total = qs.count()
        for item in qs.order_by('-contracted_on', '-pk')[:MAX_ITEMS]:
            unit = item.property
            rows.append({
                'id': item.pk, 'date': item.contracted_on.isoformat() if item.contracted_on else None,
                'client': item.client.full_name if item.client_id else '', 'phone': _phone(item.client),
                'person': employee_name(item.created_by) if item.created_by_id else '',
                'status': f'{unit.building.name} · {unit.unit_number}' if unit else '',
                'link': f'/deals/{item.pk}',
            })

    return {
        'metric': metric.key, 'title': text(metric.title, lang), 'source': metric.source,
        'rows': rows, 'total': total, 'truncated': total > len(rows),
    }


# ---------------------------------------------------------------------------
# Excel
# ---------------------------------------------------------------------------

EMPLOYEE = tr('Сотрудник', 'Employee', 'Xodim')
AVG_TALK = tr('Средний разговор', 'Average talk', "O'rtacha suhbat")
TALK_TIME = tr('Время разговора', 'Talk time', 'Suhbat vaqti')
PERIOD = tr('Период', 'Period', 'Davr')
COMPARED_WITH = tr('Сравнение с периодом', 'Compared with', 'Solishtirilgan davr')
WAS = tr('было', 'before', 'oldin')
SHEET_PARAMS = tr('Параметры', 'Parameters', 'Parametrlar')
TITLES = {
    'conversion': tr('Конверсия', 'Conversion', 'Konversiya'),
    'calls': tr('Звонки по сотрудникам', 'Calls by employee', "Xodimlar bo'yicha qo'ng'iroqlar"),
}
CALL_COLUMNS = ['incoming', 'outgoing', 'calls', 'contact', 'missed', 'people']


def hms(seconds):
    seconds = int(seconds or 0)
    return f'{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}'


def excel_response(report: dict, kind: str, lang: str) -> HttpResponse:
    import pandas as pd

    titles = {m['key']: m['title'] for m in report['metrics']}
    if kind == 'calls':
        keys = [k for k in CALL_COLUMNS if k in titles]
        header = [text(EMPLOYEE, lang)] + [titles[k] for k in keys] + [text(TALK_TIME, lang), text(AVG_TALK, lang)]

        def line(label, values):
            return [label] + [values.get(k) for k in keys] + [hms(values.get('talk_sec')), hms(values.get('avg_talk_sec'))]
        rows = [r for r in report['rows'] if r['values'].get('calls')]
        rows.sort(key=lambda r: -(r['values'].get('calls') or 0))
    else:
        keys = report['conversion_columns']
        # Столбец — (название, где лежит, ключ); при сравнении рядом с каждым — «было»
        columns = [(titles[k], 'values', k) for k in keys]
        columns += [(f"{r['title']}, %", 'ratios', r['key']) for r in report['ratios']]
        header = [text(EMPLOYEE, lang)]
        for title, _part, _key in columns:
            header.append(title)
            if report['compare']:
                header.append(f'{title} — {text(WAS, lang)}')

        def line(label, now, before):
            cells = [label]
            for _title, part, key in columns:
                cells.append(now[part].get(key))
                if before:
                    cells.append(before[part].get(key))
            return cells
        rows = report['rows']

    if kind == 'calls':
        body = [line(r['name'], r['values']) for r in rows]
        body.append(line(text(TOTAL, lang), report['totals']))
    else:
        body = [line(r['name'], r, r['previous']) for r in rows]
        body.append(line(text(TOTAL, lang), {'values': report['totals'], 'ratios': report['total_ratios']},
                         report['compare']))
    frame = pd.DataFrame(body, columns=header)

    period = report['period']

    def fmt(value):
        return date.fromisoformat(value).strftime('%d.%m.%Y') if value else '…'
    info = pd.DataFrame([
        [text(TITLES[kind], lang), ''],
        [text(PERIOD, lang), f"{fmt(period['from'])} — {fmt(period['to'])}" if period['from'] or period['to']
         else text(PERIODS['all'], lang)],
        *([[text(COMPARED_WITH, lang), f"{fmt(report['compare']['from'])} — {fmt(report['compare']['to'])}"]]
          if kind == 'conversion' and report['compare'] else []),
        *[[m['title'], m['hint']] for m in report['metrics'] if m['hint'] and m['key'] in keys],
    ], columns=['', ' '])

    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    stamp = timezone.localtime().strftime('%Y-%m-%d_%H-%M')
    response['Content-Disposition'] = f'attachment; filename={kind}_{stamp}.xlsx'
    with pd.ExcelWriter(response, engine='openpyxl') as writer:
        write_sheet(writer, excel_ready(frame), text(TITLES[kind], lang))
        write_sheet(writer, info, text(SHEET_PARAMS, lang))
    return response
