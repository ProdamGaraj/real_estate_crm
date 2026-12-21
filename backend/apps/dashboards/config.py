"""
Проверка и разбор настроек досок.

Доски приходят от браузера одним JSON — сервер принимает из него только
известное: набор и показатели из каталога, допустимые вид и размер.
Неизвестные ключи отбрасываются, ошибочные значения заменяются значениями
по умолчанию: испорченная настройка не должна ломать весь дашборд.

Виджет набора (``type: metric``)::

    {id, type, dataset, title, measures: [..], group_by, split,
     where: {разрез: [значения]}, mine, limit, sort, date_field,
     period, from, to, chart, stacked, size: {w, h}}

Виджет-список (``type: list``)::

    {id, type, list, title, mine, limit, period, from, to, options, size}

Доска::

    {id, title, preset, period, from, to, project, widgets: [..]}

``title`` — строка или {ru, en, uz} (у встроенных досок: подпись следует
за языком интерфейса). Пустой ``period`` у виджета — период доски.
"""

from __future__ import annotations

import uuid

from .catalog import BY_KEY
from .engine import PERIODS, WidgetQuery, _parse_date
from .lists import LIST_BY_KEY, ListQuery

METRIC_CHARTS = ('kpi', 'gauge', 'bar', 'hbar', 'line', 'area', 'pie', 'donut', 'progress', 'tiles', 'table')
WIDTHS = (3, 4, 6, 8, 12)
MAX_WIDGETS = 40
MAX_BOARDS = 12
MAX_MEASURES = 4
SORTS = ('auto', 'value', 'label')


def new_id(prefix='w'):
    return f'{prefix}{uuid.uuid4().hex[:10]}'


def clean_title(value):
    if isinstance(value, dict):
        result = {lang: str(value.get(lang) or '')[:120] for lang in ('ru', 'en', 'uz')}
        return result if any(result.values()) else ''
    return str(value or '')[:120]


def clean_period(value, allow_empty=True):
    value = str(value or '')
    if value in PERIODS:
        return value
    return '' if allow_empty else 'month'


def clean_date(value):
    parsed = _parse_date(value) if value else None
    return parsed.isoformat() if parsed else None


