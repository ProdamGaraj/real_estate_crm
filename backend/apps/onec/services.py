"""Обмен с 1С: передача договоров, загрузка оплат, сверка."""

import logging
import time
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone

from apps.deals.models import Deal
from apps.finances.models import Payment, Receipt
from apps.finances.receipts import SETTLED, apply_receipts

from .client import OneCError, client_for
from .matching import DealMatcher
from .models import OneCConnection, OneCDeal
from .payload import blockers, contract_payload, payload_hash

logger = logging.getLogger('apps.onec')

# Обмен, который длится дольше, считается оборвавшимся (перезапуск сервера)
STALE_AFTER = timedelta(minutes=30)
# Паузы между повторами отказанного договора; данные исправили — уходит сразу
RETRY_MINUTES = (5, 15, 60, 240, 720)
# Планировщик выполняет и другие задачи: что не успели, уйдёт в следующий проход
TIME_BUDGET = 240
# Столько сбоев 1С подряд — значит, дело не в отдельном договоре
MAX_SERVER_ERRORS = 3
LIVE = (Deal.DealStatus.IN_PROGRESS, Deal.DealStatus.CLOSED_WON)


# --- Договоры в 1С ----------------------------------------------------------

def statuses_to_send(connection):
    return LIVE + ((Deal.DealStatus.TERMINATED,) if connection.send_terminated else ())


def deals_to_send(connection):
    """
    Действующие договоры и те из прекращённых, о которых 1С уже знает.

    Расторгнутые до запуска обмена — только если это включено в подключении.
    """
    return (Deal.objects.filter(company_id=connection.company_id)
            .filter(Q(status__in=statuses_to_send(connection)) | Q(onec__sent_at__isnull=False))
            .select_related('client', 'property__building__project', 'payment_plan', 'onec',
                            'organization', 'previous_organization')
            .prefetch_related(Prefetch('payments', queryset=Payment.objects.select_related('payment_type')))
            .order_by('pk'))


def push_contracts(connection, client):
    """
    Передаёт новые и изменившиеся договоры.

    Изменения ищутся сравнением отпечатков, а не отметками в местах правки:
    график меняют карточка сделки, импорт и служебные команды, и забытая
    отметка оставила бы в 1С старый график.
    """
    sent = failed = crashes = 0
    now = timezone.now()
    deadline = time.monotonic() + TIME_BUDGET
    for deal in deals_to_send(connection):
        if time.monotonic() > deadline:
            break
        rows = list(deal.payments.all())
        if blockers(deal, rows):
            continue
        payload = contract_payload(deal, rows)
        fingerprint = payload_hash(payload)
        state = getattr(deal, 'onec', None) or OneCDeal(deal=deal)
        if state.sent_hash == fingerprint and not state.error:
            continue
        if state.failed_hash == fingerprint and state.next_attempt_at and state.next_attempt_at > now:
            continue
        try:
            client.send_contract(payload)
        except OneCError as exc:
            if exc.unavailable:
                raise
            state.attempts = state.attempts + 1 if state.failed_hash == fingerprint else 1
            pause = RETRY_MINUTES[min(state.attempts, len(RETRY_MINUTES)) - 1]
            state.failed_hash = fingerprint
            state.next_attempt_at = timezone.now() + timedelta(minutes=pause)
            state.error = str(exc)
            state.save()
            failed += 1
            crashes = crashes + 1 if exc.server_error else 0
            if crashes >= MAX_SERVER_ERRORS:
                raise
            continue
        state.sent_hash, state.sent_at = fingerprint, timezone.now()
        state.failed_hash, state.attempts, state.next_attempt_at, state.error = '', 0, None, ''
        state.save()
        sent += 1
        crashes = 0
    return sent, failed


# --- Оплаты из 1С -----------------------------------------------------------

def _text(row, name, limit):
    value = row.get(name)
    value = '' if value is None else str(value).strip()
    if len(value) > limit:
        raise ValueError(f'слишком длинное поле {name}')
    return value


def _choice(row, name, choices, default=None):
    value = row.get(name) or default
    if value not in choices:
        raise ValueError(f'неизвестное значение {name}: {str(value)[:50]}')
    return value


