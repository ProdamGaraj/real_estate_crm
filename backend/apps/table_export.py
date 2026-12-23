"""
Выгрузка списков в Excel с выбором столбцов и сводными листами.

Списки заявок, встреч, звонков, задач, клиентов, броней, сделок, платежей
и объектов дома отдают файл тем же адресом, что и сами списки, и с теми же
фильтрами — выгружается ровно то, что сотрудник видит на экране, и ровно в
пределах его прав (запрос проходит через ``get_queryset`` и
``filter_queryset`` вида). Столбец с ``requires`` получают только те, кто
видит указанный раздел: суммы оплат в списке сделок — тем, кому открыты
«Финансы».

* ``?export=columns`` — какие столбцы и сводные листы есть, с названиями на
  языке пользователя: из этого клиентская часть строит окно выгрузки;
* ``?export=excel&columns=a,b,c&summaries=x,y&lang=ru`` — файл. Столбцы идут
  в переданном порядке, неизвестные пропускаются; без ``columns`` — набор
  по умолчанию. Каждый сводный лист — отдельная вкладка книги.

Параметр — ``export``, не ``format``: ``format`` DRF забирает себе для выбора
рендерера (см. ``ApplicationSummaryView``).

Названия столбцов и значений справочников переводятся здесь же, на три
языка интерфейса: файл уходит людям, которые читают его без CRM.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Callable

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.common import excel_ready

LANGS = ('ru', 'en', 'uz')
# Больше строк Excel показывает с трудом, а запрос на всю базу держит
# рабочий процесс минутами: выгружается первая часть, об этом говорит лист
MAX_ROWS = 50_000


def tr(ru: str, en: str, uz: str) -> dict[str, str]:
    return {'ru': ru, 'en': en, 'uz': uz}


TOTAL = tr('Итого', 'Total', 'Jami')
YES_NO = {True: tr('Да', 'Yes', 'Ha'), False: tr('Нет', 'No', "Yo'q")}
EMPTY = tr('— не указано —', '— not set —', "— ko'rsatilmagan —")
SHEET_LIST = tr('Список', 'List', "Ro'yxat")
TRUNCATED = tr(
    'Выгружены первые {limit} строк из {total}. Сузьте фильтры, чтобы получить остальное.',
    'Exported the first {limit} of {total} rows. Narrow the filters to get the rest.',
    "{total} qatordan dastlabki {limit} tasi yuklandi. Qolganini olish uchun filtrlarni toraytiring.",
)


@dataclass(frozen=True)
class Column:
    """Столбец списка: ключ для запроса, название и как достать значение."""
    key: str
    title: dict[str, str]
    value: Callable[[Any, dict], Any]
    default: bool = True
    # Раздел, право просмотра которого нужно для столбца (например, суммы
    # оплат в списке сделок — только тем, кто видит «Финансы»)
    requires: str | None = None


@dataclass(frozen=True)
class Summary:
    """Сводный лист: строится по уже загруженным строкам выгрузки."""
    key: str
    title: dict[str, str]
    build: Callable[[list, dict], 'Any']  # -> pandas.DataFrame
    requires: str | None = None


@dataclass
class TableExport:
    """Описание выгрузки одного списка."""
    name: str
    # Раздел прав: файл получает тот, у кого в нём есть «Экспорт»
    resource: str
    columns: list[Column]
    summaries: list[Summary] = field(default_factory=list)
    # Дозагрузка связей именно для файла: списку на экране они не нужны
    prepare: Callable[[Any], Any] | None = None
    # Общие для всех строк данные (справочники статусов и т. п.)
    context: Callable[[list, str], dict] | None = None

    def allowed(self, user) -> tuple[list[Column], list[Summary]]:
        """Столбцы и сводные листы, которые сотруднику можно получить."""
        from permissions.backends import get_user_max_scope

        cache: dict[str, bool] = {}

        def ok(item):
            if not item.requires or user is None:
                return not item.requires
            if item.requires not in cache:
                cache[item.requires] = get_user_max_scope(user, item.requires) is not None
            return cache[item.requires]

        return [c for c in self.columns if ok(c)], [s for s in self.summaries if ok(s)]

    def describe(self, lang: str, user=None) -> dict:
        columns, summaries = self.allowed(user)
        return {
            'columns': [{'key': c.key, 'title': c.title[lang], 'default': c.default} for c in columns],
            'summaries': [{'key': s.key, 'title': s.title[lang]} for s in summaries],
        }

    def pick(self, request) -> tuple[list[Column], list[Summary]]:
        allowed_columns, allowed_summaries = self.allowed(getattr(request, 'user', None))
        by_key = {column.key: column for column in allowed_columns}
        asked = [key for key in request.query_params.get('columns', '').split(',') if key in by_key]
        # Повтор ключа не даёт второй одинаковый столбец
        columns = [by_key[key] for key in dict.fromkeys(asked)] or [c for c in allowed_columns if c.default]
        summary_keys = set(request.query_params.get('summaries', '').split(','))
        summaries = [summary for summary in allowed_summaries if summary.key in summary_keys]
        return columns, summaries

    def response(self, request, queryset) -> HttpResponse:
        import pandas as pd

        lang = pick_lang(request)
        columns, summaries = self.pick(request)
        if self.prepare:
            queryset = self.prepare(queryset)
        # Список строк, уже собранных видом (задолженность сводит платежи
        # по договорам в Python), выгружается так же, как queryset
        total = len(queryset) if isinstance(queryset, (list, tuple)) else queryset.count()
        objects = list(queryset[:MAX_ROWS])
        context = {'lang': lang, 'user': getattr(request, 'user', None),
                   **(self.context(objects, lang) if self.context else {})}

        frame = pd.DataFrame(
            [[cell(column.value(obj, context), lang) for column in columns] for obj in objects],
            columns=[column.title[lang] for column in columns],
        )

        response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        stamp = timezone.localtime().strftime('%Y-%m-%d_%H-%M')
        response['Content-Disposition'] = f'attachment; filename={self.name}_{stamp}.xlsx'
        with pd.ExcelWriter(response, engine='openpyxl') as writer:
            write_sheet(writer, excel_ready(frame), SHEET_LIST[lang])
            for summary in summaries:
                write_sheet(writer, excel_ready(summary.build(objects, context)), summary.title[lang])
            if total > len(objects):
                note = pd.DataFrame([[TRUNCATED[lang].format(limit=len(objects), total=total)]], columns=['!'])
                write_sheet(writer, note, '!')
        return response


class ExcelExportMixin:
    """
    Выгрузка для списка DRF: ``export_table`` — описание выгрузки.

    Срабатывает только на ``?export=…``; обычный список не меняется. Вид со
    своим ``list`` (например, платежи) вызывает ``export_response`` сам.
    """
    export_table: TableExport

    def export_response(self, request):
        """Ответ на ``?export=…`` или ``None``, если это обычный запрос списка."""
        mode = request.query_params.get('export')
        if mode in ('columns', 'excel') and not self._can_export(request.user):
            raise PermissionDenied('Нет права выгружать этот список в Excel.')
        if mode == 'columns':
            return Response(self.export_table.describe(pick_lang(request), request.user))
        if mode == 'excel':
            queryset = self.filter_queryset(self.get_queryset())
            return self.export_table.response(request, queryset)
        return None

    def _can_export(self, user):
        """
        Выгрузка — отдельное право раздела («Экспорт»): видеть свои записи
        на экране и унести базу файлом — не одно и то же.
        """
        from permissions.backends import can_user_perform_action

        return can_user_perform_action(user, 'EXPORT', self.export_table.resource)

    def list(self, request, *args, **kwargs):
        response = self.export_response(request)
        if response is not None:
            return response
        return super().list(request, *args, **kwargs)


def pick_lang(request) -> str:
    lang = (request.query_params.get('lang') or '')[:2].lower()
    if lang not in LANGS:
        lang = (request.headers.get('Accept-Language') or '')[:2].lower()
    return lang if lang in LANGS else 'ru'


def cell(value, lang):
    """
    Значение для ячейки: время — местное и без пояса, да/нет — словами.

    Пустое остаётся ``None`` (пустая ячейка), а не пустой строкой: иначе
    столбец сумм с одной пустой ячейкой становился текстовым — Excel не
    складывал его автосуммой.
    """
    if isinstance(value, bool):
        return YES_NO[value][lang]
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        return value.replace(tzinfo=None, microsecond=0)
    if isinstance(value, dict):  # уже переведённая подпись
        return value[lang]
    return value


def write_sheet(writer, frame, title):
    """Лист с закреплённой шапкой, автофильтром и шириной столбцов по содержимому."""
    import pandas as pd

    # Excel не принимает в имени листа : \\ / ? * [ ] и длину больше 31
    name = ''.join(ch for ch in title if ch not in ':\\/?*[]')[:31] or 'Sheet'
    frame.to_excel(writer, index=False, sheet_name=name)
    sheet = writer.sheets[name]
    sheet.freeze_panes = 'A2'
    if len(frame.columns):
        sheet.auto_filter.ref = sheet.dimensions
    for index, column in enumerate(frame.columns, start=1):
        sample = [str(column)] + ['' if pd.isna(value) else str(value) for value in frame[column].head(500)]
        width = min(max(len(text) for text in sample) + 2, 60)
        sheet.column_dimensions[sheet.cell(row=1, column=index).column_letter].width = max(width, 8)
        for row in range(2, len(frame) + 2):
            target = sheet.cell(row=row, column=index)
            if isinstance(target.value, datetime):
                target.number_format = 'DD.MM.YYYY HH:MM'
            elif isinstance(target.value, date):
                target.number_format = 'DD.MM.YYYY'


# --- Сводные листы -----------------------------------------------------------

Measure = tuple[dict, Callable[[list], Any]]


def grouped(objects: list, by: list[tuple], measures: list[Measure], lang: str,
            order: str = 'count', total: bool = True):
    """
    Сводная таблица: строки — сочетания ключей ``by``, столбцы — ``measures``.

    Элемент ``by`` — ``(название, ключ)`` или ``(название, ключ, подпись)``:
    ключ должен быть хешируемым (код статуса, дата), подпись превращает его в
    текст ячейки. ``order='count'`` — сначала самые многочисленные группы,
    ``'key'`` — по значению ключа (для дат и часов). Последняя строка — итог.
    """
    import pandas as pd

    groups: dict[tuple, list] = {}
    for obj in objects:
        key = tuple(spec[1](obj) for spec in by)
        groups.setdefault(key, []).append(obj)
    if order == 'key':
        items = sorted(groups.items(), key=lambda pair: tuple((k is None, k if k is not None else 0) for k in pair[0]))
    else:
        items = sorted(groups.items(), key=lambda pair: -len(pair[1]))

    def label(spec, value):
        if value in (None, ''):
            return cell(EMPTY, lang)
        return cell(spec[2](value) if len(spec) > 2 else value, lang)

    rows = [[label(spec, k) for spec, k in zip(by, key, strict=True)] + [fn(group) for _, fn in measures]
            for key, group in items]
    if total and len(items) > 1:
        rows.append([TOTAL[lang]] + [''] * (len(by) - 1) + [fn(objects) for _, fn in measures])
    return pd.DataFrame(rows, columns=[spec[0][lang] for spec in by] + [t[lang] for t, _ in measures])


def count(title: dict, predicate: Callable | None = None) -> Measure:
    if predicate is None:
        return title, len
    return title, lambda items: sum(1 for item in items if predicate(item))


def share(title: dict, predicate: Callable) -> Measure:
    """Доля в процентах, одна цифра после запятой."""
    def measure(items):
        return round(100 * sum(1 for item in items if predicate(item)) / len(items), 1) if items else 0
    return title, measure


def per_value(title_of: Callable[[Any], dict | str], objects: list, key: Callable) -> list[Measure]:
    """По столбцу на каждое встретившееся значение (например, статус заявки)."""
    seen = Counter(key(obj) for obj in objects)

    def counter(value):
        return lambda items: sum(1 for item in items if key(item) == value)

    return [(as_title(title_of(value)), counter(value)) for value, _ in seen.most_common()]


def as_title(value) -> dict:
    return value if isinstance(value, dict) else tr(str(value), str(value), str(value))


def local_date(value):
    return timezone.localtime(value).date() if value else None
