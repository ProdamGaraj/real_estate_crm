"""
Напоминания клиентам о платежах.

За несколько дней до срока и при просрочке клиент получает SMS. Сроки, часы
отправки и тексты компания задаёт сама (``PaymentReminderSettings``), пока
напоминания не включены — не уходит ничего.

Кому и о чём:

- сделки «В работе» и «Успешно закрыта» — те же, что в контрактации. По
  отменённым и расторгнутым денег не ждут, взнос за бронь — не платёж по
  договору;
- одно SMS на договор: все строки графика с одним сроком складываются, вся
  просрочка договора — тоже;
- «до срока» — ровно за N дней; «просрочка» — первое SMS на N-й день, дальше
  каждые N дней, пока долг не погашен.

Проход запускает планировщик каждые пять минут. Дважды одно и то же не
уходит: у каждого напоминания есть ключ, и повтор разрешён только после
отказа провайдера. SMS, о котором неизвестно, ушло ли оно (сервер
остановили посреди отправки), считается ушедшим: лишнее напоминание о долге
хуже пропущенного.
"""

import re
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.deals.contracting import CONTRACTED_STATUSES
from apps.finances.models import Payment

from .models import PaymentReminderSettings, SmsMessage
from .services import active_gateways, send_sms, sms_parts, sms_phone

BEFORE, OVERDUE = 'before', 'overdue'

# Что можно вставить в текст
TOKENS = ('name', 'contract', 'amount', 'date', 'days', 'project', 'company')
TOKEN = re.compile(r'\{(\w*)\}')

# Планировщик делает и другую работу: заявки раздаются раз в минуту, и
# рассылка не должна её задерживать. Не успели — продолжим через пять минут
PASS_SECONDS = 45
# Отказ провайдера: сколько раз пробовать в день и с каким перерывом
MAX_ATTEMPTS = 5
RETRY_AFTER = timedelta(hours=1)
# Столько отказов подряд — дело не в клиенте: закончились деньги, текст не
# прошёл модерацию, провайдер лежит. Перестаём перебирать остальных
FAILURES_IN_A_ROW = 3
PAUSE_AFTER_FAILURES = timedelta(minutes=30)


@dataclass
class Reminder:
    deal: object
    kind: str
    key: str
    due_date: object
    days: int
    amounts: dict
    text: str = ''
    phone: str = ''
    # Почему не отправить: NO_PHONE, NO_CONTRACT
    skip: str = ''


def settings_for(company_id):
    """Настройки компании; пока их не сохраняли — значения по умолчанию."""
    return PaymentReminderSettings.objects.filter(company_id=company_id).first() \
        or PaymentReminderSettings(company_id=company_id)


def unknown_tokens(text):
    return sorted({token for token in TOKEN.findall(text) if token not in TOKENS})


def _amount(value, currency, text):
    """«12 500 000 so'm»: пробелы обычные — неразрывный удвоил бы цену SMS."""
    value = value.quantize(Decimal('0.01'))
    number = f'{value:,.2f}'.replace(',', ' ').removesuffix('.00')
    if currency == Payment.Currency.UZS:
        currency = 'сум' if re.search('[а-яё]', text, re.I) else "so'm"
    return f'{number} {currency}'


def render(text, reminder, company):
    deal = reminder.deal
    building = getattr(deal.property, 'building', None)
    values = {
        'name': deal.client.full_name,
        'contract': deal.contract_number or '',
        'amount': ' + '.join(_amount(value, code, text) for code, value in sorted(reminder.amounts.items())),
        'date': f'{reminder.due_date:%d.%m.%Y}',
        'days': str(reminder.days),
        'project': building.project.name if building else '',
        'company': company.name,
    }
    return TOKEN.sub(lambda match: values.get(match.group(1), match.group(0)), text).strip()


def sample(text, company):
    """Текст с подставленным примером: в таком виде его отдают на модерацию."""
    values = {
        'name': 'Karimov Aziz', 'contract': '125', 'date': f'{timezone.localdate():%d.%m.%Y}', 'days': '3',
        'amount': _amount(Decimal(5_000_000), Payment.Currency.UZS, text), 'project': 'Navruz', 'company': company.name,
    }
    return TOKEN.sub(lambda match: values.get(match.group(1), match.group(0)), text).strip()


def _phone(client):
    """Основной номер, а если он не узбекский — любой подходящий."""
    for row in sorted(client.phone_numbers.all(), key=lambda row: (not row.is_primary, row.pk)):
        try:
            return sms_phone(row.phone_number)
        except ValueError:
            continue
    return ''


