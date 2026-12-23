# real_estate_crm/backend/apps/finances/filters.py

from django.db.models import Q
from django_filters import rest_framework as filters
from apps.people_filter import NumberInFilter

from .models import Payment


def payment_search_q(value):
    """Клиент (имя или телефон) или номер договора — для списка, календаря и долгов."""
    from apps.crm.filters import client_search_q

    return client_search_q(value) | Q(deal__contract_number__icontains=value)

class PaymentFilter(filters.FilterSet):
    client_name = filters.CharFilter(field_name='client__full_name', lookup_expr='icontains')
    deal_id = filters.NumberFilter(field_name='deal__id')
    status = filters.ChoiceFilter(choices=Payment.PaymentStatus.choices)
    due_date_after = filters.DateFilter(field_name='due_date', lookup_expr='gte')
    due_date_before = filters.DateFilter(field_name='due_date', lookup_expr='lte')
    # Фактическая оплата — вторая дата платежа. По ней собирают отчёт
    # о поступлениях: сводная таблица это умела, а список платежей нет.
    payment_date_after = filters.DateFilter(field_name='payment_date', lookup_expr='gte')
    payment_date_before = filters.DateFilter(field_name='payment_date', lookup_expr='lte')
    # День создания строки графика — по местному времени (`__date` переводит
    # время из UTC в часовой пояс проекта). Нужен отчёту «Платежи»
    created_at_after = filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    created_at_before = filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    # «Оплаченные» — проведённые; «неоплаченные» — те, которых ещё ждут
    # (к оплате и просроченные). Возвраты и отменённые — только в «всех»
    paid = filters.ChoiceFilter(choices=[('paid', 'paid'), ('unpaid', 'unpaid')], method='filter_paid')
    # Проект: и платежи сделок, и взносы броней без сделки
    project = filters.NumberFilter(method='filter_project')
    manager = NumberInFilter(field_name='responsible_employee_id')
    method = filters.ChoiceFilter(choices=Payment.PaymentMethod.choices)
    amount_min = filters.NumberFilter(field_name='amount', lookup_expr='gte')
    amount_max = filters.NumberFilter(field_name='amount', lookup_expr='lte')
    # Столбец «Тип платежа»: один или несколько через запятую
    payment_type = NumberInFilter(field_name='payment_type_id')
    search = filters.CharFilter(method='filter_search')

    def filter_project(self, queryset, name, value):
        return queryset.filter(
            Q(deal__property__building__project_id=value)
            | Q(deal__isnull=True, booking__property__building__project_id=value)
        )

    def filter_paid(self, queryset, name, value):
        if value == 'paid':
            return queryset.filter(status=Payment.PaymentStatus.PAID)
        return queryset.filter(status__in=Payment.UNPAID_STATUSES)

    def filter_search(self, queryset, name, value):
        value = value.strip()
        return queryset.filter(payment_search_q(value)) if value else queryset

    class Meta:
        model = Payment
        fields = [
            'client_name', 'deal_id', 'status',
            'due_date_after', 'due_date_before',
            'payment_date_after', 'payment_date_before', 'created_at_after', 'created_at_before', 'paid',
            'project', 'manager', 'method', 'amount_min', 'amount_max', 'payment_type', 'search',
        ]