def parse_payment(row):
    """Поля поступления из строки 1С; ``ValueError`` с причиной, если строка непонятна."""
    if not isinstance(row, dict):
        raise ValueError('строка не является объектом')
    external_id = _text(row, 'id', 100)
    if not external_id:
        raise ValueError('нет id')
    cancelled = row.get('is_deleted', False)
    if not isinstance(cancelled, bool):
        raise ValueError('is_deleted должно быть true или false')
    if cancelled:
        # Удалённый документ может прийти одним номером, без остальных полей
        return external_id, {'is_cancelled': True}
    try:
        amount = Decimal(str(row.get('amount')))
    except InvalidOperation:
        raise ValueError('сумма не число') from None
    if not amount.is_finite() or amount <= 0 or amount >= Decimal(10) ** 16 \
            or amount != amount.quantize(Decimal('0.01')):
        raise ValueError('сумма должна быть больше нуля, до двух знаков после запятой')
    try:
        paid_on = date.fromisoformat(str(row.get('date'))[:10])
    except ValueError:
        raise ValueError('дата не в виде ГГГГ-ММ-ДД') from None
    if paid_on > timezone.localdate():
        raise ValueError('дата в будущем')
    method = _choice(row, 'method', Payment.PaymentMethod.values)
    transfer_id = _text(row, 'transfer_id', 100)
    if method == Payment.PaymentMethod.TRANSFER and not transfer_id:
        raise ValueError('у переноса нет transfer_id')
    return external_id, {
        'is_cancelled': False,
        'kind': _choice(row, 'kind', Receipt.Kind.values),
        'amount': amount,
        'currency': _choice(row, 'currency', Payment.Currency.values, 'UZS'),
        'date': paid_on,
        'method': method,
        'transfer_id': transfer_id,
        'organization_inn': _text(row, 'organization_inn', 14),
        'document_number': _text(row, 'document_number', 100),
        'contract_id': _text(row, 'contract_id', 50),
        'contract_number': _text(row, 'contract_number', 100),
        'payer_tax_id': _text(row, 'payer_tax_id', 14),
    }


def _store(connection, matcher, external_id, values):
    """Записывает поступление. Возвращает id сделок, которые надо пересчитать."""
    receipt = Receipt.objects.filter(company_id=connection.company_id, external_id=external_id).first()
    if receipt is None:
        if values['is_cancelled']:
            return set()
        receipt = Receipt(company_id=connection.company_id, external_id=external_id)
    affected = {receipt.deal_id}
    changed = receipt.pk is None or any(getattr(receipt, name) != value for name, value in values.items())
    for name, value in values.items():
        setattr(receipt, name, value)
    if not receipt.is_cancelled and not receipt.is_manual_match:
        deal_id, note = matcher.find(receipt.contract_id, receipt.contract_number, receipt.payer_tax_id)
        changed = changed or (deal_id, note) != (receipt.deal_id, receipt.match_note)
        receipt.deal_id, receipt.match_note = deal_id, note
    if not changed:
        return set()
    receipt.save()
    affected.add(receipt.deal_id)
    return affected - {None}


def _apply(deal_ids):
    for deal in Deal.objects.filter(pk__in=deal_ids).order_by('pk'):
        apply_receipts(deal)


def pull_payments(connection, client):
    """
    Загружает изменения оплат с последней метки.

    Непонятная строка не мешает остальным, но метка тогда не сдвигается:
    строка придёт снова и не потеряется, а ошибка видна в настройках.
    Повторно пришедшие строки ничего не меняют.
    """
    matcher = DealMatcher(connection.company_id)
    cursor = connection.payments_cursor
    stored, errors = 0, []
    deadline = time.monotonic() + TIME_BUDGET
    while True:
        answer = client.get_payments(cursor)
        rows = answer.get('payments')
        if not isinstance(rows, list):
            raise OneCError('В ответе 1С нет списка payments.', unavailable=True)
        # Поступления и пересчёт — вместе с меткой: сбой посередине не
        # оставит загруженную, но не разложенную оплату
        with transaction.atomic():
            affected = set()
            for row in rows:
                try:
                    external_id, values = parse_payment(row)
                except ValueError as exc:
                    name = str(row.get('id') or '?')[:100] if isinstance(row, dict) else '?'
                    errors.append(f'оплата {name}: {exc}')
                    continue
                touched = _store(connection, matcher, external_id, values)
                affected |= touched
                stored += 1
            _apply(affected)
            following = str(answer.get('cursor') or '')
            has_more = answer.get('has_more') is True
            if len(following) > 255:
                raise OneCError('Метка cursor длиннее 255 символов.', unavailable=True)
            if following and not errors:
                connection.payments_cursor = following
                connection.save(update_fields=['payments_cursor'])
        if not has_more:
            break
        if not following or following == cursor:
            raise OneCError('1С сообщает о продолжении, но не сдвигает метку cursor.', unavailable=True)
        cursor = following
        if time.monotonic() > deadline:
            break
    connection.last_payments_at = timezone.now()
    connection.save(update_fields=['last_payments_at'])
    return stored, errors


