"""
Очередь заявок: в какую группу, кому, когда передать дальше.

Точки входа:

* ``route_new`` — новая заявка из рекламы или с сайта (вызывают источники);
* ``set_shift`` — сотрудник вышел на смену или ушёл с неё (кнопка в шапке);
* ``tick`` — раз в минуту из планировщика: раздать ждущие заявки и передать
  дальше те, что не взяли вовремя.

Все решения записываются в журнал заявки — по нему видно, почему она у
этого менеджера.
"""

import logging
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.common import employee_name
from apps.crm.models import Application, ApplicationLog
from apps.tasks.models import Task, TaskLog

from .models import DistributionGroup, DistributionSettings, QueueEntry, Shift

logger = logging.getLogger('apps.distribution')

User = get_user_model()
State = QueueEntry.State

# Начал задачу «Взять в работу» (или сразу выполнил) — значит, взял заявку
TAKEN_STATUSES = (Task.TaskStatus.IN_PROGRESS, Task.TaskStatus.REVIEW, Task.TaskStatus.COMPLETED)
CLOSED_TASK = (Task.TaskStatus.COMPLETED, Task.TaskStatus.CANCELLED)
CLOSED_APPLICATION = (
    Application.ApplicationStatusChoices.CLOSED_WON,
    Application.ApplicationStatusChoices.CLOSED_LOST,
)
# Сколько времени у руководителя на заявку, которую никто не взял
UNTAKEN_TASK_HOURS = 1


def settings_for(company_id):
    settings, _ = DistributionSettings.objects.get_or_create(company_id=company_id)
    return settings


def active_users():
    return User.objects.filter(is_active=True, profile__is_active=True, profile__is_deleted=False)


# ─────────────────────────── смена ───────────────────────────

def on_shift_ids(user_ids):
    """Кто из перечисленных сегодня на смене: вчерашняя смена в полночь закрылась сама."""
    return set(Shift.objects.filter(user_id__in=list(user_ids), date=timezone.localdate())
               .values_list('user_id', flat=True))


def is_on_shift(user):
    return bool(on_shift_ids([user.pk]))


def is_participant(user):
    company_id = getattr(getattr(user, 'profile', None), 'company_id', None)
    return company_id is not None and DistributionGroup.objects.filter(
        company_id=company_id, is_active=True, participants=user,
    ).exists()


def set_shift(user, on):
    """Вышел на смену — ему сразу достаются заявки, которые ждали; ушёл — новые не придут."""
    if on:
        Shift.objects.update_or_create(
            user=user, defaults={'date': timezone.localdate(), 'started_at': timezone.now()},
        )
        company_id = getattr(getattr(user, 'profile', None), 'company_id', None)
        if company_id is not None:
            distribute_waiting(company_id)
    else:
        Shift.objects.filter(user=user).delete()


# ─────────────────────────── группа ───────────────────────────

def groups_for(company_id):
    return (DistributionGroup.objects.filter(company_id=company_id, is_active=True)
            .prefetch_related('lead_sources', 'projects', 'meta_sources').order_by('order', 'id'))


def matches(group, application, meta_source=None):
    """Подходит ли заявка под условия группы: все заданные условия сразу, внутри условия — любое значение."""
    if group.source_types and application.source not in group.source_types:
        return False
    lead_sources = {row.pk for row in group.lead_sources.all()}
    if lead_sources and application.lead_source_id not in lead_sources:
        return False
    keywords = group.keywords
    if keywords:
        campaign = application.precise_source.name if application.precise_source_id else ''
        text = f'{campaign} {application.utm_campaign}'.lower()
        if not any(word in text for word in keywords):
            return False
    projects = {row.pk for row in group.projects.all()}
    if projects and not projects & set(application.interested_projects.values_list('pk', flat=True)):
        return False
    meta_sources = {row.pk for row in group.meta_sources.all()}
    if meta_sources and (meta_source is None or meta_source.pk not in meta_sources):
        return False
    return True


