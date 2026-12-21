"""
Выгрузка заявок и встреч в Excel: столбцы на выбор и сводные листы.

Механика общая — см. ``apps/table_export.py``.
"""

from django.db.models import Prefetch
from django.utils import timezone

from apps.common import employee_name
from apps.labels import CLIENT_STATUS, GENDER
from apps.table_export import (
    Column, Summary, TableExport, count, grouped, local_date, per_value, share, tr,
)

from .models import Application, ApplicationStatus, ClientPhoneNumber, LeadSourceType, Meeting

SOURCE_TYPES = {
    LeadSourceType.INTERNET: tr('Интернет', 'Internet', 'Internet'),
    LeadSourceType.SOCIAL_MEDIA: tr('Соцсети', 'Social media', 'Ijtimoiy tarmoqlar'),
    LeadSourceType.OFFICE: tr('Офис', 'Office', 'Ofis'),
    LeadSourceType.CALL: tr('Звонок', 'Call', "Qo'ng'iroq"),
}

MEETING_STATUS = {
    Meeting.MeetingStatus.NEW: tr('Запланирована', 'Planned', 'Rejalashtirilgan'),
    Meeting.MeetingStatus.COMPLETED: tr('Состоялась', 'Held', "Bo'lib o'tdi"),
    Meeting.MeetingStatus.CANCELLED: tr('Не состоялась', 'Did not happen', "Bo'lmadi"),
}

NUMBER = tr('№', 'No.', '№')
CLIENT = tr('Клиент', 'Client', 'Mijoz')
PHONE = tr('Телефон', 'Phone', 'Telefon')
COMMENT = tr('Комментарий', 'Comment', 'Izoh')
CREATED = tr('Создана', 'Created', 'Yaratilgan')
UPDATED = tr('Изменена', 'Updated', "O'zgartirilgan")
TOTAL_COUNT = tr('Всего', 'Total', 'Jami')
DAY = tr('Дата', 'Date', 'Sana')


def primary_phone(client):
    """Основной номер клиента из уже загруженных номеров, иначе первый."""
    if client is None:
        return ''
    phones = list(client.phone_numbers.all())
    phones.sort(key=lambda phone: (not phone.is_primary, phone.id))
    return phones[0].phone_number if phones else ''


def phones_prefetch(prefix):
    return Prefetch(f'{prefix}phone_numbers', queryset=ClientPhoneNumber.objects.order_by('id'))


# --- Заявки ------------------------------------------------------------------

def application_context(objects, lang):
    """
    Названия статусов: справочник компании, затем общесистемный, затем
    встроенный перечень. Статусы настраиваются, поэтому код в файле был бы
    непонятен.
    """
    names = {}
    for status in ApplicationStatus.objects.all().only('company_id', 'code', 'name'):
        names[(status.company_id, status.code)] = status.name
    builtin = dict(Application.ApplicationStatusChoices.choices)

    def status_name(app):
        return (names.get((app.company_id, app.status)) or names.get((None, app.status))
                or builtin.get(app.status) or app.status)

    return {'status_name': status_name}


def application_status(app, ctx):
    return ctx['status_name'](app)


def by_manager(objects, ctx):
    lang, name = ctx['lang'], ctx['status_name']
    return grouped(
        objects,
        [(tr('Менеджер', 'Manager', 'Menejer'), lambda app: employee_name(app.created_by))],
        [count(TOTAL_COUNT)] + per_value(lambda status: status, objects, name),
        lang,
    )


def by_source(objects, ctx):
    lang, name = ctx['lang'], ctx['status_name']
    return grouped(
        objects,
        [
            (tr('Тип источника', 'Source type', 'Manba turi'), lambda app: app.source, SOURCE_TYPES.get),
            (tr('Источник', 'Source', 'Manba'), lambda app: app.lead_source.name if app.lead_source else None),
            (tr('Кампания', 'Campaign', 'Kampaniya'), lambda app: app.precise_source.name if app.precise_source else None),
        ],
        [count(TOTAL_COUNT)] + per_value(lambda status: status, objects, name),
        lang,
    )


def by_status(objects, ctx):
    return grouped(
        objects,
        [(tr('Статус', 'Status', 'Holat'), ctx['status_name'])],
        [count(TOTAL_COUNT)],
        ctx['lang'],
    )


def applications_by_day(objects, ctx):
    return grouped(
        objects,
        [(DAY, lambda app: local_date(app.created_at))],
        [count(tr('Заявок', 'Leads', 'Arizalar'))],
        ctx['lang'], order='key',
    )


