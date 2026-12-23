"""
Раскладка фактических поступлений по графику платежей.

График отвечает на вопрос «сколько и когда ждём», поступления — «сколько и
когда пришло». Клиент платит не по строкам: вносит часть суммы, закрывает
одним платежом два месяца. Поступления закрывают график по порядку сроков,
начиная с самого раннего.

Частичная оплата **делит строку** на оплаченную часть и остаток. Так отчёты,
календарь, просрочка и выгрузки остаются верными без переделки: они считают
строки «Оплачен» и «К оплате», и каждая часть попадает в свою. Части одной
строки связаны меткой ``plan_line``, и наружу (в 1С) график отдаётся
собранным обратно — функция ``plan_lines``.

Пересчёт каждый раз идёт с начала по всем поступлениям сделки, поэтому
исправленный, удалённый или пришедший задним числом документ не требует
отдельной обработки.
"""

import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.db import transaction

from .models import Payment, PaymentLog, Receipt
from .services import (
    dead_deal_statuses, log_full_payment, release_property_if_settled, resolve_unpaid_status,
)

Status = Payment.PaymentStatus
# Статусы, за которыми стоят реальные деньги
SETTLED = (Status.PAID, Status.TO_BE_RETURNED, Status.RETURNED)
TRANSFER = Payment.PaymentMethod.TRANSFER
ZERO = Decimal(0)
# Выписку в 1С проводят на несколько дней позже, чем менеджер отметил оплату
POSTING_DELAY = timedelta(days=7)


@dataclass
class PlanLine:
    """Строка графика до деления на части."""

    rows: list = field(default_factory=list)

    @property
    def due_date(self):
        return self.rows[0].due_date

    @property
    def amount(self):
        return sum((row.amount for row in self.rows), ZERO)


@dataclass
class ApplyResult:
    changed: bool = False
    # Почему поступления не разложены; пусто — разложены
    skipped: str = ''
    # Деньги сверх графика
    overpaid: Decimal = ZERO


def plan_lines(rows):
    """
    Собирает части обратно в строки графика, по порядку сроков.

    Части сливаются, только пока у них общий срок: остаток частично
    оплаченной строки могли перенести, и тогда это уже отдельная строка.
    """
    lines = OrderedDict()
    for row in sorted(rows, key=lambda item: (item.due_date, item.pk)):
        key = (row.plan_line, row.due_date) if row.plan_line else row.pk
        lines.setdefault(key, PlanLine()).rows.append(row)
    return list(lines.values())


def printed_schedule(rows):
    """
    График для договора: строки целиком, без деления по поступлениям.

    Возвращает платежи с полной суммой строки **только в памяти** —
    сохранять их нельзя.
    """
    result = []
    for line in plan_lines(rows):
        row = line.rows[0]
        if len(line.rows) > 1:
            unpaid = next((part for part in line.rows if part.status not in SETTLED), None)
            # Строка оплачена, только когда оплачены все её части
            row = unpaid or line.rows[-1]
            row.amount = line.amount
        result.append(row)
    return result


def missing_in_onec(marks, incomes):
    """
    Почему ручные отметки нельзя заменить поступлениями; пусто — можно.

    Сравнения общих сумм мало: первый взнос 12 млн отмечен в CRM, а в 1С
    лежит на другом договоре и ещё не пришёл. Следующая оплата больше него,
    и взнос пропал бы из «Оплачено». Поэтому к дате каждой отметки из 1С
    должно прийти не меньше, чем отмечено. Перенос несёт деньги, полученные
    раньше, — его дата не важна.
    """
    marked = sum((row.amount for row in marks), ZERO)
    income = sum((r.amount for r in incomes), ZERO)
    if marked > income:
        return f'Вручную отмечено оплаченным {marked}, а из 1С пришло {income}.'
    if marked == income:
        return ''
    for day in sorted({row.payment_date for row in marks if row.payment_date}):
        expected = sum((row.amount for row in marks if row.payment_date and row.payment_date <= day), ZERO)
        arrived = sum((r.amount for r in incomes
                       if r.method == TRANSFER or r.date <= day + POSTING_DELAY), ZERO)
        if expected > arrived:
            return f'К {day:%d.%m.%Y} вручную отмечено оплаченным {expected}, а из 1С за это время пришло {arrived}.'
    return ''


