"""
Воронка заявок: что должно быть заполнено на этапе и какие переходы делаются сами.

Правила — из таблицы заказчика «Sotuv varonkasi» (20.12.2026).

**Обязательные поля.** У статуса есть список ``required_fields``. Сотрудник не
может перевести заявку на этап, пока эти поля пусты. Список настраивается в
«Настройки → Заявки», в коде он не зашит.

**Переходы, которые CRM делает сама**, — по событиям, которые и так
отмечаются в системе. Сотрудник не дублирует их руками:

=============================================  =========================
Событие                                        Этап
=============================================  =========================
новую заявку передали менеджеру                «Квалификация»
назначена встреча                              «Назначение встречи»
встреча состоялась                             «Пришёл»
встреча не состоялась                          «Не пришёл в офис»
оформлена сделка                               «Купил»
по сделке пришла первая оплата                 «Успешный»
=============================================  =========================

Автоматический переход не требует заполненных полей: клиент действительно
пришёл, и доска не должна это скрывать. Чего не хватает, показывает карточка,
а на следующий этап вручную заявка без этих данных не пройдёт.

Переход происходит, только если такой этап есть в справочнике компании: у кого
воронка другая, для тех ничего не меняется.
"""

from django.db.models import Q

from .models import ApplicationLog, ApplicationStatus, LeadOption

LEAD_FIELDS = tuple(LeadOption.Field.values)
RESPONSIBLE = 'responsible'
# Что можно сделать обязательным на этапе
REQUIRABLE = (RESPONSIBLE, *LEAD_FIELDS)
REQUIRABLE_LABELS = {RESPONSIBLE: 'Ответственный менеджер', **dict(LeadOption.Field.choices)}

# Коды этапов
NEW = 'NEW'
QUALIFICATION = 'IN_PROGRESS'
NO_ANSWER = 'NO_ANSWER'
BUY_LATER = 'BUY_LATER'
THINKING = 'THINKING'
MEETING = 'MEETING_SCHEDULED'
NO_SHOW = 'NO_SHOW'
VISITED = 'VISITED'
BOUGHT = 'DEAL'
WON = 'CLOSED_WON'

# До визита клиента: отсюда заявку двигают встречи
BEFORE_VISIT = (NEW, QUALIFICATION, NO_ANSWER, BUY_LATER, THINKING, MEETING, NO_SHOW)


def company_statuses(company_id):
    """Статусы компании по коду; свой важнее общесистемного с тем же кодом."""
    rows = ApplicationStatus.objects.filter(Q(company_id=company_id) | Q(company__isnull=True))
    found = {}
    for status in rows:
        if status.code not in found or status.company_id is not None:
            found[status.code] = status
    return found


def find_status(company_id, code):
    return company_statuses(company_id).get(code)


def required_for(company_id, code):
    status = find_status(company_id, code)
    # Ключи, которых больше нет в коде, не должны навсегда запереть этап
    return [key for key in (status.required_fields if status else []) if key in REQUIRABLE]


def missing_fields(required, application=None, changes=None):
    """
    Каких из обязательных полей нет — с учётом того, что приходит сейчас.

    ``changes`` — новые значения из запроса: заявку переводят и дозаполняют
    одним действием.
    """
    changes = changes or {}

    def filled(key):
        name = 'created_by' if key == RESPONSIBLE else key
        if name in changes:
            return changes[name] is not None
        return getattr(application, f'{name}_id', None) is not None

    return [key for key in required if not filled(key)]


def auto_move(application, code, *, user, reason, only_from=None):
    """
    Переводит заявку на этап по событию. Возвращает True, если перевело.

    Заявка могла уйти дальше раньше события, поэтому ``only_from`` —
    этапы, с которых переход уместен.
    """
    if application is None or application.is_deleted or application.status == code:
        return False
    if only_from is not None and application.status not in only_from:
        return False
    target = find_status(application.company_id, code)
    if target is None or not target.is_active:
        return False

    previous = find_status(application.company_id, application.status)
    application.status = code
    application.save(update_fields=['status', 'updated_at'])
    ApplicationLog.objects.create(
        application=application, user=user,
        action=f'Этап изменён с «{previous.name if previous else "—"}» на «{target.name}»: {reason}.',
    )
    after_status_change(application, user=user)
    return True


def after_status_change(application, *, user=None):
    """Что следует за любой сменой этапа, ручной или автоматической."""
    from .callbacks import sync_callbacks

    sync_callbacks(application, user=user)


# --- события -----------------------------------------------------------------

def on_assigned(application, *, user):
    auto_move(application, QUALIFICATION, user=user, reason='заявка передана менеджеру', only_from=(NEW,))


def on_meeting_saved(meeting, *, user, previous_status=None):
    """Встреча назначена, состоялась или сорвалась."""
    application = meeting.application
    if application is None or meeting.is_deleted or meeting.status == previous_status:
        return
    when = f'№{meeting.pk}'
    if meeting.status == meeting.MeetingStatus.NEW:
        auto_move(application, MEETING, user=user, reason=f'назначена встреча {when}',
                  only_from=(NEW, QUALIFICATION, NO_ANSWER, BUY_LATER, THINKING, NO_SHOW))
    elif meeting.status == meeting.MeetingStatus.COMPLETED:
        auto_move(application, VISITED, user=user, reason=f'встреча {when} состоялась', only_from=BEFORE_VISIT)
    elif meeting.status == meeting.MeetingStatus.CANCELLED:
        # Клиента ещё ждут на другой встрече — рано писать, что он не пришёл
        waiting = application.meetings.filter(
            status=meeting.MeetingStatus.NEW, is_deleted=False).exclude(pk=meeting.pk).exists()
        if not waiting:
            auto_move(application, NO_SHOW, user=user, reason=f'встреча {when} не состоялась', only_from=(MEETING,))


def on_deal_changed(deal, *, user):
    """
    Сделка оформлена — «Купил», пришла первая оплата по договору — «Успешный».

    Взнос за бронь оплатой договора не считается. Если отметку об оплате
    сняли, заявка возвращается в «Купил».
    """
    application = deal.application
    if application is None or deal.status != deal.DealStatus.IN_PROGRESS:
        return
    bought = find_status(application.company_id, BOUGHT)
    if bought is None or not bought.is_active:
        # Без этапа «Купил» заявку, как и раньше, закрывает завершение сделки
        return
    paid = deal.payments.filter(payment_date__isnull=False, booking__isnull=True).exists()
    if paid:
        auto_move(application, WON, user=user, reason=f'пришла оплата по сделке №{deal.pk}')
    elif application.status == WON:
        auto_move(application, BOUGHT, user=user, reason=f'оплата по сделке №{deal.pk} отменена')
    else:
        auto_move(application, BOUGHT, user=user, reason=f'оформлена сделка №{deal.pk}')