# Поля-меню заявки: названия вариантов переводятся в самом справочнике
LEAD_FIELD_TITLES = {
    'client_type': tr('Тип клиента', 'Client type', 'Mijoz turi'),
    'lead_quality': tr('Качество лида', 'Lead quality', 'Lid sifati'),
    'initial_payment': tr('Первоначальный взнос', 'Down payment', "Boshlang'ich to'lov"),
    'desired_area': tr('Желаемая площадь', 'Desired area', 'Kerakli maydon'),
    'payment_method': tr('Способ оплаты', 'Payment method', "To'lov turi"),
    'region': tr('Регион', 'Region', 'Manzil'),
    'purchase_term': tr('Когда купит', 'When they will buy', 'Qachon xarid qiladi'),
}


def lead_column(key, title):
    def value(app, ctx):
        option = getattr(app, key)
        return option.label(ctx['lang']) if option else ''
    # В наборе по умолчанию — то, по чему руководитель оценивает лид
    return Column(key, title, value, default=key in ('client_type', 'lead_quality'))


LEAD_COLUMNS = [lead_column(key, title) for key, title in LEAD_FIELD_TITLES.items()]

APPLICATIONS_EXPORT = TableExport(
    name='applications',
    resource='APPLICATION',
    columns=[
        Column('id', NUMBER, lambda app, ctx: app.id),
        Column('created_at', CREATED, lambda app, ctx: app.created_at),
        Column('client', CLIENT, lambda app, ctx: app.client.full_name if app.client else ''),
        Column('phone', PHONE, lambda app, ctx: primary_phone(app.client)),
        Column('status', tr('Статус', 'Status', 'Holat'), application_status),
        Column('source', tr('Тип источника', 'Source type', 'Manba turi'),
               lambda app, ctx: SOURCE_TYPES.get(app.source, app.source)),
        Column('lead_source', tr('Источник', 'Source', 'Manba'),
               lambda app, ctx: app.lead_source.name if app.lead_source else ''),
        Column('campaign', tr('Кампания', 'Campaign', 'Kampaniya'),
               lambda app, ctx: app.precise_source.name if app.precise_source else ''),
        Column('manager', tr('Менеджер', 'Manager', 'Menejer'), lambda app, ctx: employee_name(app.created_by)),
        Column('projects', tr('Интересующие проекты', 'Projects of interest', 'Qiziqqan loyihalar'),
               lambda app, ctx: ', '.join(project.name for project in app.interested_projects.all())),
        *LEAD_COLUMNS,
        Column('open_tasks', tr('Открытых задач', 'Open tasks', 'Ochiq vazifalar'),
               lambda app, ctx: getattr(app, 'open_tasks_count', None) or 0),
        Column('next_task', tr('Ближайший срок задачи', 'Next task due', 'Yaqin vazifa muddati'),
               lambda app, ctx: getattr(app, 'next_task_deadline', None)),
        Column('rejection_reason', tr('Причина отказа', 'Rejection reason', 'Rad etish sababi'),
               lambda app, ctx: str(app.rejection_reason) if app.rejection_reason else '', default=False),
        Column('notes', COMMENT, lambda app, ctx: app.notes, default=False),
        Column('updated_at', UPDATED, lambda app, ctx: app.updated_at, default=False),
        Column('utm_source', tr('utm_source', 'utm_source', 'utm_source'), lambda app, ctx: app.utm_source, default=False),
        Column('utm_medium', tr('utm_medium', 'utm_medium', 'utm_medium'), lambda app, ctx: app.utm_medium, default=False),
        Column('utm_campaign', tr('utm_campaign', 'utm_campaign', 'utm_campaign'),
               lambda app, ctx: app.utm_campaign, default=False),
    ],
    summaries=[
        Summary('by_manager', tr('По менеджерам', 'By manager', "Menejerlar bo'yicha"), by_manager),
        Summary('by_source', tr('По источникам', 'By source', "Manbalar bo'yicha"), by_source),
        Summary('by_status', tr('По статусам', 'By status', "Holatlar bo'yicha"), by_status),
        Summary('by_day', tr('По дням', 'By day', "Kunlar bo'yicha"), applications_by_day),
    ],
    prepare=lambda queryset: queryset.select_related('rejection_reason', *LEAD_FIELD_TITLES).prefetch_related(
        phones_prefetch('client__'), 'interested_projects',
    ),
    context=application_context,
)


# --- Встречи -----------------------------------------------------------------