def rematch_receipts(connection):
    """Ищет сделки для неопознанных оплат: договор могли завести или исправить номер."""
    waiting = list(Receipt.objects.filter(
        company_id=connection.company_id, deal__isnull=True, is_cancelled=False, is_manual_match=False))
    if not waiting:
        return
    matcher = DealMatcher(connection.company_id)
    with transaction.atomic():
        affected = set()
        for receipt in waiting:
            deal_id, note = matcher.find(receipt.contract_id, receipt.contract_number, receipt.payer_tax_id)
            if deal_id is None and note == receipt.match_note:
                continue
            receipt.deal_id, receipt.match_note = deal_id, note
            receipt.save(update_fields=['deal', 'match_note', 'updated_at'])
            affected.add(deal_id)
        _apply(affected - {None})


def assign_receipt(receipt, deal, user):
    """Сотрудник сам указал сделку для оплаты."""
    with transaction.atomic():
        previous = receipt.deal
        receipt.deal, receipt.is_manual_match, receipt.match_note = deal, True, ''
        receipt.save(update_fields=['deal', 'is_manual_match', 'match_note', 'updated_at'])
        if previous is not None and previous.pk != deal.pk:
            apply_receipts(previous, user=user)
        return apply_receipts(deal, user=user)


# --- Запуск -----------------------------------------------------------------

def sync(connection):
    """Полный обмен одной компании. Ошибка записывается в подключение."""
    now = timezone.now()
    taken = OneCConnection.objects.filter(pk=connection.pk, is_active=True).filter(
        Q(running_since__isnull=True) | Q(running_since__lt=now - STALE_AFTER)
    ).update(running_since=now)
    if not taken:
        return None
    connection.refresh_from_db()
    problems = []
    result = {'sent': 0, 'failed': 0, 'payments': 0}
    try:
        client = client_for(connection)
        # Направления независимы: отказ в приёме договоров не должен
        # останавливать загрузку оплат
        try:
            result['sent'], result['failed'] = push_contracts(connection, client)
            if result['failed']:
                problems.append(f"Не приняты договоры: {result['failed']}")
        except OneCError as exc:
            problems.append(f'Договоры: {exc}')
        try:
            rematch_receipts(connection)
            result['payments'], errors = pull_payments(connection, client)
            if errors:
                problems.append(f"Непонятные оплаты ({len(errors)}): {'; '.join(errors[:5])}")
        except OneCError as exc:
            problems.append(f'Оплаты: {exc}')
    except OneCError as exc:
        problems.append(str(exc))
    except Exception:
        logger.exception('1С: сбой обмена, подключение %s', connection.pk)
        problems.append('Внутренняя ошибка обмена, подробности в журнале сервера.')
    finally:
        OneCConnection.objects.filter(pk=connection.pk).update(
            running_since=None, last_sync_at=timezone.now(), last_error='\n'.join(problems))
    result['problems'] = problems
    return result


# --- Сверка -----------------------------------------------------------------

