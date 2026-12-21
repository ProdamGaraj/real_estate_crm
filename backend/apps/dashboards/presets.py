"""
Встроенные доски по ролям и выбор досок по умолчанию.

Доски собраны из тех же виджетов, что сотрудник собирает сам, поэтому
любую из них можно потом поменять. Из доски убираются виджеты разделов,
к которым у сотрудника нет доступа: бухгалтер без права на звонки не
увидит пустых рамок «нет доступа».

«Панель руководителя» и «Операционный вид» повторяют по составу две
доски MemorCRM, которые понравились заказчику (портфель, склад, касса,
дебиторка; статусы объектов по домам, платежи по договорам, цена 1 м²).

Кому какая доска по умолчанию:

1. шаблоны компании, назначенные одной из ролей сотрудника
   (``DashboardTemplate``);
2. иначе — встроенные доски по коду и названию роли (``ROLE_RULES``);
3. иначе — по правам: кто видит сделки, тому «Обзор», кто только
   звонки — «Колл-центр», кто только платежи — «Финансы».
"""

from __future__ import annotations

from apps.table_export import tr

from .catalog import BY_KEY
from .config import clean_board, new_id
from .engine import dataset_available
from .lists import LIST_BY_KEY, list_available


def metric(dataset, measures, chart='kpi', group_by=None, split=None, w=3, h=1, title=None, **extra):
    return {
        'type': 'metric', 'dataset': dataset,
        'measures': measures if isinstance(measures, list) else [measures],
        'group_by': group_by, 'split': split, 'chart': chart,
        'size': {'w': w, 'h': h}, 'title': title or '', **extra,
    }


def listing(key, w=6, h=3, title=None, **extra):
    return {'type': 'list', 'list': key, 'size': {'w': w, 'h': h}, 'title': title or '', **extra}


T = tr  # короче в описаниях досок