def meeting_overdue(meeting):
    return meeting.status == Meeting.MeetingStatus.NEW and meeting.planned_date < timezone.now()


def building_name(building):
    if building is None:
        return ''
    project = getattr(building, 'project', None)
    return f'{project.name} · {building.name}' if project else building.name


MEETING_MEASURES = [
    count(TOTAL_COUNT),
    count(tr('Запланировано', 'Planned', 'Rejalashtirilgan'),
          lambda m: m.status == Meeting.MeetingStatus.NEW and not meeting_overdue(m)),
    count(tr('Состоялось', 'Held', "Bo'lib o'tdi"), lambda m: m.status == Meeting.MeetingStatus.COMPLETED),
    count(tr('Не состоялось', 'Did not happen', "Bo'lmadi"), lambda m: m.status == Meeting.MeetingStatus.CANCELLED),
    count(tr('Просрочено', 'Overdue', "Muddati o'tgan"), meeting_overdue),
    share(tr('Состоялось, %', 'Held, %', "Bo'lib o'tdi, %"), lambda m: m.status == Meeting.MeetingStatus.COMPLETED),
]


MEETINGS_EXPORT = TableExport(
    name='meetings',
    resource='MEETING',
    columns=[
        Column('id', NUMBER, lambda m, ctx: m.id),
        Column('planned_date', tr('Дата и время', 'Date and time', 'Sana va vaqt'), lambda m, ctx: m.planned_date),
        Column('client', CLIENT, lambda m, ctx: m.client.full_name if m.client else ''),
        Column('phone', PHONE, lambda m, ctx: primary_phone(m.client)),
        Column('executor', tr('Исполнитель', 'Executor', 'Ijrochi'), lambda m, ctx: employee_name(m.executor)),
        Column('status', tr('Статус', 'Status', 'Holat'), lambda m, ctx: MEETING_STATUS.get(m.status, m.status)),
        Column('overdue', tr('Просрочена', 'Overdue', "Muddati o'tgan"), lambda m, ctx: meeting_overdue(m)),
        Column('building', tr('Объект интереса', 'Property of interest', 'Qiziqqan obyekt'),
               lambda m, ctx: building_name(m.interested_building)),
        Column('comment', COMMENT, lambda m, ctx: m.comment),
        Column('result_comment', tr('Результат', 'Outcome', 'Natija'), lambda m, ctx: m.result_comment),
        Column('creator', tr('Кто назначил', 'Scheduled by', 'Kim belgilagan'),
               lambda m, ctx: employee_name(m.creator), default=False),
        Column('actual_date', tr('Фактическая дата', 'Actual date', 'Haqiqiy sana'),
               lambda m, ctx: m.actual_date, default=False),
        Column('application', tr('№ заявки', 'Lead No.', 'Ariza №'), lambda m, ctx: m.application_id, default=False),
        Column('created_at', CREATED, lambda m, ctx: m.created_at, default=False),
    ],
    summaries=[
        Summary('by_executor', tr('По исполнителям', 'By executor', "Ijrochilar bo'yicha"),
                lambda objects, ctx: grouped(
                    objects, [(tr('Исполнитель', 'Executor', 'Ijrochi'), lambda m: employee_name(m.executor))],
                    MEETING_MEASURES, ctx['lang'])),
        Summary('by_day', tr('По дням', 'By day', "Kunlar bo'yicha"),
                lambda objects, ctx: grouped(
                    objects, [(DAY, lambda m: local_date(m.planned_date))], MEETING_MEASURES, ctx['lang'], order='key')),
    ],
    prepare=lambda queryset: queryset.prefetch_related(None).select_related(
        'client', 'creator', 'executor', 'interested_building__project',
    ).prefetch_related(phones_prefetch('client__')),
)


# --- Клиенты -----------------------------------------------------------------
#
# Паспортные данные в выгрузку не входят: файл уходит за пределы CRM, а
# паспорт нужен только в договоре — его видно в карточке клиента.

def client_counts(queryset):
    """Заявки, сделки и брони клиента — подзапросами, без размножения строк."""
    from django.db.models import Count, IntegerField, OuterRef, Subquery
    from django.db.models.functions import Coalesce

    from apps.deals.models import Booking, Deal

    def counter(model, **extra):
        rows = (model.objects.filter(client=OuterRef('pk'), **extra).order_by()
                .values('client').annotate(total=Count('pk')).values('total'))
        return Coalesce(Subquery(rows, output_field=IntegerField()), 0)

    return queryset.annotate(
        export_applications=counter(Application, is_deleted=False),
        export_deals=counter(Deal),
        export_bookings=counter(Booking),
    )