def reconciliation(connection):
    """
    Расхождения CRM и 1С, которые должен разобрать человек.

    Строка: ``type``, сделка, суммы и пояснение. Ничего не меняет.
    """
    company_id = connection.company_id
    sendable = statuses_to_send(connection)
    rows = []

    def add(kind, note, deal=None, receipt=None, crm=None, onec=None):
        rows.append({
            'type': kind, 'note': note,
            'deal_id': deal.pk if deal else None,
            'contract_number': (deal.contract_number if deal else receipt.contract_number) or '',
            'client': deal.client.full_name if deal else '',
            'receipt_id': receipt.pk if receipt else None,
            'date': receipt.date.isoformat() if receipt else None,
            'currency': (deal or receipt).currency,
            'crm_amount': str(crm) if crm is not None else None,
            'onec_amount': str(onec) if onec is not None else None,
        })

    receipts = Receipt.objects.filter(company_id=company_id, is_cancelled=False)
    for receipt in receipts.filter(deal__isnull=True):
        sign = 1 if receipt.kind == Receipt.Kind.INCOME else -1
        add('UNMATCHED', receipt.match_note, receipt=receipt, onec=receipt.amount * sign)

    # Перенос — пара: снято с расторгнутого договора, зачислено на другой.
    # Если одной половины нет, деньги выпадут из отчётов о поступлениях
    transfers = defaultdict(lambda: [Decimal(0), Decimal(0), None, [], []])
    for receipt in receipts.filter(method=Payment.PaymentMethod.TRANSFER, deal__isnull=False).select_related(
            'deal__client').order_by('date', 'id'):
        pair = transfers[receipt.transfer_id or receipt.date, receipt.currency]
        pair[receipt.kind == Receipt.Kind.INCOME] += receipt.amount
        pair[2] = pair[2] or receipt
        pair[3 + (receipt.kind == Receipt.Kind.INCOME)].append(receipt)
    for taken, credited, receipt, sources, targets in transfers.values():
        # Перевод между организациями внутри одной сделки ничего в ней не меняет
        inside = {item.deal_id for item in targets}
        for source in sources:
            if source.deal.status in LIVE and source.deal_id not in inside:
                add('TRANSFER', 'Перенос с действующего договора: в отчётах о поступлениях этой суммы не будет',
                    deal=source.deal, receipt=source, onec=-source.amount)
        if taken != credited:
            add('TRANSFER', f'За {receipt.date:%d.%m.%Y} снято с договоров {taken}, зачислено {credited}',
                deal=receipt.deal, receipt=receipt)

    # Оплата пришла на организацию, которой нет в договоре
    strangers = {}
    for receipt in receipts.filter(deal__isnull=False).select_related(
            'deal__client', 'deal__organization', 'deal__previous_organization'):
        deal = receipt.deal
        known = {org.inn for org in (deal.organization, deal.previous_organization) if org}
        if receipt.organization_inn not in known:
            strangers.setdefault((deal.pk, receipt.organization_inn), receipt)
    for (_, inn), receipt in strangers.items():
        note = f'Оплата на организацию с ИНН {inn}, в договоре её нет' if inn else 'В оплате нет ИНН организации'
        add('ORGANIZATION', note, deal=receipt.deal, receipt=receipt)

    received = defaultdict(Decimal)
    foreign = set()
    for deal_id, currency, deal_currency, kind, amount in receipts.filter(deal__isnull=False).values_list(
            'deal_id', 'currency', 'deal__currency', 'kind', 'amount'):
        if currency != deal_currency:
            foreign.add(deal_id)
        received[deal_id] += amount if kind == Receipt.Kind.INCOME else -amount

    deals = (Deal.objects.filter(company_id=company_id)
             .filter(Q(status__in=sendable) | Q(pk__in=list(received)) | Q(onec__sent_at__isnull=False))
             .select_related('client', 'onec')
             .prefetch_related('payments').order_by('pk'))
    for deal in deals:
        payments = list(deal.payments.all())
        if deal.status in sendable:
            missing = blockers(deal, payments)
            if missing:
                add('NOT_READY', f"Не передаётся в 1С: {', '.join(missing)}", deal=deal)
        state = getattr(deal, 'onec', None)
        if state is not None and state.error:
            add('REJECTED', state.error, deal=deal)
        if deal.pk in foreign:
            add('CURRENCY', 'Валюта оплаты в 1С не совпадает с валютой договора', deal=deal)
            continue
        # Возвращённое в итог не входит: в 1С оно вычтено возвратом
        held = [p.amount for p in payments if p.status in SETTLED and p.status != 'RETURNED']
        in_crm, in_onec = sum(held, Decimal(0)), received.get(deal.pk, Decimal(0))
        if in_crm != in_onec:
            by_hand = any(p.status in SETTLED and p.receipt_id is None for p in payments)
            if in_onec < in_crm:
                note = 'В CRM отмечено больше, чем пришло из 1С'
            elif by_hand:
                note = ('В CRM вручную отмечена оплата, которой нет в 1С, поэтому график не пересчитан: '
                        'внесите её в 1С или отмените отметку в сделке')
            else:
                note = 'Оплачено сверх графика или без строки графика'
            add('AMOUNT', note, deal=deal, crm=in_crm, onec=in_onec)
    return rows