def match_group(application, meta_source=None):
    """Первая сверху группа, чьи условия подходят."""
    return next((group for group in groups_for(application.company_id)
                 if matches(group, application, meta_source)), None)


def candidates(group, exclude=()):
    """Участники группы на смене, по кругу — в порядке учётных записей."""
    users = list(active_users().filter(profile__company_id=group.company_id, distribution_groups=group)
                 .exclude(pk__in=list(exclude)).select_related('profile').order_by('id'))
    on_shift = on_shift_ids(user.pk for user in users)
    return [user for user in users if user.pk in on_shift]


def own_manager(application, group):
    """
    Менеджер, который уже ведёт этого клиента, — если он в группе и на смене.

    Иначе одному клиенту звонили бы двое. Не на смене — заявка идёт по
    общим правилам: ждать его клиент не должен.
    """
    previous = (Application.objects
                .filter(client_id=application.client_id, company_id=application.company_id,
                        is_deleted=False, created_by__isnull=False)
                .exclude(pk=application.pk).order_by('-created_at')
                .values_list('created_by_id', flat=True).first())
    if previous is None:
        return None
    user = active_users().filter(pk=previous, profile__company_id=group.company_id,
                                 distribution_groups=group).select_related('profile').first()
    return user if user is not None and is_on_shift(user) else None


# ─────────────────────────── выдача ───────────────────────────

def _log(application, action):
    ApplicationLog.objects.create(application=application, user=None, action=action)


def _local_time(moment):
    return timezone.localtime(moment).strftime('%H:%M')


def _cancel_take_task(entry, reason):
    task = entry.task
    if task is None or task.status in CLOSED_TASK:
        return
    previous = task.status
    task.status = Task.TaskStatus.CANCELLED
    task.save(update_fields=['status', 'updated_at'])
    TaskLog.objects.create(task=task, user=None, action=f'Задача отменена: {reason}',
                           old_value={'status': previous}, new_value={'status': task.status})


def give(entry, user, *, reason):
    """Отдаёт заявку сотруднику и ставит ему задачу «Взять в работу» со сроком."""
    from apps.crm.callbacks import sync_callbacks
    from apps.crm.transfer import move_related

    application = entry.application
    previous = application.created_by
    minutes = settings_for(application.company_id).take_minutes
    now = timezone.now()
    deadline = now + timedelta(minutes=minutes)

    _cancel_take_task(entry, f'заявка передана — {employee_name(user)}')
    application.created_by = user
    application.save(update_fields=['created_by', 'updated_at'])
    # Этап не трогаем: «Новая» остаётся новой, пока менеджер её не взял.
    # Открытые задачи и встречи прежнего получателя уходят новому
    if previous is not None and previous != user:
        move_related(application, previous, user, user=None)
    client = application.client
    if client.created_by_id is None:
        client.created_by = user
        client.save(update_fields=['created_by', 'updated_at'])

    phone = client.phone_numbers.order_by('-is_primary', 'id').values_list('phone_number', flat=True).first()
    task = Task.objects.create(
        title=f'Взять в работу: {client.full_name or phone or f"заявка №{application.pk}"}'[:255],
        description=(
            f'Новая заявка №{application.pk}.'
            + (f'\nТелефон: {phone}' if phone else '')
            + f'\nНажмите «Начать» до {_local_time(deadline)}: иначе заявка уйдёт следующему на смене.'
        ),
        auto_kind=Task.AutoKind.TAKE,
        priority=Task.TaskPriority.HIGH,
        creator=user, assignee=user,
        company_id=application.company_id,
        department=getattr(getattr(user, 'profile', None), 'department', None),
        application=application, client=client,
        deadline=deadline,
    )
    TaskLog.objects.create(task=task, user=None, action='Задача поставлена автоматически: заявка из очереди')

    entry.assignee = user
    entry.assigned_at = now
    entry.deadline = deadline
    entry.state = State.ASSIGNED
    entry.task = task
    if user.pk not in entry.tried:
        entry.tried = [*entry.tried, user.pk]
    entry.save()

    group_name = entry.group.name if entry.group else '—'
    _log(application, f'Распределение (группа «{group_name}»): заявка отдана — {employee_name(user)}, '
                      f'{reason}. Взять в работу до {_local_time(deadline)}.')
    sync_callbacks(application)
    return task