def _int(value, default, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def clean_size(value, chart):
    value = value if isinstance(value, dict) else {}
    default_w, default_h = (3, 1) if chart in ('kpi',) else (6, 3)
    w = value.get('w', default_w)
    w = w if w in WIDTHS else default_w
    return {'w': w, 'h': _int(value.get('h'), default_h, 1, 6)}


def allowed_charts(dataset, measures, group_by, split):
    """Какими видами можно показать такой расчёт — список по убыванию уместности."""
    if group_by is None:
        charts = ['kpi']
        if len(measures) == 1 and measures[0].kind == 'percent':
            charts.append('gauge')
        return charts
    if group_by.kind == 'time':
        charts = ['line', 'area', 'bar', 'table']
    elif group_by.kind == 'ordinal':
        charts = ['bar', 'line', 'area', 'hbar', 'table']
    else:
        charts = ['bar', 'hbar', 'table']
        if not split and len(measures) == 1:
            if measures[0].additive:
                charts[1:1] = ['donut', 'pie', 'progress']
            charts.append('tiles')
    if split:
        charts = [c for c in charts if c in ('bar', 'hbar', 'line', 'area', 'table')]
    return charts


def clean_widget(raw):
    if not isinstance(raw, dict):
        return None
    widget_id = str(raw.get('id') or new_id())[:40]
    title = clean_title(raw.get('title'))
    period = clean_period(raw.get('period'))
    dates = {'from': clean_date(raw.get('from')), 'to': clean_date(raw.get('to'))} if period == 'custom' else {}

    if raw.get('type') == 'list':
        item = LIST_BY_KEY.get(raw.get('list'))
        if item is None:
            return None
        options = {}
        raw_options = raw.get('options') if isinstance(raw.get('options'), dict) else {}
        for key, choices in item.options.items():
            allowed = [value for value, _ in choices]
            value = raw_options.get(key, allowed[0])
            options[key] = value if value in allowed else allowed[0]
        return {
            'id': widget_id, 'type': 'list', 'list': item.key, 'title': title,
            'mine': bool(raw.get('mine', item.mine_default)) if item.has_mine else False,
            'limit': _int(raw.get('limit'), 8, 1, 50),
            'period': period if item.has_period else '', **(dates if item.has_period else {}),
            'options': options,
            'size': clean_size(raw.get('size'), item.chart),
        }

    dataset = BY_KEY.get(raw.get('dataset'))
    if dataset is None:
        return None
    measure_keys = []
    for key in raw.get('measures') or []:
        if dataset.measure(key) and key not in measure_keys:
            measure_keys.append(key)
    measure_keys = measure_keys[:MAX_MEASURES] or [dataset.measures[0].key]
    group_by = dataset.dimension(raw.get('group_by')) if raw.get('group_by') else None
    split = dataset.dimension(raw.get('split')) if raw.get('split') and group_by else None
    if split is not None and split.key == group_by.key:
        split = None
    if split is not None:
        measure_keys = measure_keys[:1]
    measures = [dataset.measure(key) for key in measure_keys]

    where = {}
    raw_where = raw.get('where') if isinstance(raw.get('where'), dict) else {}
    for key, values in raw_where.items():
        dim = dataset.dimension(key)
        if dim is None or not dim.choices or not isinstance(values, list):
            continue
        clean = [v for v in values if isinstance(v, (str, int, bool)) or v is None][:50]
        if clean:
            where[key] = clean

    date_keys = [d.key for d in dataset.date_fields]
    date_field = raw.get('date_field') if raw.get('date_field') in date_keys else (date_keys[0] if date_keys else None)

    charts = allowed_charts(dataset, measures, group_by, split)
    chart = raw.get('chart') if raw.get('chart') in charts else charts[0]
    return {
        'id': widget_id, 'type': 'metric', 'dataset': dataset.key, 'title': title,
        'measures': measure_keys,
        'group_by': group_by.key if group_by else None,
        'split': split.key if split else None,
        'where': where,
        'mine': bool(raw.get('mine')) if dataset.owner else False,
        'limit': _int(raw.get('limit'), 10, 1, 50),
        'sort': raw.get('sort') if raw.get('sort') in SORTS else 'auto',
        'date_field': date_field,
        'period': '' if dataset.snapshot else period,
        **({} if dataset.snapshot else dates),
        'chart': chart,
        'stacked': bool(raw.get('stacked', True)),
        'size': clean_size(raw.get('size'), chart),
    }


def clean_board(raw):
    if not isinstance(raw, dict):
        return None
    widgets = []
    seen = set()
    for item in (raw.get('widgets') or [])[:MAX_WIDGETS]:
        widget = clean_widget(item)
        if widget is None:
            continue
        if widget['id'] in seen:
            widget['id'] = new_id()
        seen.add(widget['id'])
        widgets.append(widget)
    period = clean_period(raw.get('period'), allow_empty=False)
    project = raw.get('project')
    return {
        'id': str(raw.get('id') or new_id('b'))[:40],
        'title': clean_title(raw.get('title')) or 'Dashboard',
        'preset': str(raw.get('preset') or '')[:40],
        'period': period,
        **({'from': clean_date(raw.get('from')), 'to': clean_date(raw.get('to'))} if period == 'custom' else {}),
        'project': project if isinstance(project, int) and not isinstance(project, bool) else None,
        'widgets': widgets,
    }


def clean_boards(raw):
    boards = []
    seen = set()
    for item in (raw if isinstance(raw, list) else [])[:MAX_BOARDS]:
        board = clean_board(item)
        if board is None:
            continue
        if board['id'] in seen:
            board['id'] = new_id('b')
        seen.add(board['id'])
        boards.append(board)
    return boards


def _period_of(widget, board):
    if widget.get('period'):
        return widget['period'], widget.get('from'), widget.get('to')
    return board.get('period') or 'month', board.get('from'), board.get('to')


def metric_query(widget: dict, board: dict) -> WidgetQuery:
    dataset = BY_KEY[widget['dataset']]
    period, start, end = _period_of(widget, board)
    return WidgetQuery(
        dataset=dataset,
        measures=[dataset.measure(key) for key in widget['measures']],
        group_by=dataset.dimension(widget['group_by']) if widget.get('group_by') else None,
        split=dataset.dimension(widget['split']) if widget.get('split') else None,
        where=widget.get('where') or {},
        mine=widget.get('mine', False),
        limit=widget.get('limit', 10),
        sort=widget.get('sort', 'auto'),
        date_field=dataset.date_field(widget.get('date_field')),
        period=period, start=start, end=end,
        project=board.get('project'),
        compare=widget.get('chart') == 'kpi',
    )


def list_query(widget: dict, board: dict) -> ListQuery:
    item = LIST_BY_KEY[widget['list']]
    if widget.get('period'):
        period, start, end = widget['period'], widget.get('from'), widget.get('to')
    elif item.key == 'plan_fact':
        period, start, end = board.get('period') or item.default_period, None, None
    else:
        period, start, end = item.default_period, None, None
    return ListQuery(
        widget=item, mine=widget.get('mine', False), limit=widget.get('limit', 8),
        period=period, start=start, end=end, project=board.get('project'),
        options=widget.get('options') or {},
    )
