"""
Отправка SMS и приём отчётов о доставке.

Всё, что шлёт SMS — проверка подключения, напоминания о платежах, —
идёт через ``send_sms``: она приводит номер к виду провайдера, пишет журнал
и при отказе основного провайдера пробует запасной.
"""

import logging
import re

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.crm.phones import normalize_phone

from .models import SmsGateway, SmsMessage
from .providers import SmsProviderError, provider_for

logger = logging.getLogger(__name__)

# Узбекский мобильный номер: 998 и девять цифр
UZ_PHONE = re.compile(r'^\+998\d{9}$')

# Длина одного SMS: латиница — 160 знаков, кириллица и прочий Unicode — 70.
# Длинное сообщение режется на части покороче: в каждой место под склейку
GSM_SINGLE, GSM_PART = 160, 153
UNICODE_SINGLE, UNICODE_PART = 70, 67
GSM_CHARS = set(
    '@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !"#¤%&\'()*+,-./0123456789:;<=>?'
    '¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà'
)
GSM_EXTENDED = set('^{}\\[~]|€')


def sms_parts(text):
    """Сколько SMS займёт текст: от этого зависит цена."""
    if not text:
        return 0
    if all(ch in GSM_CHARS or ch in GSM_EXTENDED for ch in text):
        length = sum(2 if ch in GSM_EXTENDED else 1 for ch in text)
        single, part = GSM_SINGLE, GSM_PART
    else:
        length = len(text)
        single, part = UNICODE_SINGLE, UNICODE_PART
    if length <= single:
        return 1
    return -(-length // part)


def sms_phone(value):
    """Номер в едином виде или ValueError: провайдеры шлют только на номера Узбекистана."""
    phone = normalize_phone((value or '').strip())
    if not phone or not UZ_PHONE.match(phone):
        raise ValueError('Нужен номер Узбекистана: +998 и девять цифр.')
    return phone


def active_gateways(company):
    return SmsGateway.objects.filter(company=company, is_active=True).order_by('priority', 'id')


def send_sms(company, phone, text, *, user=None, client=None,
             purpose=SmsMessage.Purpose.MANUAL, gateway=None, deal=None, reminder_key='', attempt=1):
    """
    Отправить SMS и вернуть запись журнала.

    ``gateway`` — отправить только через это подключение (проверка); иначе
    подключения компании перебираются по очереди, пока одно не примет
    сообщение. Отказы предыдущих остаются в журнале: по ним видно, что
    основной провайдер не работает, даже если запасной выручил.

    Неверный номер или пустой текст — ValueError: это ошибка того, кто
    отправляет, и провайдеры тут ни при чём.

    ``reminder_key`` и ``attempt`` — для напоминаний (``reminders.py``): повтор
    той же попытки — IntegrityError, и до провайдера дело не доходит.
    """
    text = (text or '').strip()
    if not text:
        raise ValueError('Пустой текст SMS.')
    phone = sms_phone(phone)

    with transaction.atomic():
        message = SmsMessage.objects.create(
            company=company, phone=phone, text=text, purpose=purpose,
            client=client, deal=deal, created_by=user, reminder_key=reminder_key, attempt=attempt,
        )
    gateways = [gateway] if gateway is not None else list(active_gateways(company))
    if not gateways:
        message.status = SmsMessage.Status.FAILED
        message.error = 'SMS не подключены: добавьте провайдера в «Настройки → SMS».'
        message.save(update_fields=['status', 'error'])
        return message

    errors = []
    for current in gateways:
        provider = provider_for(current)
        try:
            result = provider.send(message, callback_url=current.callback_url)
        except SmsProviderError as exc:
            logger.warning('SMS %s через %s не ушло: %s', message.pk, current, exc)
            errors.append(str(exc))
            current.last_error = str(exc)
            current.save(update_fields=['last_error', 'updated_at'])
            continue

        now = timezone.now()
        message.gateway = current
        message.provider = current.provider
        message.provider_message_id = result.provider_message_id
        message.provider_status = result.provider_status[:32]
        message.status = SmsMessage.Status.SENT
        message.sent_at = now
        message.error = '\n'.join(errors)
        message.save()
        current.last_sent_at = now
        current.last_error = ''
        current.save(update_fields=['last_sent_at', 'last_error', 'updated_at'])
        return message

    message.status = SmsMessage.Status.FAILED
    message.error = '\n'.join(errors)
    if gateway is not None:
        message.gateway = gateway
        message.provider = gateway.provider
    message.save()
    return message


def check_gateway(gateway):
    """Проверить подключение; итог остаётся в карточке подключения."""
    gateway.last_check_at = timezone.now()
    try:
        gateway.last_check_info = provider_for(gateway).check()[:255]
        gateway.last_error = ''
    except SmsProviderError as exc:
        gateway.last_check_info = ''
        gateway.last_error = str(exc)
        raise
    finally:
        gateway.save(update_fields=['last_check_at', 'last_check_info', 'last_error', 'updated_at'])
    return gateway.last_check_info


def apply_delivery_report(gateway, payload):
    """
    Записать отчёт провайдера о доставке. Возвращает сообщение или None.

    Статус «ещё в пути» тоже запоминается — но итог доставки им не
    перетирается: отчёты могут прийти не по порядку.
    """
    provider = provider_for(gateway)
    if not hasattr(provider, 'parse_report'):
        return None
    ids, status = provider.parse_report(payload)
    if not ids or not status:
        return None
    message = (
        gateway.messages.filter(Q(provider_message_id__in=ids))
        .order_by('-created_at').first()
    )
    if message is None:
        return None

    final = message.status in (SmsMessage.Status.DELIVERED, SmsMessage.Status.UNDELIVERED)
    outcome = provider.outcome(status)
    if final and outcome is None:
        return message

    message.provider_status = status[:32]
    fields = ['provider_status']
    if outcome == 'DELIVERED':
        message.status = SmsMessage.Status.DELIVERED
    elif outcome == 'UNDELIVERED':
        message.status = SmsMessage.Status.UNDELIVERED
        message.error = f'Провайдер сообщил: {status}'
        fields.append('error')
    if outcome:
        message.delivered_at = timezone.now()
        fields += ['status', 'delivered_at']
    message.save(update_fields=fields)
    return message
