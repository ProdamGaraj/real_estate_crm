"""
Фильтры раздела «Звонки».

Набор продиктован тем, как разделом пользуются: руководитель смотрит
период и сотрудника, менеджер — свои недозвоны, служба контроля ищет
разговор по номеру клиента.

Поиск по номеру отдельно: клиент диктует его как придётся, а в базе
номера приведены к единому виду. Поэтому ищем не по введённой строке, а
по всем её вариантам написания — иначе «90 123-45-67» не находит
``+998901234567``.
"""

import django_filters
from django.db.models import Q

from apps.crm.phones import phone_search_variants
from apps.people_filter import NumberInFilter

from .models import Call


class CallFilter(django_filters.FilterSet):
    date_from = django_filters.DateTimeFilter(field_name='started_at', lookup_expr='gte')
    date_to = django_filters.DateTimeFilter(field_name='started_at', lookup_expr='lte')
    min_talk = django_filters.NumberFilter(field_name='talk_sec', lookup_expr='gte')
    max_talk = django_filters.NumberFilter(field_name='talk_sec', lookup_expr='lte')
    # Столбец «Клиент»: имя из карточки, к которой привязан звонок
    client_name = django_filters.CharFilter(field_name='client__full_name', lookup_expr='icontains')
    has_recording = django_filters.BooleanFilter(method='filter_has_recording')
    has_result = django_filters.BooleanFilter(method='filter_has_result')
    phone = django_filters.CharFilter(method='filter_phone')
    # Один или несколько сотрудников через запятую — кружки над списком
    user = NumberInFilter(field_name='user_id')

    class Meta:
        model = Call
        fields = [
            'direction', 'status', 'source', 'user',
            'client', 'application', 'result', 'department', 'tracking_number',
        ]

    def filter_has_recording(self, queryset, name, value):
        from .models import CallRecording

        ready = Q(recording__status=CallRecording.Status.READY)
        return queryset.filter(ready) if value else queryset.exclude(ready)

    def filter_has_result(self, queryset, name, value):
        # Незакрытые звонки — рабочий список менеджера на конец дня
        return queryset.filter(result__isnull=not value)

    def filter_phone(self, queryset, name, value):
        variants = phone_search_variants(value)
        if not variants:
            return queryset
        condition = Q()
        for variant in variants:
            condition |= Q(client_phone__contains=variant)
        return queryset.filter(condition)
