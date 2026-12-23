"""
Каталог данных дашборда: что можно вывести на виджет.

Каждый набор — раздел CRM в деловых терминах («контрактация»,
«поступления», «график платежей»), а не таблица базы: так сотрудник
собирает виджет, не зная устройства данных. Набор доступен, если у
сотрудника есть просмотр соответствующего раздела (``resource``).

Правила отбора повторяют разделы и отчёты, чтобы цифры сходились:

* контрактация — сделки «В работе» и «Успешно закрыта» по дате договора
  (``apps/deals/contracting.py``);
* поступления — оплаченные платежи по дате оплаты, взносы по броням —
  отдельным показателем (``finances.services.exclude_booking_fees``);
* график и долг — без платежей отменённых и расторгнутых сделок
  (``finances.services.exclude_dead_deals``), просрочка освежается так же,
  как в «Финансах».
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Case, CharField, DateField as ModelDateField, Q, Value, When
from django.db.models.functions import Coalesce, TruncDate

from apps.calls.exports import DIRECTION as CALL_DIRECTION, SOURCE as CALL_SOURCE, STATUS as CALL_STATUS
from apps.calls.models import Call, CallResult
from apps.crm.exports import LEAD_FIELD_TITLES, MEETING_STATUS, SOURCE_TYPES
from apps.crm.models import Application, ApplicationStatus, Client, LeadOption, LeadSource, Meeting, RejectionReason
from apps.deals.contracting import CONTRACTED_STATUSES
from apps.deals.models import Booking, Deal
from apps.finances.models import Payment, PaymentType
from apps.finances.services import (
    RECEIVED, dead_booking_statuses, dead_deal_statuses, refresh_overdue_payments_throttled,
)
from apps.labels import (
    BOOKING_STATUS, CLIENT_STATUS, DEAL_STATUS, FINISHING, GENDER, PAYMENT_METHOD,
    PAYMENT_STATUS as ALL_PAYMENT_STATUS, PROPERTY_STATUS, PROPERTY_TYPE,
)
from apps.realty.models import Building, Project, Property
from apps.table_export import tr
from apps.tasks.exports import PRIORITY as TASK_PRIORITY, STATUS as TASK_STATUS
from apps.tasks.models import Task
from permissions.models import Department

from .engine import (
    Dataset, DateField, Dimension, Measure, Part, model_labels, ratio, static_choices, user_labels,
)

SECTIONS = {
    'leads': tr('Заявки и клиенты', 'Leads and clients', 'Arizalar va mijozlar'),
    'sales': tr('Продажи', 'Sales', 'Sotuvlar'),
    'finance': tr('Деньги', 'Money', 'Pul'),
    'inventory': tr('Объекты', 'Units', 'Obyektlar'),
    'calls': tr('Звонки', 'Calls', "Qo'ng'iroqlar"),
    'tasks': tr('Задачи и встречи', 'Tasks and meetings', 'Vazifalar va uchrashuvlar'),
}

# --- общие подписи -----------------------------------------------------------

COUNT = tr('Количество', 'Count', 'Soni')
MANAGER = tr('Менеджер', 'Manager', 'Menejer')
PROJECT = tr('Проект', 'Project', 'Loyiha')
BUILDING = tr('Дом', 'Building', 'Uy')
STATUS = tr('Статус', 'Status', 'Holat')
CREATED = tr('Дата создания', 'Created', 'Yaratilgan sana')

GREEN, RED, BLUE, ORANGE, GREY, GOLD, PURPLE = (
    '#4caf50', '#ef5350', '#42a5f5', '#ffa726', '#9e9e9e', '#D4A017', '#ab47bc',
)


def building_labels(ids, ctx):
    rows = Building.objects.filter(pk__in=[i for i in ids if i is not None]).select_related('project')
    return {b.pk: f'{b.project.name} · {b.name}' for b in rows}


def client_labels(ids, ctx):
    rows = Client.objects.filter(pk__in=[i for i in ids if i is not None]).only('full_name')
    return {c.pk: c.full_name for c in rows}


def lead_option_labels(ids, ctx):
    rows = LeadOption.objects.filter(pk__in=[i for i in ids if i is not None])
    return {option.pk: option.label(ctx['lang']) for option in rows}


def identity_labels(values, ctx):
    return {v: v for v in values if v}


def application_status_choices(ctx):
    """Статусы заявок компании с её названиями и цветами, затем встроенные."""
    company_id = ctx.get('company_id')
    rows = ApplicationStatus.objects.filter(is_active=True).filter(
        Q(company_id=company_id) | Q(company__isnull=True)
    ).order_by('order', 'id')
    seen = {}
    for status in rows:
        # Статус компании важнее общесистемного с тем же кодом
        if status.code not in seen or status.company_id == company_id:
            seen[status.code] = (status.name, status.color, status.order)
    result = sorted(seen.items(), key=lambda item: item[1][2])
    choices = [(code, name, color) for code, (name, color, _) in result]
    known = {code for code, _, _ in choices}
    for code, label in Application.ApplicationStatusChoices.choices:
        if code not in known:
            choices.append((code, label, None))
    return choices


def by_user(key, title, field):
    return Dimension(key, title, field, labels=user_labels)


# --- заявки --------------------------------------------------------------------

LEADS = Dataset(
    key='leads', section='leads',
    title=tr('Заявки', 'Leads', 'Arizalar'),
    description=tr('Поступившие заявки: источники, статусы, менеджеры, конверсия',
                   'Incoming leads: sources, statuses, managers, conversion',
                   'Kelib tushgan arizalar: manbalar, holatlar, menejerlar, konversiya'),
    model=Application, resource='APPLICATION',
    base=lambda qs, ctx: qs.filter(is_deleted=False),
    date_fields=[DateField('created_at', CREATED, 'created_at')],
    owner='created_by', owner_title=MANAGER,
    project=lambda pk: Q(pk__in=Application.objects.filter(interested_projects=pk).values('pk')),
    link='/applications',
    measures=[
        Measure('count', tr('Заявок', 'Leads', 'Arizalar')),
        Measure('won', tr('Успешно закрыто', 'Won', 'Muvaffaqiyatli yopilgan'),
                parts={'value': Part(where=Q(status=Application.ApplicationStatusChoices.CLOSED_WON))}),
        Measure('lost', tr('Отказы и нецелевые', 'Rejected and junk', 'Rad etilgan va maqsadsiz'),
                parts={'value': Part(where=Q(status__in=[
                    Application.ApplicationStatusChoices.REJECTED,
                    Application.ApplicationStatusChoices.JUNK,
                    Application.ApplicationStatusChoices.CLOSED_LOST,
                ]))}),
        Measure('conversion', tr('Конверсия в сделку, %', 'Conversion to deal, %', 'Bitimga konversiya, %'),
                kind='percent', additive=False,
                parts={'won': Part(where=Q(status=Application.ApplicationStatusChoices.CLOSED_WON)), 'all': Part()},
                combine=lambda p: ratio(p['won'], p['all'])),
    ],
    dimensions=[
        Dimension('status', STATUS, 'status', choices=application_status_choices),
        Dimension('source', tr('Тип источника', 'Source type', 'Manba turi'), 'source',
                  choices=static_choices(SOURCE_TYPES, {'INTERNET': BLUE, 'SOCIAL_MEDIA': PURPLE,
                                                        'OFFICE': GOLD, 'CALL': GREEN})),
        Dimension('lead_source', tr('Источник', 'Source', 'Manba'), 'lead_source',
                  labels=model_labels(LeadSource)),
        Dimension('campaign', tr('Кампания (utm_campaign)', 'Campaign (utm_campaign)', 'Kampaniya (utm_campaign)'),
                  'utm_campaign', labels=identity_labels),
        by_user('manager', MANAGER, 'created_by'),
        Dimension('project', tr('Интересующий проект', 'Project of interest', 'Qiziqtirgan loyiha'),
                  'interested_projects', labels=model_labels(Project)),
        Dimension('rejection_reason', tr('Причина отказа', 'Rejection reason', 'Rad etish sababi'),
                  'rejection_reason', labels=model_labels(RejectionReason)),
        # Поля-меню заявки: качество лида, тип клиента, взнос, площадь…
        *(Dimension(key, title, key, labels=lead_option_labels) for key, title in LEAD_FIELD_TITLES.items()),
    ],
)


CLIENTS = Dataset(
    key='clients', section='leads',
    title=tr('Клиенты', 'Clients', 'Mijozlar'),
    description=tr('Новые клиенты и база клиентов', 'New clients and the client base',
                   'Yangi mijozlar va mijozlar bazasi'),
    model=Client, resource='CLIENT',
    date_fields=[DateField('created_at', CREATED, 'created_at')],
    owner='created_by', owner_title=MANAGER, link='/clients',
    measures=[Measure('count', tr('Клиентов', 'Clients', 'Mijozlar'))],
    dimensions=[
        Dimension('status', STATUS, 'status',
                  choices=static_choices(CLIENT_STATUS, {'ACTIVE': GREEN, 'INACTIVE': ORANGE, 'ARCHIVED': GREY})),
        by_user('manager', MANAGER, 'created_by'),
        Dimension('gender', tr('Пол', 'Gender', 'Jinsi'), 'gender', choices=static_choices(GENDER)),
    ],
)

# --- встречи ------------------------------------------------------------------

MEETINGS = Dataset(
    key='meetings', section='tasks',
    title=tr('Встречи', 'Meetings', 'Uchrashuvlar'),
    description=tr('Назначенные и проведённые встречи, доля состоявшихся',
                   'Planned and held meetings, share held',
                   "Rejalashtirilgan va o'tkazilgan uchrashuvlar, bo'lib o'tganlar ulushi"),
    model=Meeting, resource='MEETING',
    base=lambda qs, ctx: qs.filter(is_deleted=False),
    date_fields=[DateField('planned_date', tr('Дата встречи', 'Meeting date', 'Uchrashuv sanasi'), 'planned_date'),
                 DateField('created_at', CREATED, 'created_at')],
    owner='executor', owner_title=tr('Исполнитель', 'Executor', 'Ijrochi'),
    project=lambda pk: Q(interested_building__project=pk), link='/meetings',
    measures=[
        Measure('count', tr('Встреч', 'Meetings', 'Uchrashuvlar')),
        Measure('planned', MEETING_STATUS['NEW'], parts={'value': Part(where=Q(status='NEW'))}),
        Measure('held', MEETING_STATUS['COMPLETED'], parts={'value': Part(where=Q(status='COMPLETED'))}),
        Measure('not_held', MEETING_STATUS['CANCELLED'], parts={'value': Part(where=Q(status='CANCELLED'))}),
        Measure('overdue', tr('Просрочены (не отмечены)', 'Overdue (not marked)', "Muddati o'tgan (belgilanmagan)"),
                parts={'value': Part(where=lambda ctx: Q(status='NEW', planned_date__lt=ctx['now']))}),
        Measure('held_share', tr('Состоялось, %', 'Held, %', "Bo'lib o'tdi, %"), kind='percent', additive=False,
                parts={'held': Part(where=Q(status='COMPLETED')), 'all': Part()},
                combine=lambda p: ratio(p['held'], p['all'])),
    ],
    dimensions=[
        Dimension('status', STATUS, 'status',
                  choices=static_choices(MEETING_STATUS, {'NEW': BLUE, 'COMPLETED': GREEN, 'CANCELLED': RED})),
        by_user('executor', tr('Исполнитель', 'Executor', 'Ijrochi'), 'executor'),
        by_user('creator', tr('Кто назначил', 'Created by', 'Kim belgilagan'), 'creator'),
        Dimension('project', PROJECT, 'interested_building__project', labels=model_labels(Project)),
        Dimension('building', BUILDING, 'interested_building', labels=building_labels),
    ],
)

# --- задачи -------------------------------------------------------------------

TASK_CLOSED = (Task.TaskStatus.COMPLETED, Task.TaskStatus.CANCELLED)
TASK_COLORS = {'NEW': '#2196f3', 'IN_PROGRESS': GOLD, 'REVIEW': '#7e57c2', 'BLOCKED': '#ff7043',
               'COMPLETED': GREEN, 'CANCELLED': GREY}
TASK_PRIORITY_COLORS = {'LOW': GREY, 'NORMAL': BLUE, 'HIGH': ORANGE, 'URGENT': RED}

TASKS = Dataset(
    key='tasks', section='tasks',
    title=tr('Задачи', 'Tasks', 'Vazifalar'),
    description=tr('Открытые, просроченные и выполненные задачи по исполнителям',
                   'Open, overdue and completed tasks by assignee',
                   "Ijrochilar bo'yicha ochiq, muddati o'tgan va bajarilgan vazifalar"),
    model=Task, resource='TASK',
    date_fields=[DateField('created_at', CREATED, 'created_at'),
                 DateField('deadline', tr('Срок', 'Deadline', 'Muddat'), 'deadline'),
                 DateField('completed_at', tr('Дата выполнения', 'Completed', 'Bajarilgan sana'), 'completed_at')],
    owner='assignee', owner_title=tr('Исполнитель', 'Assignee', 'Ijrochi'), link='/tasks',
    measures=[
        Measure('count', tr('Задач', 'Tasks', 'Vazifalar')),
        Measure('open', tr('Открыто', 'Open', 'Ochiq'), parts={'value': Part(where=~Q(status__in=TASK_CLOSED))}),
        Measure('overdue', tr('Просрочено', 'Overdue', "Muddati o'tgan"),
                parts={'value': Part(where=lambda ctx: ~Q(status__in=TASK_CLOSED) & Q(deadline__lt=ctx['now']))}),
        Measure('completed', TASK_STATUS['COMPLETED'], parts={'value': Part(where=Q(status='COMPLETED'))}),
        Measure('completed_late', tr('Выполнено с опозданием', 'Completed late', 'Kechikib bajarilgan'),
                parts={'value': Part(where=Q(status='COMPLETED', completed_with_delay=True))}),
        Measure('on_time_share', tr('В срок, %', 'On time, %', "O'z vaqtida, %"), kind='percent', additive=False,
                parts={'late': Part(where=Q(status='COMPLETED', completed_with_delay=True)),
                       'done': Part(where=Q(status='COMPLETED'))},
                combine=lambda p: ratio(p['done'] - p['late'], p['done'])),
    ],
    dimensions=[
        Dimension('status', STATUS, 'status', choices=static_choices(TASK_STATUS, TASK_COLORS)),
        Dimension('priority', tr('Приоритет', 'Priority', 'Muhimlik'), 'priority',
                  choices=static_choices(TASK_PRIORITY, TASK_PRIORITY_COLORS)),
        by_user('assignee', tr('Исполнитель', 'Assignee', 'Ijrochi'), 'assignee'),
        by_user('creator', tr('Постановщик', 'Created by', 'Topshiriq bergan'), 'creator'),
    ],
)

# --- звонки -------------------------------------------------------------------

ANSWERED = Q(status=Call.Status.ANSWERED)

CALLS = Dataset(
    key='calls', section='calls',
    title=tr('Звонки', 'Calls', "Qo'ng'iroqlar"),
    description=tr('Входящие и исходящие, пропущенные, время разговоров, нагрузка по часам',
                   'Incoming and outgoing, missed, talk time, load by hour',
                   "Kiruvchi va chiquvchi, o'tkazib yuborilgan, suhbat vaqti, soatlar bo'yicha yuklama"),
    model=Call, resource='CALL',
    date_fields=[DateField('started_at', tr('Начало звонка', 'Call start', "Qo'ng'iroq boshlanishi"), 'started_at')],
    owner='user', owner_title=tr('Сотрудник', 'Employee', 'Xodim'), link='/calls',
    measures=[
        Measure('count', tr('Звонков', 'Calls', "Qo'ng'iroqlar")),
        Measure('incoming', CALL_DIRECTION['in'], parts={'value': Part(where=Q(direction='in'))}),
        Measure('outgoing', CALL_DIRECTION['out'], parts={'value': Part(where=Q(direction='out'))}),
        Measure('answered', tr('Состоялось', 'Answered', 'Javob berilgan'), parts={'value': Part(where=ANSWERED)}),
        Measure('missed_incoming', tr('Пропущенные входящие', 'Missed incoming', "O'tkazib yuborilgan kiruvchi"),
                parts={'value': Part(where=Q(direction='in') & ~ANSWERED)}),
        Measure('answer_share', tr('Дозвон, %', 'Answer rate, %', 'Javob ulushi, %'), kind='percent', additive=False,
                parts={'ok': Part(where=ANSWERED), 'all': Part()}, combine=lambda p: ratio(p['ok'], p['all'])),
        Measure('talk_minutes', tr('Минут разговора', 'Talk minutes', 'Suhbat daqiqalari'), kind='minutes',
                parts={'sec': Part('sum', 'talk_sec')}, combine=lambda p: p['sec'] / 60),
        Measure('avg_talk', tr('Средний разговор, с', 'Average talk, s', "O'rtacha suhbat, s"), kind='seconds',
                additive=False, parts={'value': Part('avg', 'talk_sec', where=ANSWERED)}),
        Measure('no_result', tr('Без результата', 'No outcome', 'Natijasiz'),
                parts={'value': Part(where=Q(result__isnull=True))}),
    ],
    dimensions=[
        by_user('employee', tr('Сотрудник', 'Employee', 'Xodim'), 'user'),
        Dimension('direction', tr('Направление', 'Direction', "Yo'nalish"), 'direction',
                  choices=static_choices(CALL_DIRECTION, {'in': BLUE, 'out': GOLD})),
        Dimension('status', STATUS, 'status',
                  choices=static_choices(CALL_STATUS, {'answered': GREEN, 'no_answer': RED, 'busy': ORANGE,
                                                       'failed': GREY, 'canceled': '#bdbdbd'})),
        Dimension('result', tr('Результат', 'Outcome', 'Natija'), 'result', labels=model_labels(CallResult)),
        Dimension('source', tr('Откуда звонок', 'Call source', "Qo'ng'iroq manbai"), 'source',
                  choices=static_choices(CALL_SOURCE)),
        Dimension('department', tr('Отдел', 'Department', "Bo'lim"), 'department', labels=model_labels(Department)),
    ],
)

# --- сделки -------------------------------------------------------------------

DEAL_COLORS = {'IN_PROGRESS': GOLD, 'CLOSED_WON': GREEN, 'CANCELLED': GREY, 'TERMINATED': RED}
AREA = tr('Площадь, м²', 'Area, m²', 'Maydon, m²')
PRICE_M2 = tr('Цена 1 м²', 'Price per m²', '1 m² narxi')


def _contracted(qs, ctx):
    # Та же дата контрактации, что в apps/deals/contracting.py
    return qs.filter(status__in=CONTRACTED_STATUSES).annotate(
        contracted_on=Coalesce('contract_date', TruncDate('closed_at'), TruncDate('created_at'),
                               output_field=ModelDateField()),
    )


def _deal_dimensions(prefix=''):
    return [
        by_user('manager', MANAGER, f'{prefix}created_by'),
        Dimension('project', PROJECT, f'{prefix}property__building__project', labels=model_labels(Project)),
        Dimension('building', BUILDING, f'{prefix}property__building', labels=building_labels),
        Dimension('property_type', tr('Тип объекта', 'Unit type', 'Obyekt turi'),
                  f'{prefix}property__property_type', choices=static_choices(PROPERTY_TYPE)),
        Dimension('payment_plan', tr('План оплаты', 'Payment plan', "To'lov rejasi"),
                  f'{prefix}payment_plan', labels=model_labels(PaymentType)),
    ]


CONTRACT_SUM = Part(money=('contract_price', 'currency', 'contracted_on'))

CONTRACTING = Dataset(
    key='contracting', section='sales',
    title=tr('Контрактация', 'Contracting', 'Kontraktatsiya'),
    description=tr('Заключённые договоры (сделки «В работе» и «Успешно закрыта») по дате договора',
                   'Signed contracts (deals in progress and closed won) by contract date',
                   "Tuzilgan shartnomalar (jarayondagi va muvaffaqiyatli yopilgan bitimlar) shartnoma sanasi bo'yicha"),
    model=Deal, resource='DEAL', base=_contracted,
    date_fields=[DateField('contracted_on', tr('Дата договора', 'Contract date', 'Shartnoma sanasi'),
                           'contracted_on', is_datetime=False)],
    owner='created_by', owner_title=MANAGER,
    project=lambda pk: Q(property__building__project=pk), link='/deals',
    measures=[
        Measure('count', tr('Договоров', 'Contracts', 'Shartnomalar')),
        Measure('amount', tr('Сумма договоров', 'Contract value', 'Shartnomalar summasi'), kind='money',
                parts={'value': CONTRACT_SUM}),
        Measure('area', AREA, kind='area', parts={'value': Part('sum', 'property__area')}),
        Measure('price_m2', PRICE_M2, kind='money', additive=False,
                parts={'money': CONTRACT_SUM, 'area': Part('sum', 'property__area')},
                combine=lambda p: ratio(p['money'], p['area'], 1)),
        Measure('avg_amount', tr('Средний договор', 'Average contract', "O'rtacha shartnoma"), kind='money',
                additive=False, parts={'money': CONTRACT_SUM, 'count': Part()},
                combine=lambda p: ratio(p['money'], p['count'], 1)),
    ],
    dimensions=_deal_dimensions() + [
        Dimension('status', STATUS, 'status',
                  choices=static_choices({k: DEAL_STATUS[k] for k in CONTRACTED_STATUSES}, DEAL_COLORS)),
    ],
)

DEALS = Dataset(
    key='deals', section='sales',
    title=tr('Сделки по статусам', 'Deals by status', "Holatlar bo'yicha bitimlar"),
    description=tr('Все сделки, включая отменённые и расторгнутые',
                   'All deals, including cancelled and terminated',
                   'Barcha bitimlar, bekor qilinganlari bilan'),
    model=Deal, resource='DEAL',
    date_fields=[DateField('created_at', CREATED, 'created_at'),
                 DateField('termination_date', tr('Дата расторжения', 'Termination date', 'Bekor qilish sanasi'),
                           'termination_date', is_datetime=False)],
    owner='created_by', owner_title=MANAGER,
    project=lambda pk: Q(property__building__project=pk), link='/deals',
    measures=[
        Measure('count', tr('Сделок', 'Deals', 'Bitimlar')),
        Measure('amount', tr('Сумма', 'Amount', 'Summa'), kind='money',
                parts={'value': Part(money=('contract_price', 'currency', 'created_at'))}),
    ],
    dimensions=[Dimension('status', STATUS, 'status', choices=static_choices(DEAL_STATUS, DEAL_COLORS))]
    + _deal_dimensions(),
)


BOOKINGS = Dataset(
    key='bookings', section='sales',
    title=tr('Брони', 'Bookings', 'Bronlar'),
    description=tr('Брони объектов: активные, оформленные в сделку, истёкшие',
                   'Unit bookings: active, converted, expired',
                   "Obyekt bronlari: faol, bitimga aylantirilgan, muddati o'tgan"),
    model=Booking, resource='BOOKING',
    date_fields=[DateField('created_at', CREATED, 'created_at')],
    owner='created_by', owner_title=MANAGER,
    project=lambda pk: Q(property__building__project=pk), link='/bookings',
    measures=[
        Measure('count', tr('Броней', 'Bookings', 'Bronlar')),
        Measure('amount', tr('Сумма по цене брони', 'Booking value', 'Bron summasi'), kind='money',
                parts={'value': Part(money=('price', 'currency', 'created_at'))}),
    ],
    dimensions=[
        Dimension('status', STATUS, 'status', choices=static_choices(BOOKING_STATUS, {
            'PENDING_QUEUE': GREY, 'ACTIVE': ORANGE, 'CONVERTED': GREEN, 'EXPIRED': '#bdbdbd', 'CANCELLED': RED})),
        by_user('manager', MANAGER, 'created_by'),
        Dimension('project', PROJECT, 'property__building__project', labels=model_labels(Project)),
    ],
)

# --- деньги -------------------------------------------------------------------

# На графиках денег — только статусы, по которым деньги ждут или получены
PAYMENT_STATUS = {key: ALL_PAYMENT_STATUS[key] for key in ('PENDING', 'PAID', 'OVERDUE')}
PAYMENT_COLORS = {'PENDING': BLUE, 'PAID': GREEN, 'OVERDUE': RED}
METHOD = PAYMENT_METHOD
BOOKING_FEE = Q(booking__isnull=False, deal__isnull=True)
PAYMENT_KIND = {
    'contract': tr('По договору', 'Contract payment', "Shartnoma bo'yicha"),
    'booking': tr('Взнос по брони', 'Booking fee', "Bron to'lovi"),
}


def payment_project(pk):
    return Q(deal__property__building__project=pk) | Q(deal__isnull=True, booking__property__building__project=pk)


def _payment_dimensions():
    return [
        Dimension('project', PROJECT, labels=model_labels(Project),
                  make=lambda ctx: Coalesce('deal__property__building__project', 'booking__property__building__project')),
        by_user('manager', tr('Ответственный', 'Responsible', "Mas'ul"), 'responsible_employee'),
        Dimension('method', tr('Вид оплаты', 'Payment method', "To'lov usuli"), 'method',
                  choices=static_choices(METHOD, {'CASH': '#66bb6a', 'CASHLESS': BLUE, 'TERMINAL': ORANGE,
                                                 'PAYME': '#26c6da', 'CLICK': '#7e57c2', 'TRANSFER': '#90a4ae'})),
        Dimension('payment_type', tr('Тип платежа', 'Payment type', "To'lov turi"), 'payment_type',
                  labels=model_labels(PaymentType)),
        Dimension('client', tr('Клиент', 'Client', 'Mijoz'), 'client', labels=client_labels),
    ]


RECEIPTS = Dataset(
    key='receipts', section='finance',
    title=tr('Поступления', 'Receipts', 'Tushumlar'),
    description=tr('Оплаченные платежи по дате оплаты; взносы по броням — отдельно',
                   'Paid payments by payment date; booking fees separately',
                   "To'lov sanasi bo'yicha to'langan to'lovlar; bron to'lovlari alohida"),
    model=Payment, resource='PAYMENT',
    base=lambda qs, ctx: qs.filter(RECEIVED),
    date_fields=[DateField('payment_date', tr('Дата оплаты', 'Payment date', "To'lov sanasi"),
                           'payment_date', is_datetime=False)],
    owner='responsible_employee', owner_title=tr('Ответственный', 'Responsible', "Mas'ul"),
    project=payment_project, link='/finances',
    measures=[
        Measure('amount', tr('Поступления по договорам', 'Contract receipts', "Shartnomalar bo'yicha tushum"),
                kind='money', parts={'value': Part(money=('amount', 'currency', 'payment_date'), where=~BOOKING_FEE)}),
        Measure('booking_fees', tr('Взносы по броням', 'Booking fees', "Bron to'lovlari"), kind='money',
                parts={'value': Part(money=('amount', 'currency', 'payment_date'), where=BOOKING_FEE)}),
        Measure('total', tr('Все поступления', 'All receipts', 'Barcha tushumlar'), kind='money',
                parts={'value': Part(money=('amount', 'currency', 'payment_date'))}),
        Measure('count', tr('Платежей', 'Payments', "To'lovlar")),
    ],
    dimensions=_payment_dimensions() + [
        Dimension('kind', tr('Вид поступления', 'Receipt kind', 'Tushum turi'),
                  make=lambda ctx: Case(When(BOOKING_FEE, then=Value('booking')), default=Value('contract'),
                                        output_field=CharField()),
                  choices=static_choices(PAYMENT_KIND, {'contract': GREEN, 'booking': ORANGE})),
    ],
)

AGING = {
    'current': tr('Не просрочено', 'Not overdue', "Muddati o'tmagan"),
    'd30': tr('1–30 дней', '1–30 days', '1–30 kun'),
    'd60': tr('31–60 дней', '31–60 days', '31–60 kun'),
    'd90': tr('61–90 дней', '61–90 days', '61–90 kun'),
    'd90p': tr('Больше 90 дней', 'Over 90 days', "90 kundan ko'p"),
}


def _aging(ctx):
    today = ctx['today']
    return Case(
        When(due_date__gte=today, then=Value('current')),
        When(due_date__gte=today - timedelta(days=30), then=Value('d30')),
        When(due_date__gte=today - timedelta(days=60), then=Value('d60')),
        When(due_date__gte=today - timedelta(days=90), then=Value('d90')),
        default=Value('d90p'), output_field=CharField(),
    )


def _schedule_base(qs, ctx):
    return qs.filter(status__in=['PENDING', 'PAID', 'OVERDUE']).exclude(
        deal__status__in=dead_deal_statuses()).exclude(
        deal__isnull=True, booking__status__in=dead_booking_statuses())


UNPAID = Q(status__in=['PENDING', 'OVERDUE'])
DUE_SUM = ('amount', 'currency', 'due_date')

SCHEDULE = Dataset(
    key='schedule', section='finance',
    title=tr('График платежей и долг', 'Payment schedule and debt', "To'lov jadvali va qarz"),
    description=tr('Платежи по сроку оплаты: сколько ждём, сколько оплачено, сколько просрочено',
                   'Payments by due date: expected, paid, overdue',
                   "To'lov muddati bo'yicha: kutilayotgan, to'langan, muddati o'tgan"),
    model=Payment, resource='PAYMENT', base=_schedule_base,
    date_fields=[DateField('due_date', tr('Срок оплаты', 'Due date', "To'lov muddati"), 'due_date', is_datetime=False)],
    owner='responsible_employee', owner_title=tr('Ответственный', 'Responsible', "Mas'ul"),
    project=payment_project, link='/finances', default_period='next_6m',
    before=lambda ctx: refresh_overdue_payments_throttled(),
    measures=[
        Measure('planned', tr('По графику', 'Scheduled', "Jadval bo'yicha"), kind='money',
                parts={'value': Part(money=DUE_SUM)}),
        Measure('paid', tr('Оплачено', 'Paid', "To'langan"), kind='money',
                parts={'value': Part(money=('amount', 'currency', 'payment_date'), where=Q(status='PAID'))}),
        Measure('remaining', tr('Осталось оплатить', 'Remaining', "To'lanishi qolgan"), kind='money',
                parts={'value': Part(money=DUE_SUM, where=UNPAID)}),
        Measure('overdue', tr('Просрочено', 'Overdue', "Muddati o'tgan"), kind='money',
                parts={'value': Part(money=DUE_SUM, where=Q(status='OVERDUE'))}),
        Measure('collected_share', tr('Собрано, %', 'Collected, %', "Yig'ilgan, %"), kind='percent', additive=False,
                parts={'paid': Part(money=('amount', 'currency', 'payment_date'), where=Q(status='PAID')),
                       'all': Part(money=DUE_SUM)},
                combine=lambda p: ratio(p['paid'], p['all'])),
        Measure('count', tr('Платежей', 'Payments', "To'lovlar")),
        Measure('overdue_count', tr('Просроченных платежей', 'Overdue payments', "Muddati o'tgan to'lovlar"),
                parts={'value': Part(where=Q(status='OVERDUE'))}),
        Measure('debtors', tr('Должников', 'Debtors', 'Qarzdorlar'),
                parts={'value': Part('count_distinct', 'client', where=Q(status='OVERDUE'))}),
    ],
    dimensions=[
        Dimension('status', STATUS, 'status', choices=static_choices(PAYMENT_STATUS, PAYMENT_COLORS)),
        Dimension('aging', tr('Срок просрочки', 'Days overdue', "Kechikish muddati"), make=_aging,
                  choices=static_choices(AGING, {'current': GREEN, 'd30': '#ffca28', 'd60': ORANGE,
                                                 'd90': '#ff7043', 'd90p': RED})),
    ] + _payment_dimensions(),
)

# --- объекты ------------------------------------------------------------------

# Те же цвета, что в шахматке дома
PROPERTY_COLORS = {'SELECTION': '#66bb6a', 'BOOKING': '#ffb74d', 'IN_DEAL': '#3d5166',
                   'SOLD': '#e57373', 'RESERVE': '#4fc3f7'}
SOLD_STATES = ('IN_DEAL', 'SOLD')
PRICE_VALUE = Part(money=('price', 'building__project__price_currency', None))

INVENTORY = Dataset(
    key='inventory', section='inventory',
    title=tr('Объекты и склад', 'Units and stock', 'Obyektlar va ombor'),
    description=tr('Квартиры и помещения сейчас: в продаже, в брони, проданы; стоимость по прайсу',
                   'Units right now: for sale, booked, sold; value at list price',
                   'Hozirgi obyektlar: sotuvda, bronda, sotilgan; narxnoma bo\'yicha qiymat'),
    model=Property, resource='PROPERTY', snapshot=True,
    project=lambda pk: Q(building__project=pk), link='/projects',
    measures=[
        Measure('count', tr('Объектов', 'Units', 'Obyektlar')),
        Measure('area', AREA, kind='area', parts={'value': Part('sum', 'area')}),
        Measure('value', tr('Стоимость по прайсу', 'Value at list price', "Narxnoma bo'yicha qiymat"), kind='money',
                parts={'value': PRICE_VALUE}),
        Measure('price_m2', tr('Цена 1 м² по прайсу', 'List price per m²', "Narxnoma bo'yicha 1 m²"), kind='money',
                additive=False, parts={'money': PRICE_VALUE, 'area': Part('sum', 'area')},
                combine=lambda p: ratio(p['money'], p['area'], 1)),
        Measure('sold_share', tr('Продано, % объектов', 'Sold, % of units', 'Sotilgan, % obyekt'), kind='percent',
                additive=False, parts={'sold': Part(where=Q(status__in=SOLD_STATES)), 'all': Part()},
                combine=lambda p: ratio(p['sold'], p['all'])),
    ],
    dimensions=[
        Dimension('status', STATUS, 'status', choices=static_choices(PROPERTY_STATUS, PROPERTY_COLORS)),
        Dimension('project', PROJECT, 'building__project', labels=model_labels(Project)),
        Dimension('building', BUILDING, 'building', labels=building_labels),
        Dimension('property_type', tr('Тип объекта', 'Unit type', 'Obyekt turi'), 'property_type',
                  choices=static_choices(PROPERTY_TYPE)),
        Dimension('floor', tr('Этаж', 'Floor', 'Qavat'), 'floor', kind='ordinal'),
        Dimension('finishing', tr('Отделка', 'Finishing', 'Pardozlash'), 'has_finishing',
                  choices=static_choices(FINISHING, {True: GOLD, False: GREY})),
    ],
)

DATASETS = [LEADS, CLIENTS, CONTRACTING, DEALS, BOOKINGS, RECEIPTS, SCHEDULE, INVENTORY, CALLS, MEETINGS, TASKS]
BY_KEY = {d.key: d for d in DATASETS}
