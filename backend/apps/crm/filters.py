from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from django_filters import rest_framework as filters
from .models import Client
from .models import Application, Meeting  # Убедитесь, что Application импортирована
from apps.people_filter import NumberInFilter
from .funnel import LEAD_FIELDS
from apps.realty.models import Project


class ClientFilter(filters.FilterSet):
    # Фильтр по имени (по частичному совпадению без учета регистра)
    full_name = filters.CharFilter(field_name='full_name', lookup_expr='icontains')

    # Одно поле: имя или телефон в любом написании
    search = filters.CharFilter(method='filter_search')

    def filter_search(self, queryset, name, value):
        value = value.strip()
        return queryset.filter(client_search_q(value, prefix='')) if value else queryset

    # Фильтр по номеру телефона (ищет в связанной модели)
    phone_number = filters.CharFilter(method='filter_phone_number')

    def filter_phone_number(self, queryset, name, value):
        """
        Ищет по любому написанию номера.

        Пользователь набирает «90 123 45 67», а в базе лежит «+998901234567» —
        поиск подстрокой их не сопоставлял. Сравниваем по цифрам.
        """
        from django.db.models import Q

        from .phones import phone_search_variants

        variants = phone_search_variants(value)
        if not variants:
            return queryset

        condition = Q()
        for variant in variants:
            condition |= Q(phone_numbers__phone_number__icontains=variant)
        return queryset.filter(condition).distinct()

    # Фильтр по email
    email = filters.CharFilter(field_name='email', lookup_expr='icontains')

    # Фильтр по статусу (точное совпадение)
    status = filters.ChoiceFilter(choices=Client.ClientStatus.choices)

    # Фильтр по ИНН и ПИНФЛ
    inn = filters.CharFilter(field_name='inn', lookup_expr='icontains')
    pinfl = filters.CharFilter(field_name='pinfl', lookup_expr='icontains')

    # Фильтр по дате создания "от"
    created_at_after = filters.DateFilter(field_name='created_at', lookup_expr='date__gte')

    # Фильтр по дате создания "до"
    created_at_before = filters.DateFilter(field_name='created_at', lookup_expr='date__lte')

    # Фильтр по ответственному менеджеру
    # Один или несколько через запятую — кружки менеджеров над списком
    created_by = NumberInFilter(field_name='created_by_id')

    class Meta:
        model = Client
        # Указываем все поля, по которым можно будет фильтровать
        fields = [
            'full_name',
            'search',
            'phone_number',
            'email',
            'status',
            'inn',
            'pinfl',
            'created_at_after',
            'created_at_before',
            'created_by'
        ]


def client_search_q(value, prefix='client__'):
    """
    Поиск клиента по имени или телефону в любом написании.

    Телефон ищется подзапросом Exists, а не JOIN-ом: у клиента несколько
    номеров, и JOIN размножал бы строки выдачи (пришлось бы делать DISTINCT
    по всей выборке).
    """
    from .models import ClientPhoneNumber
    from .phones import phone_search_variants

    condition = Q(**{f'{prefix}full_name__icontains': value})
    variants = phone_search_variants(value) if any(ch.isdigit() for ch in value) else set()
    if variants:
        phone_q = Q()
        for variant in variants:
            phone_q |= Q(phone_number__icontains=variant)
        client_ref = f'{prefix}pk' if prefix else 'pk'
        condition |= Exists(ClientPhoneNumber.objects.filter(phone_q, client=OuterRef(client_ref)))
    return condition