def _drop_internal_transfers(receipts):
    """
    Убирает переносы, которые начались и закончились в одной сделке.

    Договор перевели на другую организацию: в 1С аванс снят со старого
    договора и зачислен на новый, а сделка в CRM та же. Для неё ничего не
    изменилось, и оплаты должны остаться с исходными датами. Суммы меняются
    только в памяти.
    """
    totals = {}
    for receipt in receipts:
        if receipt.method == TRANSFER and receipt.transfer_id:
            totals.setdefault(receipt.transfer_id, {}).setdefault(receipt.kind, []).append(receipt)
    for sides in totals.values():
        if len(sides) < 2:
            continue
        internal = min(sum(r.amount for r in side) for side in sides.values())
        for side in sides.values():
            left = internal
            for receipt in side:
                taken = min(left, receipt.amount)
                receipt.amount -= taken
                left -= taken
    return [receipt for receipt in receipts if receipt.amount > 0]


def _refund_from_latest(receipts):
    """
    Сколько от каждого поступления ушло: ``{id: (перенесено, возвращено)}``.

    Снимается с последних поступлений; переносы на другой договор — первыми.
    """
    refunds = [r for r in receipts if r.kind == Receipt.Kind.REFUND]
    moved = sum((r.amount for r in refunds if r.method == TRANSFER), ZERO)
    returned = sum((r.amount for r in refunds), ZERO) - moved
    incomes = [r for r in receipts if r.kind == Receipt.Kind.INCOME]
    gone = {}
    for receipt in reversed(incomes):
        to_deal = min(moved, receipt.amount)
        to_client = min(returned, receipt.amount - to_deal)
        gone[receipt.pk] = (to_deal, to_client)
        moved -= to_deal
        returned -= to_client
    return incomes, gone


def _money_queue(receipts, dead):
    """Очередь ``[поступление, сумма, статус, перенесено]`` в порядке прихода денег."""
    incomes, gone = _refund_from_latest(receipts)
    queue = []
    for receipt in incomes:
        moved, back = gone[receipt.pk]
        kept = receipt.amount - moved - back
        if kept > 0:
            queue.append([receipt, kept, Status.TO_BE_RETURNED if dead else Status.PAID, False])
        # По действующему договору возвращённое снова становится долгом,
        # по расторгнутому — историей: деньги были и отданы
        if dead and back > 0:
            queue.append([receipt, back, Status.RETURNED, False])
        if dead and moved > 0:
            queue.append([receipt, moved, Status.RETURNED, True])
    return queue


def _split(line, queue, dead):
    """Части строки: ``(сумма, поступление, статус, перенесено)``; очередь денег расходуется."""
    parts = []
    left = line.amount
    while left > 0 and queue:
        receipt, available, status, moved = queue[0]
        taken = min(left, available)
        parts.append((taken, receipt, status, moved))
        left -= taken
        queue[0][1] -= taken
        if queue[0][1] <= 0:
            queue.pop(0)
    if left > 0 or not parts:
        status = Status.CANCELLED if dead else resolve_unpaid_status(line.due_date)
        parts.append((left, None, status, False))
    return parts


def _write(line, parts):
    """Приводит строки базы к частям. Возвращает изменённые оплаченные строки или None."""
    if len(parts) > 1 and any(row.plan_line is None for row in line.rows):
        mark = next((row.plan_line for row in line.rows if row.plan_line), None) or uuid.uuid4()
    else:
        mark = line.rows[0].plan_line
    rows = sorted(line.rows, key=lambda item: item.pk)
    sample = rows[0]
    planned_method = sample.method if sample.method != TRANSFER else Payment.PaymentMethod.CASHLESS
    changed = False
    logs = []
    for index, (amount, receipt, status, moved) in enumerate(parts):
        is_new = index >= len(rows)
        if is_new:
            row = Payment.objects.get(pk=sample.pk)
            row.pk = None
            row._state.adding = True
            row.entered_amount, row.entered_currency, row.entered_rate = None, '', None
        else:
            row = rows[index]
        values = {
            'amount': amount, 'status': status, 'plan_line': mark,
            'receipt_id': receipt.pk if receipt else None,
            'payment_date': receipt.date if receipt else None,
            'is_transferred': moved,
        }
        if receipt:
            values['method'] = receipt.method
        elif is_new or row.method == TRANSFER:
            values['method'] = planned_method
        if not is_new and row.amount != amount:
            # Введённая сумма относилась к строке целиком
            values.update(entered_amount=None, entered_currency='', entered_rate=None)
        fields = [name for name, value in values.items() if getattr(row, name) != value]
        if not fields and not is_new:
            continue
        for name, value in values.items():
            setattr(row, name, value)
        row.save()
        changed = True
        if receipt:
            document = receipt.document_number or receipt.external_id
            logs.append(PaymentLog(payment=row, action=(
                f"{'Перенесён на другой договор' if moved else row.get_status_display()}: {amount} {row.currency}, поступление {document} "
                f'от {receipt.date} (1С).')))
        elif 'receipt_id' in fields or 'payment_date' in fields:
            logs.append(PaymentLog(payment=row, action='Оплата снята: поступления в 1С на эту сумму нет.'))
    for row in rows[len(parts):]:
        row.delete()
        changed = True
    PaymentLog.objects.bulk_create(logs)
    return changed


