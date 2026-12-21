"""
Отбор по сотрудникам — кружки над списком раздела.

Кружки стоят в верхней строке раздела (рядом с вкладками или заголовком), а
поиск и кнопка «Фильтры» — строкой ниже. Отбор уходит на сервер, поэтому
действует на все виды раздела (список, доска, календарь), на постраничную
выдачу и на выгрузку в Excel.

* Фильтр сотрудника принимает несколько id через запятую: ``?created_by=3,7``
  (``NumberInFilter``). Один id, как раньше, тоже работает.
* ``?people=options`` — кого показывать кружками: сотрудники, чьи записи
  пользователь видит в этом разделе, самые активные первыми. Варианты
  берутся без фильтров страницы, чтобы выбор одного человека не прятал
  остальных; у менеджера с правом «только свои» вариант один — и кружков
  нет вовсе. Список пользователей (/users/) для этого не годится: его видят
  только те, у кого есть право на раздел «Пользователи».
"""

from __future__ import annotations

import django_filters
from django.db.models import Count
from rest_framework.response import Response

from apps.common import employee_name

# Больше кружков не поместится и в меню «ещё»; самые активные — первыми
MAX_PEOPLE = 500


class NumberInFilter(django_filters.BaseInFilter, django_filters.NumberFilter):
    """Один или несколько id через запятую: ``?assignee=3,7``."""


class PeopleOptionsMixin:
    """
    Ответ на ``?people=options`` для списка DRF; ``people_field`` — поле
    сотрудника. Другие поля сотрудников списка (например, кто назначил
    встречу) перечислены в ``extra_people_fields`` и запрашиваются
    ``?people=options&field=creator``.
    """
    people_field: str
    extra_people_fields: tuple = ()

    def people_response(self, request):
        """Варианты кружков или ``None``, если это обычный запрос списка."""
        if request.query_params.get('people') != 'options':
            return None
        visible = self.get_queryset()
        asked = request.query_params.get('field')
        field = asked if asked in self.extra_people_fields else self.people_field
        # Через подзапрос: у некоторых списков в get_queryset есть соединения
        # и агрегаты, которые размножили бы строки при подсчёте
        rows = (
            visible.model._default_manager
            .filter(pk__in=visible.values('pk'), **{f'{field}__isnull': False})
            .values(f'{field}_id', f'{field}__first_name', f'{field}__last_name', f'{field}__username')
            .annotate(total=Count('pk'))
            .order_by('-total', f'{field}__first_name')[:MAX_PEOPLE]
        )
        return Response([
            {
                'id': row[f'{field}_id'],
                'name': employee_name(_Person(row, field)),
                'count': row['total'],
            }
            for row in rows
        ])

    def list(self, request, *args, **kwargs):
        response = self.people_response(request)
        if response is not None:
            return response
        return super().list(request, *args, **kwargs)


class _Person:
    """Строка ``values()`` в виде, который понимает ``employee_name``."""

    def __init__(self, row, field):
        self.first_name = row[f'{field}__first_name']
        self.last_name = row[f'{field}__last_name']
        self._username = row[f'{field}__username']

    def get_username(self):
        return self._username
