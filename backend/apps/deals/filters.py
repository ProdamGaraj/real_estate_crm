# dieforglory/ai_crm/ai_crm-297f05ecec9a7a368e6ea96ef53d61a3abc0291f/real_estate_crm/backend/apps/deals/filters.py
from django.db.models import Exists, OuterRef, Q
from django_filters import rest_framework as filters

from apps.people_filter import NumberInFilter
from apps.realty.models import Property

from .models import Booking, Deal


def search_q(value):
    """Клиент (имя или телефон в любом написании) или номер договора."""
    from apps.crm.filters import client_search_q

    return client_search_q(value) | Q(contract_number__icontains=value)


def _payments(**condition):
    from apps.finances.models import Payment

    return Payment.objects.filter(**condition)


class BookingFilter(filters.FilterSet):
    client_name = filters.CharFilter(field_name='client__full_name', lookup_expr='icontains')
    contract_number = filters.CharFilter(field_name='contract_number', lookup_expr='icontains')
    property_id = filters.NumberFilter(field_name='property__id')
    project_id = filters.NumberFilter(field_name='property__building__project__id')
    building_id = filters.NumberFilter(field_name='property__building__id')
    created_by_id = NumberInFilter(field_name='created_by_id')
    status = filters.ChoiceFilter(choices=Booking.BookingStatus.choices)
    # Действующие и ожидающие одним фильтром: с ними и работают
    live = filters.BooleanFilter(method='filter_live')
    created_at_after = filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    created_at_before = filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    ends_after = filters.DateFilter(field_name='end_date', lookup_expr='date__gte')
    ends_before = filters.DateFilter(field_name='end_date', lookup_expr='date__lte')
    # Столбцы «Даты» (начало), «Срок» и «Цена брони»
    starts_after = filters.DateFilter(field_name='start_date', lookup_expr='date__gte')
    starts_before = filters.DateFilter(field_name='start_date', lookup_expr='date__lte')
    duration_min = filters.NumberFilter(field_name='duration_days', lookup_expr='gte')
    duration_max = filters.NumberFilter(field_name='duration_days', lookup_expr='lte')
    price_min = filters.NumberFilter(field_name='price', lookup_expr='gte')
    price_max = filters.NumberFilter(field_name='price', lookup_expr='lte')
    property_type = filters.ChoiceFilter(field_name='property__property_type', choices=Property.PropertyType.choices)
    # Клиент (имя или телефон) или номер договора брони — одним полем
    search = filters.CharFilter(method='filter_search')
    # Взнос за бронь: оплачен, ждёт оплаты, просрочен или взноса нет вовсе
    fee_state = filters.ChoiceFilter(
        choices=(('paid', 'Оплачен'), ('unpaid', 'Не оплачен'), ('overdue', 'Просрочен'), ('none', 'Без взноса')),
        method='filter_fee_state',
    )
    # Договор брони оформлен (есть номер)
    has_contract = filters.BooleanFilter(method='filter_has_contract')
    # Бронь стала сделкой
    has_deal = filters.BooleanFilter(field_name='deal', lookup_expr='isnull', exclude=True)

    class Meta:
        model = Booking
        fields = [
            'client_name', 'contract_number', 'property_id', 'project_id', 'building_id',
            'created_by_id', 'status', 'live', 'created_at_after', 'created_at_before',
            'ends_after', 'ends_before', 'property_type', 'search', 'fee_state', 'has_contract', 'has_deal',
            'starts_after', 'starts_before', 'duration_min', 'duration_max', 'price_min', 'price_max',
        ]

    def filter_search(self, queryset, name, value):
        value = value.strip()
        return queryset.filter(search_q(value)) if value else queryset

    def filter_fee_state(self, queryset, name, value):
        fees = _payments(booking=OuterRef('pk'))
        if value == 'none':
            return queryset.filter(~Exists(fees))
        if value == 'paid':
            return queryset.filter(Exists(fees.filter(status='PAID')))
        if value == 'overdue':
            return queryset.filter(Exists(fees.filter(status='OVERDUE')))
        return queryset.filter(Exists(fees.filter(status__in=('PENDING', 'OVERDUE'))))

    def filter_has_contract(self, queryset, name, value):
        filled = Q(contract_number__isnull=False) & ~Q(contract_number='')
        return queryset.filter(filled) if value else queryset.exclude(filled)

    def filter_live(self, queryset, name, value):
        if value is None:
            return queryset
        if value:
            return queryset.filter(status__in=Booking.LIVE_STATUSES)
        return queryset.exclude(status__in=Booking.LIVE_STATUSES)