@transaction.atomic
def apply_receipts(deal, user=None):
    """
    Приводит график сделки к её поступлениям.

    Сделку без поступлений не трогает: оплаты по ней отмечены вручную.
    Не трогает и ту, где отмеченного вручную в 1С нет (``missing_in_onec``), —
    значит, история там неполная, и пересчёт стёр бы настоящие оплаты.
    Такие сделки показывает сверка.
    """
    from apps.deals.models import Deal, DealLog

    deal = Deal.objects.select_for_update().get(pk=deal.pk)
    receipts = list(deal.receipts.filter(is_cancelled=False).order_by('date', 'id'))
    rows = list(deal.payments.all())
    if not receipts and not any(row.receipt_id for row in rows):
        return ApplyResult()
    if not rows:
        return ApplyResult(skipped='У сделки нет графика платежей.')
    if any(r.currency != deal.currency for r in receipts):
        return ApplyResult(skipped=f'Валюта поступления не совпадает с валютой договора ({deal.currency}).')
    if any(row.currency != deal.currency for row in rows):
        return ApplyResult(skipped='В графике есть платежи в другой валюте.')

    receipts = _drop_internal_transfers(receipts)
    dead = deal.status in dead_deal_statuses()
    manual = [row for row in rows if row.receipt_id is None and row.status in SETTLED]
    balance = sum((r.amount if r.kind == Receipt.Kind.INCOME else -r.amount for r in receipts), ZERO)
    # Если по 1С ушло всё полученное, ручная отметка ей не противоречит
    if dead and balance and any(row.status == Status.RETURNED for row in manual):
        return ApplyResult(skipped='Возврат отмечен вручную.')
    missing = missing_in_onec(manual, [r for r in receipts if r.kind == Receipt.Kind.INCOME])
    if missing:
        return ApplyResult(skipped=missing)

    queue = _money_queue(receipts, dead)
    had_debt = any(row.status == Status.TO_BE_RETURNED for row in rows)
    changed = False
    for line in plan_lines(rows):
        if _write(line, _split(line, queue, dead)):
            changed = True
    result = ApplyResult(changed=changed, overpaid=sum((item[1] for item in queue), ZERO))
    if not changed:
        return result

    action = f'График пересчитан по поступлениям из 1С. Получено с учётом возвратов: {balance} {deal.currency}.'
    if result.overpaid:
        action += f' Сверх графика: {result.overpaid} {deal.currency}.'
    DealLog.objects.create(deal=deal, user=user, action=action)
    if dead:
        if had_debt:
            release_property_if_settled(deal, user)
    else:
        from apps.crm.funnel import on_deal_changed

        log_full_payment(deal, user)
        on_deal_changed(deal, user=user)
    return result


def manual_payments_locked(deal):
    """
    Оплаты по сделке ведёт 1С — отмечать их в CRM нельзя.

    Иначе одни и те же деньги учтутся дважды или пропадут при следующем
    пересчёте.
    """
    if deal is None:
        return False
    if deal.receipts.filter(is_cancelled=False).exists():
        return True
    from apps.onec.models import OneCConnection

    return OneCConnection.objects.filter(
        company_id=deal.company_id, is_active=True, payments_master=True).exists()