def due_reminders(rules, today=None):
    """
    Напоминания, которым пора уйти сегодня и которые ещё не ушли.

    ``rules`` может быть несохранённым: так окно настроек показывает, что
    изменится, до сохранения.
    """
    today = today or timezone.localdate()
    company = rules.company
    upcoming = {today + timedelta(days=days) for days in rules.days_before}
    every = rules.overdue_every_days

    when = Q(due_date__in=upcoming)
    if every:
        when |= Q(due_date__lt=today)
    payments = (
        Payment.objects.filter(
            when, deal__company=company, deal__status__in=CONTRACTED_STATUSES,
            status__in=Payment.UNPAID_STATUSES, amount__gt=0,
        )
        .select_related('deal__client', 'deal__property__building__project')
        .prefetch_related('deal__client__phone_numbers')
        .order_by('due_date', 'id')
    )

    before, overdue = {}, {}
    for payment in payments:
        deal = payment.deal
        if payment.due_date < today:
            # Платежи идут по сроку: первый задаёт, сколько дней долгу
            reminder = overdue.setdefault(deal.pk, Reminder(
                deal, OVERDUE, f'{OVERDUE}:{today}', payment.due_date,
                (today - payment.due_date).days, defaultdict(Decimal)))
        else:
            days = (payment.due_date - today).days
            reminder = before.setdefault((deal.pk, days), Reminder(
                deal, BEFORE, f'{BEFORE}:{days}:{payment.due_date}', payment.due_date,
                days, defaultdict(Decimal)))
        reminder.amounts[payment.currency] += payment.amount

    found = list(before.values())
    if overdue:
        last_sent = dict(
            SmsMessage.objects.filter(deal__in=overdue, reminder_key__startswith=f'{OVERDUE}:')
            .exclude(status=SmsMessage.Status.FAILED)
            .values_list('deal').annotate(Max('created_at'))
        )
        for deal_id, reminder in overdue.items():
            if reminder.days < every:
                continue
            if rules.overdue_limit_days and reminder.days > rules.overdue_limit_days:
                continue
            last = last_sent.get(deal_id)
            if last and (today - timezone.localdate(last)).days < every:
                continue
            found.append(reminder)

    sent = set(
        SmsMessage.objects.filter(deal__in={row.deal.pk for row in found}, reminder_key__in={row.key for row in found})
        .exclude(status=SmsMessage.Status.FAILED).values_list('deal_id', 'reminder_key')
    )
    result = []
    for reminder in found:
        if (reminder.deal.pk, reminder.key) in sent:
            continue
        text = rules.text_before if reminder.kind == BEFORE else rules.text_overdue
        reminder.text = render(text, reminder, company)
        reminder.phone = _phone(reminder.deal.client)
        if not reminder.phone:
            reminder.skip = 'NO_PHONE'
        elif '{contract}' in text and not reminder.deal.contract_number:
            # «По договору № просрочен платёж» клиент не поймёт
            reminder.skip = 'NO_CONTRACT'
        result.append(reminder)
    return result


def preview(rules, limit=20):
    """Что ушло бы сегодня по этим правилам: сколько, кому и кого пропустим."""
    reminders = due_reminders(rules)
    ready = [row for row in reminders if not row.skip]
    skipped = [row for row in reminders if row.skip]

    def line(row):
        return {
            'deal': row.deal.pk, 'client': row.deal.client.full_name,
            'contract_number': row.deal.contract_number or '',
            'kind': row.kind, 'days': row.days, 'phone': row.phone, 'text': row.text, 'skip': row.skip,
        }

    return {
        'before': sum(row.kind == BEFORE for row in ready),
        'overdue': sum(row.kind == OVERDUE for row in ready),
        'parts': sum(sms_parts(row.text) for row in ready),
        'rows': [line(row) for row in ready[:limit]],
        'skipped_count': len(skipped),
        'skipped': [line(row) for row in skipped[:limit]],
    }


def _is_paused(company, now):
    """Последние напоминания подряд закончились отказом, и было это недавно."""
    last = list(
        SmsMessage.objects.filter(company=company, purpose=SmsMessage.Purpose.PAYMENT_REMINDER)
        .order_by('-id').values_list('status', 'created_at')[:FAILURES_IN_A_ROW]
    )
    return (
        len(last) == FAILURES_IN_A_ROW
        and all(status == SmsMessage.Status.FAILED for status, _ in last)
        and now - last[0][1] < PAUSE_AFTER_FAILURES
    )


def send_company(rules, now, deadline):
    """Отправить напоминания одной компании. Возвращает (ушло, отказов)."""
    company = rules.company
    reminders = [row for row in due_reminders(rules, timezone.localdate(now)) if not row.skip]
    attempts = {
        (deal, key): (count, last)
        for deal, key, count, last in SmsMessage.objects.filter(
            deal__in={row.deal.pk for row in reminders}, reminder_key__in={row.key for row in reminders},
        ).values_list('deal_id', 'reminder_key').annotate(Count('id'), Max('created_at'))
    }

    sent = failed = in_a_row = 0
    for reminder in reminders:
        if time.monotonic() >= deadline or in_a_row >= FAILURES_IN_A_ROW:
            break
        count, last = attempts.get((reminder.deal.pk, reminder.key), (0, None))
        if count >= MAX_ATTEMPTS or (last and now - last < RETRY_AFTER):
            continue
        try:
            message = send_sms(
                company, reminder.phone, reminder.text, client=reminder.deal.client,
                purpose=SmsMessage.Purpose.PAYMENT_REMINDER,
                deal=reminder.deal, reminder_key=reminder.key, attempt=count + 1,
            )
        except IntegrityError:
            # Это же напоминание только что взял другой проход
            continue
        if message.status == SmsMessage.Status.FAILED:
            failed += 1
            in_a_row += 1
        else:
            sent += 1
            in_a_row = 0
    return sent, failed


def send_due(now=None, seconds=PASS_SECONDS):
    """Проход по всем компаниям с включёнными напоминаниями."""
    now = now or timezone.now()
    hour = timezone.localtime(now).hour
    deadline = time.monotonic() + seconds
    sent = failed = 0
    enabled = PaymentReminderSettings.objects.filter(
        is_enabled=True, company__is_active=True, send_from__lte=hour, send_until__gt=hour,
    ).select_related('company')
    for rules in enabled:
        # Без провайдера каждый клиент дал бы в журнале строку «не отправлено»
        if not active_gateways(rules.company).exists() or _is_paused(rules.company, now):
            continue
        done, refused = send_company(rules, now, deadline)
        sent += done
        failed += refused
    return sent, failed