class DealFilter(filters.FilterSet):
    client_name = filters.CharFilter(field_name='client__full_name', lookup_expr='icontains')
    # Номер ищется по части: «015» находит «А-015/2026»
    contract_number = filters.CharFilter(field_name='contract_number', lookup_expr='icontains')
    property_id = filters.NumberFilter(field_name='property__id')
    project_id = filters.NumberFilter(field_name='property__building__project_id')
    building_id = filters.NumberFilter(field_name='property__building_id')
    created_by_id = NumberInFilter(field_name='created_by_id')
    status = filters.ChoiceFilter(choices=Deal.DealStatus.choices)
    contract_date_after = filters.DateFilter(field_name='contract_date', lookup_expr='gte')
    contract_date_before = filters.DateFilter(field_name='contract_date', lookup_expr='lte')
    price_min = filters.NumberFilter(field_name='contract_price', lookup_expr='gte')
    price_max = filters.NumberFilter(field_name='contract_price', lookup_expr='lte')
    created_at_after = filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    created_at_before = filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    property_type = filters.ChoiceFilter(field_name='property__property_type', choices=Property.PropertyType.choices)
    currency = filters.ChoiceFilter(choices=Deal.Currency.choices)
    # План оплаты (тип платежа из «Финансов»)
    payment_plan = filters.NumberFilter(field_name='payment_plan_id')
    # Клиент (имя или телефон) или номер договора — одним полем
    search = filters.CharFilter(method='filter_search')
    # Есть просроченные платежи — подзапросом по индексу (status, due_date)
    has_debt = filters.BooleanFilter(method='filter_has_debt')
    # Состояние оплаты по графику: просрочка, платит по графику, оплачено
    # целиком, графика нет
    payment_state = filters.ChoiceFilter(
        choices=(('overdue', 'Есть просрочка'), ('on_track', 'Платит по графику'),
                 ('paid', 'Оплачено полностью'), ('no_schedule', 'Нет графика')),
        method='filter_payment_state',
    )
    # Договор подписан клиентом
    signed = filters.BooleanFilter(field_name='client_signature_date', lookup_expr='isnull', exclude=True)
    has_discount = filters.BooleanFilter(method='filter_has_discount')

    def filter_search(self, queryset, name, value):
        value = value.strip()
        return queryset.filter(search_q(value)) if value else queryset

    def filter_has_debt(self, queryset, name, value):
        overdue = Exists(_payments(deal=OuterRef('pk'), status='OVERDUE'))
        return queryset.filter(overdue) if value else queryset.filter(~overdue)

    def filter_payment_state(self, queryset, name, value):
        schedule = _payments(deal=OuterRef('pk')).exclude(status='CANCELLED')
        overdue = Exists(schedule.filter(status='OVERDUE'))
        unpaid = Exists(schedule.filter(status__in=('PENDING', 'OVERDUE')))
        if value == 'no_schedule':
            return queryset.filter(~Exists(schedule))
        if value == 'overdue':
            return queryset.filter(overdue)
        if value == 'on_track':
            return queryset.filter(unpaid & ~overdue)
        return queryset.filter(Exists(schedule.filter(status='PAID')) & ~unpaid)

    def filter_has_discount(self, queryset, name, value):
        applied = Exists(Deal.applied_discounts.through.objects.filter(deal_id=OuterRef('pk')))
        return queryset.filter(applied) if value else queryset.filter(~applied)

    class Meta:
        model = Deal
        fields = [
            'client_name',
            'contract_number',
            'property_id',
            'created_by_id',
            'status',
            'contract_date_after',
            'contract_date_before',
            'project_id',
            'building_id',
            'price_min',
            'price_max',
            'search',
            'has_debt',
            'created_at_after',
            'created_at_before',
            'property_type',
            'currency',
            'payment_plan',
            'payment_state',
            'signed',
            'has_discount',
        ]