"""
Календарь платежей и задолженность — вкладки «Финансов» для бухгалтерии.

Список платежей отвечает на вопрос «что есть в графиках», а бухгалтерии
нужно другое: сколько и от кого ждём в каждый день месяца, что из этого
уже пришло и кто должен. Раньше это собирали фильтрами списка и
калькулятором.

* ``calendar/`` — месяц (или любой диапазон) по дням: план, оплачено,
  ожидается, просрочено, плюс итоги периода.
* ``calendar/payments/`` — платежи выбранного дня или периода с
  телефоном клиента, номером договора и объектом.
* ``debts/`` — должники: по договору сумма просроченных платежей, сколько
  дней длится просрочка, ответственный; выгрузка в Excel.

Все три считают одинаково: только действующие договоры (как витрины
«Финансов»), только строки, по которым деньги ждут или уже получены
(«К оплате», «Просрочен», «Оплачен»). Отменённые и возвращённые платежи
ни в план, ни в долг не входят.

Суммы в разных валютах не складываются как есть: всё приводится к валюте
сделок компании по курсу на дату платежа по графику, как в итогах под
списком. Валюты без курса перечисляются в ``missing_rates``.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

import pandas as pd
from django.db.models import OuterRef, Q, Subquery
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common import excel_ready
from apps.crm.models import ClientPhoneNumber
from apps.crm.phones import phone_search_variants
from apps.table_export import pick_lang
from permissions.backends import can_user_perform_action, get_filtered_queryset
from permissions.permissions import PaymentPermission

from .currency import Converter, company_base_currency, money, user_company
from .exports import DEBT_EXPORT
from .filters import payment_search_q
from .models import Payment
from .services import exclude_dead_deals, refresh_overdue_payments_throttled

PAID = Payment.PaymentStatus.PAID
PENDING = Payment.PaymentStatus.PENDING
OVERDUE = Payment.PaymentStatus.OVERDUE
CALENDAR_STATUSES = (PENDING, OVERDUE, PAID)

# Больше года за раз календарь не показывает: это уже отчёт, а не календарь
MAX_RANGE_DAYS = 400
# Список дня — для экрана, не для выгрузки
MAX_DAY_ROWS = 1000

STATUS_GROUPS = {
    'paid': (PAID,),
    'pending': (PENDING,),
    'overdue': (OVERDUE,),
    # «К оплате» на экране — всё, что ещё не пришло
    'unpaid': (PENDING, OVERDUE),
}


def _parse_date(value, name):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError({name: 'Дата в формате ГГГГ-ММ-ДД.'}) from None


def _int_param(request, name):
    value = request.query_params.get(name)
    if value in (None, ''):
        return None
    try:
        return int(value)
    except ValueError:
        raise ValidationError({name: 'Ожидается число.'}) from None


def _date_range(request):
    today = timezone.localdate()
    date_from = request.query_params.get('date_from')
    date_to = request.query_params.get('date_to')
    start = _parse_date(date_from, 'date_from') if date_from else today.replace(day=1)
    if date_to:
        end = _parse_date(date_to, 'date_to')
    else:
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        end = next_month - timedelta(days=1)
    if end < start:
        raise ValidationError({'date_to': 'Конец периода раньше начала.'})
    if (end - start).days > MAX_RANGE_DAYS:
        raise ValidationError({'date_to': f'Период не длиннее {MAX_RANGE_DAYS} дней.'})
    return start, end


def scoped_payments(request):
    """
    Платежи, которые пользователь видит, без мёртвых договоров, с фильтрами
    по проекту и ответственному.
    """
    visible = get_filtered_queryset(request.user, Payment.objects.all(), 'PAYMENT')
    # Просрочка актуализируется до подсчёта: иначе сумма «просрочено»
    # зависела бы от того, открывал ли кто-то сегодня список платежей
    refresh_overdue_payments_throttled(visible)
    queryset = exclude_dead_deals(visible).filter(status__in=CALENDAR_STATUSES)

    project = _int_param(request, 'project')
    if project is not None:
        queryset = queryset.filter(
            Q(deal__property__building__project_id=project)
            | Q(deal__isnull=True, booking__property__building__project_id=project)
        )
    # Один сотрудник или несколько через запятую — как отбор по людям в списке платежей
    managers = _int_list_param(request, 'manager')
    if managers:
        queryset = queryset.filter(responsible_employee_id__in=managers)
    return queryset


def _int_list_param(request, name):
    value = request.query_params.get(name) or ''
    try:
        return [int(part) for part in value.split(',') if part.strip()]
    except ValueError:
        raise ValidationError({name: 'Ожидаются числа через запятую.'}) from None


def _converter(request):
    company = user_company(request.user)
    return Converter(company_base_currency(company), company)


def _empty_bucket():
    return {
        'count': 0, 'total': Decimal(0),
        'paid': Decimal(0), 'paid_count': 0,
        'pending': Decimal(0), 'pending_count': 0,
        'overdue': Decimal(0), 'overdue_count': 0,
    }


def _add(bucket, status, amount):
    bucket['count'] += 1
    bucket['total'] += amount
    key = {PAID: 'paid', PENDING: 'pending', OVERDUE: 'overdue'}[status]
    bucket[key] += amount
    bucket[f'{key}_count'] += 1


def _money_bucket(bucket):
    return {
        key: (money(value) if isinstance(value, Decimal) else value)
        for key, value in bucket.items()
    }


class PaymentCalendarView(APIView):
    """
    GET /api/finances/calendar/?date_from=&date_to=&project=&manager=

    Без дат — текущий месяц. В ``days`` только дни, на которые что-то
    назначено. ``remaining`` в итогах — то, чего ещё ждут: «К оплате» и
    «Просрочен».
    """

    permission_classes = [IsAuthenticated, PaymentPermission]

    def get(self, request):
        start, end = _date_range(request)
        queryset = scoped_payments(request).filter(due_date__gte=start, due_date__lte=end)
        to_base = _converter(request)

        days = defaultdict(_empty_bucket)
        totals = _empty_bucket()
        rows = queryset.values_list('due_date', 'status', 'amount', 'currency')
        for due_date, status, amount, currency in rows:
            value = to_base(amount, currency, due_date)
            _add(days[due_date], status, value)
            _add(totals, status, value)

        summary = _money_bucket(totals)
        summary['remaining'] = money(totals['pending'] + totals['overdue'])
        summary['remaining_count'] = totals['pending_count'] + totals['overdue_count']

        # Подсветка: в какие дни есть платежи клиента или договора из поиска.
        # Календарь при этом показывает весь месяц — подсвечиваются совпадения
        highlight = (request.query_params.get('highlight') or '').strip()
        highlight_days = None
        if highlight:
            highlight_days = sorted({
                day.isoformat() for day in
                queryset.filter(payment_search_q(highlight)).values_list('due_date', flat=True)
            })
        return Response({
            'highlight_days': highlight_days,
            'date_from': start.isoformat(),
            'date_to': end.isoformat(),
            'currency': to_base.target,
            'days': [
                {'date': day.isoformat(), **_money_bucket(bucket)}
                for day, bucket in sorted(days.items())
            ],
            'totals': summary,
            'missing_rates': sorted(to_base.missing),
        })


def _primary_phone():
    return Subquery(
        ClientPhoneNumber.objects.filter(client=OuterRef('client_id'))
        .order_by('-is_primary', 'id').values('phone_number')[:1]
    )


PROPERTY_FIELDS = ('unit_number', 'building__name', 'building__project__name')


def _property_label(row, prefix):
    unit = row.get(f'{prefix}__unit_number')
    if unit is None:
        return None
    parts = [row.get(f'{prefix}__building__project__name'), row.get(f'{prefix}__building__name'), f'№{unit}']
    return ', '.join(str(part) for part in parts if part)


class CalendarPaymentsView(APIView):
    """
    GET /api/finances/calendar/payments/?date_from=&date_to=&status=&project=&manager=

    Платежи дня (или периода) для списка рядом с календарём. ``status`` —
    paid, pending, overdue или unpaid (к оплате и просроченные вместе).
    """

    permission_classes = [IsAuthenticated, PaymentPermission]

    def get(self, request):
        start, end = _date_range(request)
        queryset = scoped_payments(request).filter(due_date__gte=start, due_date__lte=end)
        search = (request.query_params.get('search') or '').strip()
        if search:
            queryset = queryset.filter(payment_search_q(search))
        group = request.query_params.get('status')
        if group:
            if group not in STATUS_GROUPS:
                raise ValidationError({'status': 'Ожидается paid, pending, overdue или unpaid.'})
            queryset = queryset.filter(status__in=STATUS_GROUPS[group])

        property_fields = [f'deal__property__{field}' for field in PROPERTY_FIELDS] + \
                          [f'booking__property__{field}' for field in PROPERTY_FIELDS]
        export = request.query_params.get('export') == 'excel'
        rows = queryset.annotate(client_phone=_primary_phone()).values(
            'id', 'due_date', 'payment_date', 'amount', 'currency', 'status', 'method',
            'payment_type__name', 'client_id', 'client__full_name', 'client_phone',
            'deal_id', 'deal__contract_number', 'booking_id',
            'responsible_employee__first_name', 'responsible_employee__last_name',
            'responsible_employee__username',
            *property_fields,
        ).order_by('due_date', 'client__full_name', 'id')
        # Выгрузка — весь период, экран — не больше MAX_DAY_ROWS строк
        rows = list(rows if export else rows[:MAX_DAY_ROWS + 1])
        truncated = not export and len(rows) > MAX_DAY_ROWS
        results = []
        for row in (rows if export else rows[:MAX_DAY_ROWS]):
            responsible = row['responsible_employee__username']
            if responsible is not None:
                responsible = (f"{row['responsible_employee__first_name'] or ''} "
                               f"{row['responsible_employee__last_name'] or ''}").strip() or responsible
            results.append({
                'id': row['id'],
                'due_date': row['due_date'].isoformat(),
                'payment_date': row['payment_date'].isoformat() if row['payment_date'] else None,
                'amount': str(money(row['amount'])),
                'currency': row['currency'],
                'status': row['status'],
                'method': row['method'],
                'payment_type': row['payment_type__name'],
                'client': {
                    'id': row['client_id'],
                    'full_name': row['client__full_name'],
                    'phone': row['client_phone'],
                },
                'deal': ({'id': row['deal_id'], 'contract_number': row['deal__contract_number']}
                         if row['deal_id'] else None),
                'booking_id': row['booking_id'],
                'property': _property_label(row, 'deal__property') or _property_label(row, 'booking__property'),
                'responsible': responsible,
            })
        if export:
            return self._excel(results, start, end)
        return Response({'results': results, 'truncated': truncated})

    @staticmethod
    def _excel(results, start, end):
        status_names = dict(Payment.PaymentStatus.choices)
        columns = ['Срок', 'Клиент', 'Телефон', 'Договор', 'Объект', 'Сумма', 'Валюта', 'Статус',
                   'Дата оплаты', 'Тип платежа', 'Ответственный']
        frame = pd.DataFrame([
            {
                'Срок': row['due_date'],
                'Клиент': row['client']['full_name'],
                'Телефон': row['client']['phone'],
                'Договор': ((row['deal']['contract_number'] or f"№{row['deal']['id']}") if row['deal']
                            else (f"Бронь №{row['booking_id']}" if row['booking_id'] else None)),
                'Объект': row['property'],
                'Сумма': Decimal(row['amount']),
                'Валюта': row['currency'],
                'Статус': status_names.get(row['status'], row['status']),
                'Дата оплаты': row['payment_date'],
                'Тип платежа': row['payment_type'],
                'Ответственный': row['responsible'],
            }
            for row in results
        ], columns=columns)
        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = (
            f'attachment; filename=payments_{start.isoformat()}_{end.isoformat()}.xlsx'
        )
        excel_ready(frame).to_excel(response, index=False)
        return response


DEBT_ORDERING = {
    'debt': lambda row: row['debt_in_base'],
    'days': lambda row: row['days_overdue'],
    'client': lambda row: (row['client']['full_name'] or '').lower(),
    'oldest_due_date': lambda row: row['oldest_due_date'],
}


def _decimal_param(request, name):
    value = (request.query_params.get(name) or '').strip().replace(' ', '').replace(',', '.')
    if not value:
        return None
    try:
        return Decimal(value)
    except ArithmeticError:
        raise ValidationError({name: 'Ожидается число.'}) from None


def _phone_q(value):
    """Клиенты с номером в любом написании: +998 90…, 90…, одни цифры."""
    condition = Q()
    for variant in phone_search_variants(value):
        condition |= Q(phone_number__icontains=variant)
    return Q(client_id__in=ClientPhoneNumber.objects.filter(condition).values('client_id'))


# Отборы по столбцам, которые считаются только после сведения платежей
# в договор: сумма долга, дни, самый ранний срок, число платежей.
# Параметр → (поле строки, как разобрать значение, сравнение)
DEBT_GROUP_FILTERS = {
    'debt_min': ('debt_in_base', _decimal_param, 'gte'),
    'debt_max': ('debt_in_base', _decimal_param, 'lte'),
    'days_min': ('days_overdue', _int_param, 'gte'),
    'days_max': ('days_overdue', _int_param, 'lte'),
    'since_after': ('oldest_due_date', None, 'gte'),
    'since_before': ('oldest_due_date', None, 'lte'),
    'count_min': ('count', _int_param, 'gte'),
    'count_max': ('count', _int_param, 'lte'),
}


def _debt_group_filters(request):
    checks = []
    for name, (field, parse, op) in DEBT_GROUP_FILTERS.items():
        if parse is None:
            raw = request.query_params.get(name)
            value = _parse_date(raw, name) if raw else None
        else:
            value = parse(request, name)
        if value is not None:
            checks.append((field, op, value))
    return checks


class DebtListView(APIView):
    """
    GET /api/finances/debts/?project=&manager=&search=&ordering=&export=…

    Должники по договорам: сумма просроченных платежей, их число, самый
    старый срок и сколько дней с него прошло. Взнос по брони без сделки —
    отдельная строка «бронь №…».

    Отбор есть по каждому столбцу таблицы: ``contract``, ``client``,
    ``phone`` (содержит), ``project``, ``building``, ``unit`` (объект),
    ``debt_min``/``debt_max`` (в валюте компании), ``days_min``/``days_max``,
    ``since_after``/``since_before`` (самый ранний срок), ``count_min``/
    ``count_max``, ``manager`` (ответственный).

    ``ordering`` — debt, days, client или oldest_due_date, с «-» для
    убывания; по умолчанию самые давние долги сверху (``-days``).
    ``export=columns`` / ``export=excel`` — окно выгрузки и файл с выбором
    столбцов, как у остальных списков (не «format»: этот параметр забирает
    DRF и отвечает 404).
    """

    permission_classes = [IsAuthenticated, PaymentPermission]

    def get(self, request):
        export = request.query_params.get('export')
        if export in ('columns', 'excel'):
            # Выгрузка — отдельное право, как у списка платежей: видеть долги
            # на экране и унести их файлом — не одно и то же
            if not can_user_perform_action(request.user, 'EXPORT', DEBT_EXPORT.resource):
                raise PermissionDenied('Нет права выгружать этот список в Excel.')
            if export == 'columns':
                return Response(DEBT_EXPORT.describe(pick_lang(request), request.user))

        queryset = scoped_payments(request).filter(status=OVERDUE)
        search = (request.query_params.get('search') or '').strip()
        if search:
            queryset = queryset.filter(
                Q(client__full_name__icontains=search)
                | Q(deal__contract_number__icontains=search)
                | _phone_q(search)
            )
        contract = (request.query_params.get('contract') or '').strip()
        if contract:
            queryset = queryset.filter(deal__contract_number__icontains=contract)
        client = (request.query_params.get('client') or '').strip()
        if client:
            queryset = queryset.filter(client__full_name__icontains=client)
        phone = (request.query_params.get('phone') or '').strip()
        if phone:
            queryset = queryset.filter(_phone_q(phone))
        building = _int_param(request, 'building')
        if building is not None:
            queryset = queryset.filter(
                Q(deal__property__building_id=building)
                | Q(deal__isnull=True, booking__property__building_id=building)
            )
        unit = (request.query_params.get('unit') or '').strip()
        if unit:
            queryset = queryset.filter(
                Q(deal__property__unit_number__icontains=unit)
                | Q(deal__isnull=True, booking__property__unit_number__icontains=unit)
            )
        group_checks = _debt_group_filters(request)

        property_fields = [f'deal__property__{field}' for field in PROPERTY_FIELDS] + \
                          [f'booking__property__{field}' for field in PROPERTY_FIELDS]
        rows = queryset.annotate(client_phone=_primary_phone()).values(
            'id', 'due_date', 'amount', 'currency',
            'client_id', 'client__full_name', 'client_phone',
            'deal_id', 'deal__contract_number', 'booking_id',
            'responsible_employee_id', 'responsible_employee__first_name',
            'responsible_employee__last_name', 'responsible_employee__username',
            *property_fields,
        )

        today = timezone.localdate()
        to_base = _converter(request)
        groups = {}
        for row in rows:
            key = ('deal', row['deal_id']) if row['deal_id'] else ('booking', row['booking_id'] or f"p{row['id']}")
            group = groups.get(key)
            if group is None:
                username = row['responsible_employee__username']
                responsible = None
                if username is not None:
                    responsible = (f"{row['responsible_employee__first_name'] or ''} "
                                   f"{row['responsible_employee__last_name'] or ''}").strip() or username
                group = groups[key] = {
                    'key': f'{key[0]}-{key[1]}',
                    'deal': ({'id': row['deal_id'], 'contract_number': row['deal__contract_number']}
                             if row['deal_id'] else None),
                    'booking_id': None if row['deal_id'] else row['booking_id'],
                    'client': {
                        'id': row['client_id'],
                        'full_name': row['client__full_name'],
                        'phone': row['client_phone'],
                    },
                    'property': (_property_label(row, 'deal__property')
                                 or _property_label(row, 'booking__property')),
                    'currency': row['currency'],
                    'debt': Decimal(0),
                    'debt_in_base': Decimal(0),
                    'count': 0,
                    'oldest_due_date': row['due_date'],
                    'responsible': responsible,
                    'responsible_id': row['responsible_employee_id'],
                }
            group['debt'] += row['amount'] or 0
            group['debt_in_base'] += to_base(row['amount'], row['currency'], row['due_date'])
            group['count'] += 1
            group['oldest_due_date'] = min(group['oldest_due_date'], row['due_date'])

        results = list(groups.values())
        for group in results:
            group['days_overdue'] = (today - group['oldest_due_date']).days
        for field, op, value in group_checks:
            if op == 'gte':
                results = [group for group in results if group[field] >= value]
            else:
                results = [group for group in results if group[field] <= value]

        ordering = request.query_params.get('ordering') or '-days'
        field = ordering.lstrip('-')
        if field not in DEBT_ORDERING:
            raise ValidationError({'ordering': f'Сортировка по: {", ".join(DEBT_ORDERING)}.'})
        results.sort(key=DEBT_ORDERING[field], reverse=ordering.startswith('-'))

        total = money(sum((group['debt_in_base'] for group in results), Decimal(0)))

        if export == 'excel':
            return DEBT_EXPORT.response(request, results)

        for group in results:
            group['debt'] = str(money(group['debt']))
            group['debt_in_base'] = money(group['debt_in_base'])
            group['oldest_due_date'] = group['oldest_due_date'].isoformat()
        return Response({
            'results': results,
            'count': len(results),
            'currency': to_base.target,
            'total': total,
            'missing_rates': sorted(to_base.missing),
            'as_of': today.isoformat(),
        })