def give_in_turn(entry, users, *, reason):
    """Следующему по кругу из ``users`` (все — на смене)."""
    group = entry.group
    last_id = group.last_assignee_id or 0
    chosen = next((user for user in users if user.pk > last_id), users[0])
    group.last_assignee = chosen
    group.save(update_fields=['last_assignee', 'updated_at'])
    return give(entry, chosen, reason=reason)


def _locked_group(group_id):
    # Блокировка выстраивает одновременные заявки: иначе две подряд
    # достались бы одному менеджеру
    return DistributionGroup.objects.select_for_update().get(pk=group_id)


@transaction.atomic
def route_new(application, *, meta_source=None):
    """
    Новая заявка без ответственного — в очередь своей группы.

    Возвращает запись очереди или None, если подходящей группы нет: тогда
    заявку передаёт руководитель, как раньше.
    """
    if application.created_by_id or application.company_id is None:
        return None
    if QueueEntry.objects.filter(application=application).exists():
        return None
    group = match_group(application, meta_source)
    if group is None:
        _log(application, 'Распределение: подходящей группы нет — заявку передаст руководитель.')
        return None

    group = _locked_group(group.pk)
    entry = QueueEntry.objects.create(application=application, group=group)
    own = own_manager(application, group)
    if own is not None:
        give(entry, own, reason='клиент уже работает с этим менеджером')
        return entry
    users = candidates(group)
    if not users:
        _log(application, f'Распределение (группа «{group.name}»): на смене никого нет — '
                          f'заявка ждёт и уйдёт первому, кто выйдет на смену.')
        return entry
    give_in_turn(entry, users, reason='по очереди')
    return entry


# ─────────────────────────── планировщик ───────────────────────────

def _still_queued(entry):
    """
    Сверяет запись очереди с самой заявкой. False — очередь заявкой больше
    не занимается: её закрыли, передали вручную или уже взяли в работу.
    """
    application = entry.application
    if application.is_deleted or application.status in CLOSED_APPLICATION:
        entry.state = State.CLOSED
    elif entry.state == State.WAITING and application.created_by_id is not None:
        entry.state = State.MANUAL
    elif entry.state == State.ASSIGNED and application.created_by_id != entry.assignee_id:
        entry.state = State.MANUAL
    elif entry.state == State.ASSIGNED and entry.task is not None and (
            entry.task.status in TAKEN_STATUSES or entry.task.started_at is not None):
        entry.state = State.TAKEN
    else:
        return True
    entry.deadline = None
    entry.save(update_fields=['state', 'deadline', 'updated_at'])
    return False


def notify_users(company_id):
    """Кому сообщать: из настроек, а если там пусто — тем, кто вправе передавать любые заявки компании."""
    chosen = list(settings_for(company_id).notify.filter(pk__in=active_users().values('pk')))
    if chosen:
        return chosen
    return list(active_users().filter(
        profile__company_id=company_id,
        profile__roles__is_active=True,
        profile__roles__permissions__resource='APPLICATION',
        profile__roles__permissions__action='ASSIGN',
        profile__roles__permissions__scope__in=('COMPANY', 'SYSTEM'),
    ).distinct().order_by('id'))


