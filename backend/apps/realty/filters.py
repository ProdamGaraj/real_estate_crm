from django_filters import rest_framework as filters
from django.db.models import Q
from .models import Project, Building, Property

class ProjectFilter(filters.FilterSet):
    """
    Фильтр для поиска по проектам.
    Ищет по частичному совпадению в названии или адресе.
    """
    search = filters.CharFilter(method='filter_search')

    class Meta:
        model = Project
        fields = ['search']

    def filter_search(self, queryset, name, value):
        if not value:
            return queryset
        return queryset.filter(
            Q(name__icontains=value) | Q(address__icontains=value)
        )

class BuildingFilter(filters.FilterSet):
    """
    Фильтр для поиска по домам.
    Ищет по частичному совпадению в названии.
    """
    search = filters.CharFilter(field_name='name', lookup_expr='icontains')

    class Meta:
        model = Building
        fields = ['search']

class PropertyFilter(filters.FilterSet):
    """Отбор объектов дома — те же поля, что над таблицей на странице дома."""
    property_type = filters.ChoiceFilter(choices=Property.PropertyType.choices)
    status = filters.ChoiceFilter(choices=Property.PropertyStatus.choices)
    unit_number = filters.CharFilter(field_name='unit_number', lookup_expr='icontains')
    floor = filters.NumberFilter(field_name='floor')
    # Столбцы «Площадь» и «Цена» таблицы дома
    area_min = filters.NumberFilter(field_name='area', lookup_expr='gte')
    area_max = filters.NumberFilter(field_name='area', lookup_expr='lte')
    price_min = filters.NumberFilter(field_name='price', lookup_expr='gte')
    price_max = filters.NumberFilter(field_name='price', lookup_expr='lte')

    class Meta:
        model = Property
        fields = ['property_type', 'status', 'unit_number', 'floor', 'area_min', 'area_max', 'price_min', 'price_max']