# Фильтры для заявок
class ApplicationFilter(filters.FilterSet):
    # Статус — код из справочника статусов компании («Недозвон», «Думают»…),
    # можно несколько через запятую. Раньше принимались только пять
    # встроенных кодов, и по своим статусам компании отбор отвечал ошибкой
    status = filters.CharFilter(method='filter_status')

    # Кто ведёт заявку
    created_by = NumberInFilter(field_name='created_by_id')

    # Имя или телефон клиента
    search = filters.CharFilter(method='filter_search')

    # Состояние задач по заявке — то же, что метка на карточке доски
    task_state = filters.ChoiceFilter(
        choices=(('none', 'Нет задач'), ('overdue', 'Задача просрочена'), ('today', 'Задача на сегодня')),
        method='filter_task_state',
    )

    # Фильтр по источнику
    source = filters.ChoiceFilter(choices=Application.ApplicationSource.choices)

    # Источник из справочника: чужого id в выдаче не будет и так — заявки
    # уже ограничены доступом пользователя
    lead_source = filters.NumberFilter(field_name='lead_source_id')

    # Кампания: и название из справочника, и исходная метка
    campaign = filters.CharFilter(method='filter_campaign')

    # Фильтр по ID клиента
    client_id = filters.NumberFilter(field_name='client__id')

    # Фильтр по интересующему проекту (по ID)
    interested_projects = filters.ModelChoiceFilter(
        queryset=Project.objects.all(),
        field_name='interested_projects',
        to_field_name='id'
    )

    # Фильтр по дате создания "от"
    created_at_after = filters.DateFilter(field_name='created_at', lookup_expr='date__gte')

    # Фильтр по дате создания "до"
    created_at_before = filters.DateFilter(field_name='created_at', lookup_expr='date__lte')

    updated_at_before = filters.DateFilter(field_name='updated_at', lookup_expr='date__lte')

    # Данные лида: один или несколько вариантов через запятую
    initial_payment = NumberInFilter(field_name='initial_payment_id')
    desired_area = NumberInFilter(field_name='desired_area_id')
    payment_method = NumberInFilter(field_name='payment_method_id')
    region = NumberInFilter(field_name='region_id')
    lead_quality = NumberInFilter(field_name='lead_quality_id')
    purchase_term = NumberInFilter(field_name='purchase_term_id')
    client_type = NumberInFilter(field_name='client_type_id')

    def filter_campaign(self, queryset, name, value):
        return queryset.filter(
            Q(precise_source__name__icontains=value) | Q(utm_campaign__icontains=value))

    def filter_status(self, queryset, name, value):
        codes = [code.strip() for code in value.split(',') if code.strip()]
        return queryset.filter(status__in=codes) if codes else queryset

    def filter_search(self, queryset, name, value):
        value = value.strip()
        return queryset.filter(client_search_q(value)) if value else queryset

    def filter_task_state(self, queryset, name, value):
        from apps.tasks.models import Task

        # Подзапрос по индексу (application, status, deadline): без JOIN-а
        # и без размножения строк
        open_tasks = Task.objects.filter(application=OuterRef('pk')).exclude(
            status__in=(Task.TaskStatus.COMPLETED, Task.TaskStatus.CANCELLED))
        if value == 'none':
            return queryset.filter(~Exists(open_tasks))
        if value == 'overdue':
            return queryset.filter(Exists(open_tasks.filter(deadline__lt=timezone.now())))
        if value == 'today':
            today = timezone.localdate()
            return queryset.filter(Exists(open_tasks.filter(
                deadline__date=today, deadline__gte=timezone.now())))
        return queryset

    class Meta:
        model = Application
        fields = [
            'status',
            'created_by',
            'search',
            'task_state',
            'source',
            'lead_source',
            'campaign',
            'client_id',
            'interested_projects',
            'created_at_after',
            'created_at_before',
            'updated_at_before',
            *LEAD_FIELDS,
        ]


class MeetingFilter(filters.FilterSet):
    client_name = filters.CharFilter(field_name='client__full_name', lookup_expr='icontains')
    # Имя или телефон клиента
    search = filters.CharFilter(method='filter_search')
    executor_id = NumberInFilter(field_name='executor_id')
    # Кто назначил встречу
    creator_id = NumberInFilter(field_name='creator_id')
    status = filters.ChoiceFilter(choices=Meeting.MeetingStatus.choices)
    # Состояние — как цвет встречи в календаре: запланирована, просрочена,
    # нужен результат (создана системой, результата нет)
    state = filters.ChoiceFilter(
        choices=(('planned', 'Запланирована'), ('overdue', 'Просрочена'), ('needs_result', 'Нужен результат')),
        method='filter_state',
    )
    planned_date_after = filters.DateFilter(field_name='planned_date', lookup_expr='date__gte')
    planned_date_before = filters.DateFilter(field_name='planned_date', lookup_expr='date__lte')
    created_at_after = filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    created_at_before = filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    # Объект интереса: проект или дом
    project_id = filters.NumberFilter(field_name='interested_building__project_id')
    building_id = filters.NumberFilter(field_name='interested_building_id')
    # Встреча по заявке (а не назначенная вне воронки)
    has_application = filters.BooleanFilter(field_name='application', lookup_expr='isnull', exclude=True)

    def filter_search(self, queryset, name, value):
        value = value.strip()
        return queryset.filter(client_search_q(value)) if value else queryset

    def filter_state(self, queryset, name, value):
        now = timezone.now()
        new = Meeting.MeetingStatus.NEW
        if value == 'needs_result':
            return queryset.filter(is_auto_created=True, result_comment='')
        if value == 'overdue':
            return queryset.filter(status=new, planned_date__lt=now)
        return queryset.filter(status=new, planned_date__gte=now)

    class Meta:
        model = Meeting
        fields = ['client_name', 'search', 'executor_id', 'creator_id', 'status', 'state',
                  'planned_date_after', 'planned_date_before', 'created_at_after', 'created_at_before',
                  'project_id', 'building_id', 'has_application']