def escalate(entry, minutes):
    """Отдать больше некому: заявка остаётся у текущего, руководителю — задача."""
    application = entry.application
    entry.state = State.ESCALATED
    entry.deadline = None
    entry.save(update_fields=['state', 'deadline', 'updated_at'])
    holder = employee_name(entry.assignee) if entry.assignee else 'никого'
    client = application.client
    leaders = notify_users(application.company_id)
    for leader in leaders:
        task = Task.objects.create(
            title=f'Заявку никто не взял: {client.full_name or f"заявка №{application.pk}"}'[:255],
            description=(f'Заявку №{application.pk} не взяли в работу за {minutes} мин, на смене больше '
                         f'некому её отдать. Сейчас у: {holder}. Передайте её или напомните.'),
            auto_kind=Task.AutoKind.UNTAKEN,
            priority=Task.TaskPriority.URGENT,
            creator=leader, assignee=leader,
            company_id=application.company_id,
            department=getattr(getattr(leader, 'profile', None), 'department', None),
            application=application, client=client,
            deadline=timezone.now() + timedelta(hours=UNTAKEN_TASK_HOURS),
        )
        TaskLog.objects.create(task=task, user=None, action='Задача поставлена автоматически: заявку никто не взял')
    who = ', '.join(employee_name(leader) for leader in leaders) or 'никому: в настройках никто не указан'
    _log(application, f'Распределение: заявку не взяли за {minutes} мин, отдать больше некому — '
                      f'заявка остаётся у: {holder}. Задача поставлена: {who}.')


def distribute_waiting(company_id=None):
    """Раздаёт заявки, ждавшие, пока кто-нибудь выйдет на смену. Возвращает, сколько роздано."""
    pending = QueueEntry.objects.filter(state=State.WAITING, group__isnull=False)
    if company_id is not None:
        pending = pending.filter(application__company_id=company_id)
    given = 0
    for entry_id in pending.order_by('created_at', 'id').values_list('pk', flat=True):
        with transaction.atomic():
            entry = (QueueEntry.objects.select_for_update().select_related('application', 'task')
                     .filter(pk=entry_id, state=State.WAITING).first())
            if entry is None or entry.group_id is None or not _still_queued(entry):
                continue
            entry.group = _locked_group(entry.group_id)
            users = candidates(entry.group)
            if not users:
                continue
            give_in_turn(entry, users, reason='по очереди, заявка ждала выхода на смену')
            given += 1
    return given


def pass_on_overdue(now=None):
    """Передаёт дальше заявки, которые не взяли в работу вовремя. Возвращает (передано, сообщено)."""
    now = now or timezone.now()
    passed = escalated = 0
    overdue = QueueEntry.objects.filter(state=State.ASSIGNED, deadline__lte=now)
    for entry_id in overdue.order_by('deadline', 'id').values_list('pk', flat=True):
        with transaction.atomic():
            entry = (QueueEntry.objects.select_for_update()
                     .select_related('application__client', 'task', 'assignee')
                     .filter(pk=entry_id, state=State.ASSIGNED, deadline__lte=now).first())
            if entry is None or not _still_queued(entry):
                continue
            minutes = settings_for(entry.application.company_id).take_minutes
            if entry.group_id is None:
                escalate(entry, minutes)
                escalated += 1
                continue
            entry.group = _locked_group(entry.group_id)
            users = candidates(entry.group, exclude=entry.tried)
            if users:
                holder = employee_name(entry.assignee) if entry.assignee else 'прежний получатель'
                give_in_turn(entry, users, reason=f'{holder} не взял(а) её за {minutes} мин')
                passed += 1
            else:
                escalate(entry, minutes)
                escalated += 1
    return passed, escalated


def mark_taken():
    """
    Отмечает взятыми заявки, чью задачу уже начали.

    Иначе до конца срока они числились бы в «ждут, что возьмут» на вкладке
    настроек. На решения очереди это не влияет: перед передачей дальше
    проверка повторяется.
    """
    started = Q(task__started_at__isnull=False) | Q(task__status__in=TAKEN_STATUSES)
    return QueueEntry.objects.filter(started, state=State.ASSIGNED).update(
        state=State.TAKEN, deadline=None, updated_at=timezone.now())


def tick():
    """Проход планировщика: сначала ждущие, затем просроченные."""
    mark_taken()
    given = distribute_waiting()
    passed, escalated = pass_on_overdue()
    return given, passed, escalated