def all_phones(client):
    phones = sorted(client.phone_numbers.all(), key=lambda phone: (not phone.is_primary, phone.id))
    return ', '.join(phone.phone_number for phone in phones) or None


CLIENT_STATUS_TITLE = tr('Статус', 'Status', 'Holat')
CLIENT_MANAGER = tr('Менеджер', 'Manager', 'Menejer')


def clients_by_month(objects, ctx):
    return grouped(
        objects,
        [(tr('Месяц', 'Month', 'Oy'), lambda client: local_date(client.created_at).replace(day=1),
          lambda value: value.strftime('%m.%Y'))],
        [count(tr('Новых клиентов', 'New clients', 'Yangi mijozlar')),
         count(tr('Со сделкой', 'With a deal', 'Bitimi bor'), lambda client: client.export_deals > 0)],
        ctx['lang'], order='key',
    )


def clients_by_manager(objects, ctx):
    return grouped(
        objects,
        [(CLIENT_MANAGER, lambda client: employee_name(client.created_by))],
        [count(TOTAL_COUNT)]
        + [count(title, lambda client, code=code: client.status == code) for code, title in CLIENT_STATUS.items()]
        + [count(tr('Со сделкой', 'With a deal', 'Bitimi bor'), lambda client: client.export_deals > 0),
           share(tr('Со сделкой, %', 'With a deal, %', 'Bitimi bor, %'), lambda client: client.export_deals > 0)],
        ctx['lang'],
    )


CLIENTS_COLUMNS = [
    Column('id', NUMBER, lambda c, ctx: c.id),
    Column('full_name', CLIENT, lambda c, ctx: c.full_name),
    Column('phone', PHONE, lambda c, ctx: primary_phone(c)),
    Column('phones', tr('Все телефоны', 'All phones', 'Barcha telefonlar'), lambda c, ctx: all_phones(c),
           default=False),
    Column('email', tr('Email', 'Email', 'Email'), lambda c, ctx: c.email),
    Column('status', CLIENT_STATUS_TITLE, lambda c, ctx: CLIENT_STATUS.get(c.status, c.status)),
    Column('manager', CLIENT_MANAGER, lambda c, ctx: employee_name(c.created_by)),
    Column('created_at', tr('Создан', 'Created', 'Yaratilgan'), lambda c, ctx: c.created_at),
    Column('applications', tr('Заявок', 'Leads', 'Arizalar'), lambda c, ctx: c.export_applications),
    Column('deals', tr('Сделок', 'Deals', 'Bitimlar'), lambda c, ctx: c.export_deals),
    Column('bookings', tr('Броней', 'Bookings', 'Bronlar'), lambda c, ctx: c.export_bookings, default=False),
    Column('date_of_birth', tr('Дата рождения', 'Date of birth', "Tug'ilgan sana"),
           lambda c, ctx: c.date_of_birth, default=False),
    Column('gender', tr('Пол', 'Gender', 'Jinsi'), lambda c, ctx: GENDER.get(c.gender), default=False),
    Column('inn', tr('ИНН', 'TIN', 'STIR'), lambda c, ctx: c.inn or None, default=False),
    Column('pinfl', tr('ПИНФЛ', 'PINFL', 'JShShIR'), lambda c, ctx: c.pinfl or None, default=False),
    Column('registration_address', tr('Адрес прописки', 'Registered address', "Ro'yxatdagi manzil"),
           lambda c, ctx: c.registration_address or None, default=False),
    Column('comment', COMMENT, lambda c, ctx: c.comment or None, default=False),
    Column('updated_at', UPDATED, lambda c, ctx: c.updated_at, default=False),
]


CLIENTS_EXPORT = TableExport(
    name='clients',
    resource='CLIENT',
    columns=CLIENTS_COLUMNS,
    summaries=[
        Summary('by_manager', tr('По менеджерам', 'By manager', "Menejerlar bo'yicha"), clients_by_manager),
        Summary('by_month', tr('По месяцам', 'By month', "Oylar bo'yicha"), clients_by_month),
    ],
    # Список на экране уже грузит номера своим prefetch — заменяем его
    prepare=lambda queryset: client_counts(
        queryset.select_related('created_by').prefetch_related(None)
        .prefetch_related(Prefetch('phone_numbers', queryset=ClientPhoneNumber.objects.order_by('id')))),
)