PRESETS = {
    'overview': {
        'title': T('Обзор', 'Overview', 'Umumiy'),
        'description': T('Главные цифры дня и месяца: заявки, договоры, деньги, встречи',
                         'Key numbers of the day and month: leads, contracts, money, meetings',
                         "Kun va oyning asosiy raqamlari: arizalar, shartnomalar, pul, uchrashuvlar"),
        'period': 'month',
        'widgets': [
            metric('leads', 'count', period='today', title=T('Новые заявки сегодня', 'New leads today', 'Bugungi yangi arizalar')),
            metric('clients', 'count', period='today', title=T('Новые клиенты сегодня', 'New clients today', 'Bugungi yangi mijozlar')),
            metric('meetings', ['count', 'held'], period='today', title=T('Встречи сегодня', 'Meetings today', 'Bugungi uchrashuvlar')),
            metric('deals', 'count', period='all', where={'status': ['IN_PROGRESS']},
                   title=T('Сделки в работе', 'Deals in progress', 'Jarayondagi bitimlar')),
            metric('contracting', ['amount', 'count'], title=T('Контрактация за месяц', 'Contracting this month', 'Oy kontraktatsiyasi')),
            metric('receipts', 'amount', title=T('Поступления за месяц', 'Receipts this month', 'Oy tushumlari')),
            metric('schedule', ['overdue', 'debtors'], period='all', title=T('Просрочено', 'Overdue', "Muddati o'tgan")),
            metric('receipts', 'booking_fees', title=T('Взносы по броням за месяц', 'Booking fees this month', "Oy bron to'lovlari")),
            metric('leads', 'count', 'bar', group_by='day', period='last_30', w=8, h=3,
                   title=T('Заявки по дням', 'Leads by day', "Kunlar bo'yicha arizalar")),
            metric('leads', 'count', 'donut', group_by='lead_source', w=4, h=3,
                   title=T('Источники заявок', 'Lead sources', 'Ariza manbalari')),
            metric('contracting', ['amount'], 'hbar', group_by='manager', limit=5, w=6, h=3,
                   title=T('Лучшие менеджеры месяца', 'Top managers this month', 'Oyning eng yaxshi menejerlari')),
            listing('upcoming_meetings', w=6, h=3),
        ],
    },
    'executive': {
        'title': T('Панель руководителя', 'Executive panel', 'Rahbar paneli'),
        'description': T('Портфель, склад, касса и дебиторка; эффективность сбора; результаты продаж',
                         'Portfolio, stock, cash and receivables; collection rate; sales results',
                         "Portfel, ombor, kassa va debitorlik; yig'ish samaradorligi; sotuv natijalari"),
        'period': 'month',
        'widgets': [
            metric('inventory', ['value', 'count', 'area'], title=T('Общая стоимость портфеля', 'Total portfolio value', 'Portfelning umumiy qiymati')),
            metric('inventory', ['value', 'count', 'area'], where={'status': ['SELECTION']},
                   title=T('Склад в продаже', 'Stock for sale', 'Sotuvdagi ombor')),
            metric('schedule', ['paid', 'collected_share'], period='all',
                   title=T('Собрано по договорам', 'Collected on contracts', "Shartnomalar bo'yicha yig'ilgan")),
            metric('schedule', ['remaining', 'overdue'], period='all',
                   title=T('Дебиторская задолженность', 'Receivables', 'Debitorlik qarzi')),
            metric('schedule', 'planned', 'progress', group_by='status', period='all', w=8, h=3,
                   title=T('Денежный поток по договорам', 'Contract cash flow', "Shartnomalar bo'yicha pul oqimi")),
            metric('schedule', 'collected_share', 'gauge', period='all', w=4, h=3,
                   title=T('Эффективность сбора', 'Collection rate', "Yig'ish samaradorligi")),
            metric('inventory', 'count', 'tiles', group_by='status', w=12, h=2,
                   title=T('Объекты по статусам', 'Units by status', "Holatlar bo'yicha obyektlar")),
            metric('contracting', 'amount', 'bar', group_by='month', period='last_12m', w=6, h=3,
                   title=T('Контрактация по месяцам', 'Contracting by month', "Oylar bo'yicha kontraktatsiya")),
            metric('receipts', 'amount', 'line', group_by='month', period='last_12m', w=6, h=3,
                   title=T('Поступления по месяцам', 'Receipts by month', "Oylar bo'yicha tushumlar")),
            listing('plan_fact', w=6, h=3, options={'target': 'company'}),
            metric('contracting', ['count', 'amount', 'area', 'price_m2'], 'table', group_by='project', period='year',
                   w=6, h=3, title=T('Продажи по проектам за год', 'Sales by project this year', "Yil davomida loyihalar bo'yicha sotuvlar")),
            metric('inventory', 'count', 'table', group_by='building', split='status',
                   where={'status': ['SELECTION', 'BOOKING', 'RESERVE']}, w=12, h=3,
                   title=T('Непроданные объекты по домам', 'Unsold units by building', "Uylar bo'yicha sotilmagan obyektlar")),
        ],
    },
    'operations': {
        'title': T('Операционный вид', 'Operations view', "Operatsion ko'rinish"),
        'description': T('Статусы объектов по домам, платежи по договорам, цена 1 м², последние договоры',
                         'Unit statuses by building, contract payments, price per m², latest contracts',
                         "Uylar bo'yicha obyekt holatlari, shartnoma to'lovlari, 1 m² narxi, so'nggi shartnomalar"),
        'period': 'month',
        'widgets': [
            metric('inventory', 'count', 'tiles', group_by='status', w=12, h=2,
                   title=T('Объекты по статусам', 'Units by status', "Holatlar bo'yicha obyektlar")),
            metric('inventory', 'count', 'hbar', group_by='building', split='status', w=8, h=4,
                   title=T('Статус по домам', 'Status by building', "Uylar bo'yicha holat")),
            metric('inventory', 'value', 'donut', group_by='status', w=4, h=4,
                   title=T('Стоимость портфеля по статусам', 'Portfolio value by status', "Holatlar bo'yicha portfel qiymati")),
            metric('schedule', 'planned', 'tiles', group_by='status', period='all', w=12, h=2,
                   title=T('Статус платежей по договорам', 'Contract payment status', "Shartnoma to'lovlari holati")),
            metric('contracting', 'price_m2', period='all', w=4,
                   title=T('Цена 1 м² — проданные', 'Price per m² — sold', '1 m² narxi — sotilgan')),
            metric('inventory', 'price_m2', where={'status': ['SELECTION']}, w=4,
                   title=T('Цена 1 м² — в продаже', 'Price per m² — for sale', '1 m² narxi — sotuvda')),
            metric('inventory', 'price_m2', w=4,
                   title=T('Цена 1 м² — средняя по прайсу', 'Price per m² — list average', "1 m² narxi — narxnoma o'rtachasi")),
            metric('inventory', 'count', 'bar', group_by='floor', where={'status': ['SELECTION']}, w=6, h=3,
                   title=T('В продаже по этажам', 'For sale by floor', "Qavatlar bo'yicha sotuvda")),
            metric('inventory', 'count', 'donut', group_by='building', where={'status': ['SELECTION']}, w=6, h=3,
                   title=T('В продаже по домам', 'For sale by building', "Uylar bo'yicha sotuvda")),
            listing('recent_deals', w=12, h=4, limit=10),
        ],
    },
    'sales_head': {
        'title': T('Руководитель продаж', 'Head of sales', "Sotuv bo'limi rahbari"),
        'description': T('Воронка заявок, работа менеджеров, встречи, план-факт',
                         'Lead funnel, manager performance, meetings, plan vs actual',
                         'Arizalar voronkasi, menejerlar ishi, uchrashuvlar, reja va fakt'),
        'period': 'month',
        'widgets': [
            metric('leads', 'count', title=T('Заявок за месяц', 'Leads this month', 'Oy arizalari')),
            metric('leads', 'conversion', title=T('Конверсия в сделку', 'Conversion to deal', 'Bitimga konversiya')),
            metric('meetings', ['held', 'held_share'], title=T('Встреч состоялось', 'Meetings held', "O'tkazilgan uchrashuvlar")),
            metric('contracting', ['amount', 'count'], title=T('Контрактация', 'Contracting', 'Kontraktatsiya')),
            metric('leads', 'count', 'bar', group_by='day', split='source', period='last_30', w=8, h=3,
                   title=T('Заявки по дням и источникам', 'Leads by day and source', "Kunlar va manbalar bo'yicha arizalar")),
            metric('leads', 'count', 'hbar', group_by='status', w=4, h=3,
                   title=T('Воронка заявок', 'Lead funnel', 'Arizalar voronkasi')),
            metric('leads', 'count', 'hbar', group_by='manager', split='status', w=6, h=3,
                   title=T('Заявки менеджеров по статусам', 'Leads per manager by status', "Menejerlar arizalari holatlar bo'yicha")),
            metric('contracting', ['count', 'amount', 'area'], 'table', group_by='manager', w=6, h=3,
                   title=T('Контрактация по менеджерам', 'Contracting by manager', "Menejerlar bo'yicha kontraktatsiya")),
            metric('meetings', ['held', 'not_held', 'overdue'], 'bar', group_by='executor', w=6, h=3,
                   title=T('Встречи по менеджерам', 'Meetings by manager', "Menejerlar bo'yicha uchrashuvlar")),
            listing('plan_fact', w=6, h=3, options={'target': 'company'}),
            metric('tasks', 'overdue', 'hbar', group_by='assignee', period='all', w=6, h=3,
                   title=T('Просроченные задачи', 'Overdue tasks', "Muddati o'tgan vazifalar")),
            metric('calls', ['count', 'answered', 'missed_incoming'], 'bar', group_by='employee', w=6, h=3,
                   title=T('Звонки по сотрудникам', 'Calls by employee', "Xodimlar bo'yicha qo'ng'iroqlar")),
        ],
    },
    'manager': {
        'title': T('Менеджер', 'Manager', 'Menejer'),
        'description': T('Мои заявки, задачи, встречи и личный план',
                         'My leads, tasks, meetings and personal plan',
                         'Mening arizalarim, vazifalarim, uchrashuvlarim va shaxsiy rejam'),
        'period': 'month',
        'widgets': [
            metric('leads', 'count', mine=True, title=T('Мои заявки за месяц', 'My leads this month', 'Oy davomida arizalarim')),
            metric('meetings', ['count', 'held'], period='today', mine=True,
                   title=T('Мои встречи сегодня', 'My meetings today', 'Bugungi uchrashuvlarim')),
            metric('tasks', ['open', 'overdue'], period='all', mine=True,
                   title=T('Мои открытые задачи', 'My open tasks', 'Ochiq vazifalarim')),
            metric('contracting', ['amount', 'count'], mine=True,
                   title=T('Моя контрактация', 'My contracting', 'Mening kontraktatsiyam')),
            listing('plan_fact', w=6, h=3, options={'target': 'me'}),
            listing('open_tasks', w=6, h=3, mine=True),
            listing('upcoming_meetings', w=6, h=3, mine=True),
            metric('leads', 'count', 'donut', group_by='status', mine=True, w=6, h=3,
                   title=T('Мои заявки по статусам', 'My leads by status', "Holatlar bo'yicha arizalarim")),
            metric('calls', ['count', 'answered'], 'bar', group_by='day', period='last_7', mine=True, w=6, h=3,
                   title=T('Мои звонки за неделю', 'My calls this week', "Haftalik qo'ng'iroqlarim")),
            listing('recent_leads', w=6, h=3, mine=True),
        ],
    },
    'finance': {
        'title': T('Финансы', 'Finance', 'Moliya'),
        'description': T('Поступления, ожидаемые платежи, просрочка и должники',
                         'Receipts, expected payments, overdue and debtors',
                         "Tushumlar, kutilayotgan to'lovlar, kechikish va qarzdorlar"),
        'period': 'month',
        'widgets': [
            metric('receipts', 'amount', period='today', title=T('Поступило сегодня', 'Received today', 'Bugun tushdi')),
            metric('receipts', ['amount', 'count'], title=T('Поступления за месяц', 'Receipts this month', 'Oy tushumlari')),
            metric('schedule', ['overdue', 'debtors'], period='all', title=T('Просрочено', 'Overdue', "Muddati o'tgan")),
            metric('receipts', 'booking_fees', title=T('Взносы по броням', 'Booking fees', "Bron to'lovlari")),
            metric('receipts', 'amount', 'bar', group_by='day', split='method', w=8, h=3,
                   title=T('Поступления по дням', 'Receipts by day', "Kunlar bo'yicha tushumlar")),
            metric('receipts', 'amount', 'donut', group_by='project', w=4, h=3,
                   title=T('Поступления по проектам', 'Receipts by project', "Loyihalar bo'yicha tushumlar")),
            metric('schedule', ['planned', 'paid'], 'bar', group_by='month', period='next_6m', w=6, h=3, stacked=False,
                   title=T('Ожидаемые платежи по месяцам', 'Expected payments by month', "Oylar bo'yicha kutilayotgan to'lovlar")),
            metric('schedule', 'overdue', 'bar', group_by='aging', period='all', where={'status': ['OVERDUE']}, w=6, h=3,
                   title=T('Просрочка по срокам', 'Overdue by age', "Muddat bo'yicha kechikish")),
            metric('schedule', 'overdue', 'hbar', group_by='project', period='all', where={'status': ['OVERDUE']}, w=6, h=3,
                   title=T('Просрочка по проектам', 'Overdue by project', "Loyihalar bo'yicha kechikish")),
            listing('debtors', w=6, h=3),
        ],
    },
    'call_center': {
        'title': T('Колл-центр', 'Call center', 'Call-markaz'),
        'description': T('Звонки за день, пропущенные, нагрузка по часам, мои заявки и задачи',
                         'Calls today, missed calls, load by hour, my leads and tasks',
                         "Bugungi qo'ng'iroqlar, o'tkazib yuborilganlar, soatlar bo'yicha yuklama, arizalar va vazifalar"),
        'period': 'today',
        'widgets': [
            metric('calls', ['count', 'talk_minutes'], mine=True, title=T('Мои звонки', 'My calls', "Mening qo'ng'iroqlarim")),
            metric('calls', 'answer_share', title=T('Дозвон', 'Answer rate', 'Javob ulushi')),
            metric('calls', 'missed_incoming', title=T('Пропущенные входящие', 'Missed incoming', "O'tkazib yuborilgan kiruvchi")),
            metric('leads', 'count', mine=True, title=T('Мои заявки', 'My leads', 'Mening arizalarim')),
            metric('calls', 'count', 'bar', group_by='hour', split='direction', period='last_7', w=8, h=3,
                   title=T('Нагрузка по часам за неделю', 'Load by hour this week', "Haftalik soatlar bo'yicha yuklama")),
            metric('calls', 'count', 'donut', group_by='status', w=4, h=3,
                   title=T('Звонки по итогам', 'Calls by outcome', "Natijalar bo'yicha qo'ng'iroqlar")),
            listing('missed_calls', w=6, h=3, options={'only_unanswered': True}),
            metric('calls', ['count', 'answered', 'missed_incoming'], 'hbar', group_by='employee', period='last_7',
                   w=6, h=3, stacked=False, title=T('Звонки по сотрудникам за неделю', 'Calls by employee this week', "Haftalik xodimlar bo'yicha qo'ng'iroqlar")),
            listing('open_tasks', w=6, h=3, mine=True),
            metric('calls', 'count', 'donut', group_by='result', period='last_7', w=6, h=3,
                   title=T('Результаты звонков за неделю', 'Call outcomes this week', "Haftalik qo'ng'iroq natijalari")),
        ],
    },
}

