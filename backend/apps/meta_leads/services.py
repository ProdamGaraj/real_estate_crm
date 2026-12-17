"""
Путь лида: уведомление → запись ``MetaLead`` → заявка.

Уведомление Meta не содержит ни имени, ни телефона — только номер лида.
Данные забираются отдельным запросом. Он может не удаться, поэтому
уведомление сперва сохраняется, а неудачная обработка повторяется
планировщиком (``process_meta_leads``) с растущими паузами.
"""

import hashlib
import hmac
import logging
import time
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.crm.leads import register_lead
from apps.crm.models import Application

from .graph import MetaGraphClient, MetaGraphError
from .models import MetaLead, MetaLeadSource
from .parsing import build_notes, parse_answers

logger = logging.getLogger('apps.meta_leads')

# Пауза удваивается от 5 минут до 6 часов; 30 попыток — около недели.
# Дальше лид помечается неудачным, но после переподключения пробуется снова
FIRST_DELAY = timedelta(minutes=5)
MAX_DELAY = timedelta(hours=6)
MAX_ATTEMPTS = 30
# Сколько времени тратим на обработку, пока Meta ждёт ответа
INLINE_BUDGET_SEC = 8

NO_NAME = 'Без имени'


# ─────────────────────────── уведомление ───────────────────────────

def signature_is_valid(source, body, header):
    """
    Подпись ``X-Hub-Signature-256``: HMAC-SHA256 тела секретом приложения.

    Адрес вебхука не секрет, и без этой проверки любой, кто его узнал,
    засыпал бы отдел продаж выдуманными лидами.
    """
    if not header or not header.startswith('sha256='):
        return False
    expected = hmac.new(source.app_secret.encode('utf-8'), body, hashlib.sha256).hexdigest()
    # Сравниваем байты: строку с не-ASCII символами compare_digest не принимает
    return hmac.compare_digest(expected.encode(), header[len('sha256='):].strip().encode())


def store_notifications(source, payload):
    """
    Сохраняет лиды из уведомления и возвращает номера новых записей.

    Адрес вебхука у приложения Meta один на все страницы, поэтому по
    адресу одного подключения приходят лиды и других страниц той же
    компании. Чужая страница пропускается: подпись доказывает только то,
    что уведомление отправило приложение этой компании.
    """
    MetaLeadSource.objects.filter(pk=source.pk).update(last_event_at=timezone.now())
    if not isinstance(payload, dict) or payload.get('object') != 'page':
        return []

    sources = {
        row.page_id: row
        for row in MetaLeadSource.objects.filter(company_id=source.company_id)
    }
    created = []
    for entry in _dicts(payload.get('entry')):
        for change in _dicts(entry.get('changes')):
            value = change.get('value')
            if change.get('field') != 'leadgen' or not isinstance(value, dict):
                continue
            leadgen_id = _meta_id(value.get('leadgen_id'))
            page_id = _meta_id(value.get('page_id')) or _meta_id(entry.get('id'))
            target = sources.get(page_id)
            if not leadgen_id or target is None or not target.is_active:
                logger.info('Meta: лид %s страницы %s пропущен — страница не подключена или отключена',
                            leadgen_id or '?', page_id or '?')
                continue
            lead, is_new = MetaLead.objects.get_or_create(
                leadgen_id=leadgen_id,
                defaults={
                    'source': target,
                    'form_id': _meta_id(value.get('form_id')),
                    'ad_id': _meta_id(value.get('ad_id')),
                    'next_attempt_at': timezone.now(),
                },
            )
            if is_new:
                created.append(lead.pk)
    return created


