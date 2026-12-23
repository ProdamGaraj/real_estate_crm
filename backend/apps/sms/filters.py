"""Отбор журнала SMS: по полю на каждый столбец таблицы."""

import django_filters
from django.db.models import Q

from apps.crm.phones import phone_search_variants

from .models import SmsMessage


class SmsMessageFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    date_to = django_filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    phone = django_filters.CharFilter(method='filter_phone')
    client_name = django_filters.CharFilter(field_name='client__full_name', lookup_expr='icontains')
    contract = django_filters.CharFilter(field_name='deal__contract_number', lookup_expr='icontains')
    text = django_filters.CharFilter(field_name='text', lookup_expr='icontains')
    # Столбец «Итог»: причина отказа или статус словами провайдера
    result = django_filters.CharFilter(method='filter_result')

    class Meta:
        model = SmsMessage
        fields = ['company', 'purpose', 'provider', 'status', 'client', 'deal']

    def filter_phone(self, queryset, name, value):
        condition = Q()
        for variant in phone_search_variants(value):
            condition |= Q(phone__contains=variant)
        return queryset.filter(condition)

    def filter_result(self, queryset, name, value):
        return queryset.filter(Q(error__icontains=value) | Q(provider_status__icontains=value))