# Код или название роли → встроенные доски. Порядок важен: «Руководитель
# отдела» проверяется раньше «Руководителя», DEPARTMENT_MANAGER — раньше MANAGER
ROLE_RULES = [
    (('department_manager', 'руководитель отдела', 'роп', 'head of sales', "bo'lim rahbari"), ['sales_head', 'overview']),
    (('system_admin', 'company_admin', 'administrator', 'администратор', 'директор', 'director',
      'руководитель', 'rukovoditel', 'rahbar', 'owner', 'владелец'), ['executive', 'operations', 'sales_head']),
    # Не «колл»: так начинается и «Коллектор»
    (('operator', 'оператор', 'колл-центр', 'колл центр', 'call'), ['call_center']),
    (('collector', 'коллектор', 'бухгалтер', 'accountant', 'финанс', 'finance', 'кассир', 'cashier',
      'moliya', 'buxgalter'), ['finance']),
    (('manager', 'менеджер', 'menejer', 'продаж', 'sales'), ['manager']),
    (('viewer', 'наблюдатель'), ['overview']),
]


def preset_keys_for_roles(roles) -> list[str]:
    keys = []
    for role in roles:
        haystack = f'{role.code} {role.name}'.lower()
        for words, presets in ROLE_RULES:
            if any(word in haystack for word in words):
                keys.extend(k for k in presets if k not in keys)
                break
    return keys


