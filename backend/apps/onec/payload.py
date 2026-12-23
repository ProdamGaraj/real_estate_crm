"""
Договор в том виде, в каком его получает 1С.

Уходит только нужное для учёта: ФИО и ПИНФЛ/ИНН. Паспорт, телефон и адрес
клиента не передаются.
"""

import hashlib
import json
from decimal import Decimal

from apps.finances.models import PaymentType
from apps.finances.receipts import plan_lines

ACTIVE, TERMINATED, CANCELLED = 'ACTIVE', 'TERMINATED', 'CANCELLED'
DOWN_PAYMENT, MONTHLY, BALANCE, FULL = 'DOWN_PAYMENT', 'MONTHLY', 'BALANCE', 'FULL'


def _money(value):
    # Строкой: число с плавающей точкой теряет тийины
    return f'{Decimal(value):.2f}'


def _date(value):
    return value.isoformat() if value else None


def _schedule(deal, rows):
    lines = plan_lines(rows)
    plan = deal.payment_plan or (rows[0].payment_type if rows else None)
    kind = plan.plan_kind if plan else ''
    if len(lines) == 1:
        first = rest = FULL
    else:
        rest = BALANCE if kind == PaymentType.PlanKind.DEFERRED else MONTHLY
        # План без взноса: строк не больше, чем месяцев
        no_down = (kind == PaymentType.PlanKind.INSTALLMENT and not plan.down_payment_percent
                   and len(lines) <= plan.plan_months)
        first = rest if no_down else DOWN_PAYMENT
    return [
        {'due_date': _date(line.due_date), 'amount': _money(line.amount), 'kind': rest if index else first}
        for index, line in enumerate(lines)
    ]


def blockers(deal, rows):
    """Чего не хватает, чтобы передать договор."""
    problems = []
    if not deal.contract_number:
        problems.append('нет номера договора')
    if not deal.contract_date:
        problems.append('нет даты договора')
    if not deal.contract_price:
        problems.append('нет стоимости по договору')
    if not (deal.client.pinfl or deal.client.inn):
        problems.append('у клиента нет ПИНФЛ или ИНН')
    if deal.organization_id is None:
        problems.append('не указана организация')
    if not rows:
        problems.append('нет графика платежей')
    elif any(row.currency != deal.currency for row in rows):
        problems.append('в графике платежи в другой валюте')
    elif deal.contract_price and sum(row.amount for row in rows) != deal.contract_price:
        problems.append('график не сходится со стоимостью договора')
    return problems


def contract_payload(deal, rows):
    from apps.deals.models import Deal

    status = {
        Deal.DealStatus.TERMINATED: TERMINATED, Deal.DealStatus.CANCELLED: CANCELLED,
    }.get(deal.status, ACTIVE)
    unit = deal.property
    client = deal.client
    return {
        'id': str(deal.pk),
        'number': deal.contract_number,
        'date': _date(deal.contract_date),
        'status': status,
        'termination_date': _date(deal.termination_date),
        'amount': _money(deal.contract_price),
        'currency': deal.currency,
        'organization_inn': deal.organization.inn,
        # Договор перевели с другой организации: по этим данным 1С находит у
        # себя старый и связывает оба с одним ID
        'transferred_from': {
            'organization_inn': deal.previous_organization.inn,
            'contract_number': deal.previous_contract_number,
            'date': _date(deal.organization_changed_on),
        } if deal.previous_organization_id else None,
        'client': {
            'id': str(client.pk),
            'full_name': client.full_name,
            'pinfl': client.pinfl or None,
            'inn': client.inn or None,
        },
        'property': {
            'id': str(unit.pk),
            'project': unit.building.project.name,
            'building': unit.building.name,
            'number': unit.unit_number,
            'area': _money(unit.area) if unit.area is not None else None,
        },
        'schedule': _schedule(deal, rows),
    }


def payload_hash(payload):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()