def _dicts(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _meta_id(value):
    """Номер объекта Meta строкой; всё, что не номер, — пустая строка."""
    text = str(value or '')
    return text if text.isascii() and text.isdigit() and len(text) <= 64 else ''


def process_now(lead_ids):
    """
    Обрабатывает только что пришедшие лиды, пока Meta ждёт ответа.

    Что не успели, заберёт планировщик: лучше ответить вовремя, чем
    получить то же уведомление повторно.
    """
    deadline = time.monotonic() + INLINE_BUDGET_SEC
    for lead_id in lead_ids:
        if time.monotonic() >= deadline or not process_lead(lead_id):
            break


# ─────────────────────────── обработка ───────────────────────────

def due_leads():
    return MetaLead.objects.filter(
        status=MetaLead.Status.PENDING,
        next_attempt_at__lte=timezone.now(),
        source__is_active=True,
    ).order_by('next_attempt_at', 'id')


def process_lead(lead_id):
    """
    Забирает данные лида и заводит заявку.

    Возвращает False, если Meta не отвечает: тогда нет смысла тут же
    пробовать следующий лид.
    """
    lead = MetaLead.objects.select_related('source').get(pk=lead_id)
    if lead.status != MetaLead.Status.PENDING:
        return True
    try:
        # Расшифровка тоже внутри: после смены SECRET_KEY ключи не читаются,
        # и это должно стать видимой ошибкой, а не падением вебхука
        client = MetaGraphClient(lead.source.page_token, lead.source.app_secret)
        data = client.get_lead(lead.leadgen_id)
    except (MetaGraphError, ValueError) as exc:
        _postpone(lead, str(exc))
        return not getattr(exc, 'unavailable', False)

    try:
        _create_application(lead_id, data)
    except Exception as exc:
        # Лид уже принят, и терять его из-за сбоя нельзя: оставляем в
        # очереди, причину видно в настройках, подробности — в журнале
        logger.exception('Meta: лид %s не превратился в заявку', lead.leadgen_id)
        _postpone(lead, f'Внутренняя ошибка CRM: {type(exc).__name__}')
    return True


def _postpone(lead, error):
    attempts = lead.attempts + 1
    failed = attempts >= MAX_ATTEMPTS
    delay = min(FIRST_DELAY * 2 ** min(lead.attempts, 10), MAX_DELAY)
    MetaLead.objects.filter(pk=lead.pk, status=MetaLead.Status.PENDING).update(
        attempts=attempts,
        error=error,
        status=MetaLead.Status.FAILED if failed else MetaLead.Status.PENDING,
        next_attempt_at=None if failed else timezone.now() + delay,
    )
    MetaLeadSource.objects.filter(pk=lead.source_id).update(last_error=error)
    logger.warning('Meta: лид %s, попытка %s: %s', lead.leadgen_id, attempts, error)


@transaction.atomic
def _create_application(lead_id, data):
    # Блокировка подключения выстраивает лиды в очередь: иначе два
    # одновременных лида достались бы одному менеджеру, а повторное
    # уведомление завело бы вторую карточку клиента
    source_id = MetaLead.objects.values_list('source_id', flat=True).get(pk=lead_id)
    source = MetaLeadSource.objects.select_for_update().select_related('company').get(pk=source_id)
    lead = MetaLead.objects.get(pk=lead_id)
    if lead.status != MetaLead.Status.PENDING:
        return

    now = timezone.now()
    lead.attempts += 1
    lead.next_attempt_at = None
    lead.processed_at = now

    phone, full_name, utm, rest = parse_answers(data.get('field_data'))
    if phone is None:
        # Так выглядит и тестовый лид Meta с данными по умолчанию. Заявка без
        # телефона бесполезна: перезвонить некуда
        lead.status = MetaLead.Status.SKIPPED
        lead.error = 'В ответах формы нет телефона.'
    else:
        result = register_lead(
            company=source.company,
            phone_number=phone,
            full_name=full_name or NO_NAME,
            source=Application.ApplicationSource.SOCIAL_MEDIA,
            notes=build_notes(data, rest),
            via=f'из рекламы Meta (страница: {source.page_name or source.name})',
            # Метки из скрытых полей формы точнее площадки: рекламщик
            # задал их намеренно
            utm=utm,
            platform=data.get('platform', ''),
            campaign=data.get('campaign_name', ''),
            choose_author=lambda client: _next_assignee(source, client),
        )
        lead.application = result.application
        lead.status = MetaLead.Status.DONE
        lead.error = ''
        source.last_lead_at = now
    lead.save()

    # Meta ответила — прежняя ошибка доступа больше не актуальна
    source.last_error = ''
    source.save(update_fields=['last_lead_at', 'last_error', 'last_assignee', 'updated_at'])


def active_assignees(source):
    """Сотрудники, которым сейчас можно отдать лид: уволенные выпадают сами."""
    return list(source.assignees.filter(
        is_active=True,
        profile__is_active=True,
        profile__is_deleted=False,
        profile__company_id=source.company_id,
    ).order_by('id'))


def _next_assignee(source, client):
    """
    Следующий по кругу менеджер.

    Человека, с которым уже работает кто-то из списка, отдаём тому же
    менеджеру: иначе одному клиенту звонили бы двое.
    """
    users = active_assignees(source)
    if not users:
        return None
    if client is not None:
        previous = Application.objects.filter(
            client=client, company=source.company, is_deleted=False, created_by__in=users,
        ).order_by('-created_at').select_related('created_by').first()
        if previous:
            return previous.created_by

    last_id = source.last_assignee_id or 0
    chosen = next((user for user in users if user.id > last_id), users[0])
    source.last_assignee = chosen
    return chosen


# ─────────────────────────── подключение ───────────────────────────

def same_app_sources(source):
    """
    Подключения того же приложения Meta, включая это.

    Адрес вебхука у приложения один на все страницы: подтверждён для одной —
    значит, и для остальных. Приложение узнаём по секрету; сравнить его в
    запросе нельзя, в базе он зашифрован каждый раз по-новому.
    """
    secret = source.app_secret
    same = []
    for row in MetaLeadSource.objects.filter(company_id=source.company_id):
        try:
            if row.app_secret == secret:
                same.append(row)
        except ValueError:
            continue
    return same


def confirm_address(source):
    """Отмечает адрес подтверждённым у всех страниц приложения."""
    MetaLeadSource.objects.filter(
        pk__in=[row.pk for row in same_app_sources(source)],
    ).update(verified_at=timezone.now())


def connect_page(source):
    """
    Проверяет ключи и подписывает страницу на уведомления о лидах.

    Бросает ``MetaGraphError`` с причиной отказа; она же сохраняется в
    подключении, чтобы была видна и после закрытия окна.
    """
    try:
        page = MetaGraphClient(source.access_token, source.app_secret).get_page(source.page_id)
        # Подписать страницу можно только её собственным токеном. Если ввели
        # сразу его, отдельного токена в ответе может не быть
        page_token = page.get('access_token') or source.access_token
        MetaGraphClient(page_token, source.app_secret).subscribe_page(source.page_id)
    except (MetaGraphError, ValueError) as exc:
        source.last_error = str(exc)
        source.save(update_fields=['last_error', 'updated_at'])
        raise

    source.page_token = page_token
    source.page_name = str(page.get('name') or '')[:255]
    source.subscribed_at = timezone.now()
    source.last_error = ''
    if source.verified_at is None:
        source.verified_at = next(
            (row.verified_at for row in same_app_sources(source) if row.verified_at), None)
    source.save(update_fields=[
        'page_token_encrypted', 'page_name', 'subscribed_at', 'verified_at', 'last_error', 'updated_at',
    ])
    # Лиды, застрявшие из-за прежнего токена, пробуем заново
    source.leads.filter(
        status__in=(MetaLead.Status.PENDING, MetaLead.Status.FAILED),
    ).update(status=MetaLead.Status.PENDING, attempts=0, next_attempt_at=timezone.now())