def widget_available(user, widget) -> bool:
    if widget.get('type') == 'list':
        item = LIST_BY_KEY.get(widget.get('list'))
        return bool(item) and list_available(user, item)
    dataset = BY_KEY.get(widget.get('dataset'))
    return bool(dataset) and dataset_available(user, dataset)


def preset_board(key: str, user, lang: str | None = None):
    """Встроенная доска для сотрудника: только доступные ему виджеты, новые id."""
    preset = PRESETS[key]
    widgets = [dict(w, id=new_id()) for w in preset['widgets'] if widget_available(user, w)]
    return clean_board({
        'id': new_id('b'), 'title': preset['title'], 'preset': key,
        'period': preset.get('period', 'month'), 'widgets': widgets,
    })


def board_for_user(board: dict, user):
    """Доска шаблона компании — тоже без недоступных сотруднику виджетов."""
    copy = dict(board, id=new_id('b'))
    copy['widgets'] = [dict(w, id=new_id()) for w in board.get('widgets', []) if widget_available(user, w)]
    return clean_board(copy)


def user_roles(user):
    profile = getattr(user, 'profile', None)
    if profile is None:
        return []
    return list(profile._get_applicable_roles())


def is_admin(user):
    profile = getattr(user, 'profile', None)
    return user.is_superuser or bool(profile and profile.is_system_admin)


def default_boards(user) -> list[dict]:
    from .models import DashboardTemplate

    roles = user_roles(user)
    profile = getattr(user, 'profile', None)
    company_id = getattr(profile, 'company_id', None)
    if roles:
        templates = (DashboardTemplate.objects.filter(roles__in=roles)
                     .filter(company_id=company_id) if company_id else
                     DashboardTemplate.objects.filter(roles__in=roles, company__isnull=True))
        boards = [board_for_user(t.board, user) for t in templates.distinct().order_by('order', 'name')]
        boards = [b for b in boards if b and b['widgets']]
        if boards:
            return boards[:6]

    keys = ['executive', 'operations', 'overview'] if is_admin(user) else preset_keys_for_roles(roles)
    if not keys:
        from .engine import can_view
        if can_view(user, 'DEAL'):
            keys = ['overview']
        elif can_view(user, 'CALL'):
            keys = ['call_center']
        elif can_view(user, 'PAYMENT'):
            keys = ['finance']
        else:
            keys = ['overview']
    boards = [preset_board(k, user) for k in keys[:4]]
    boards = [b for b in boards if b['widgets']]
    if not boards:
        boards = [preset_board('overview', user)]
    return boards
