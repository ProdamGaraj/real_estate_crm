"""
Передача заявок другому менеджеру.

Право — «Назначение» у заявок: с областью «свои» менеджер отдаёт свою заявку,
с областью «компания» руководитель перераспределяет любые, в том числе те, у
которых ответственного ещё нет.

Вместе с заявкой уходят открытые задачи и назначенные встречи прежнего
ответственного: иначе звонить и встречать клиента продолжал бы тот, кто
заявку уже отдал.
"""

from django.contrib.auth import get_user_model
from django.db import transaction

from apps.common import employee_name
from permissions.backends import can_user_perform_action

from .funnel import on_assigned
from .models import ApplicationLog, Meeting, MeetingLog


def assignees(company_id):
    """Действующие сотрудники компании."""
    return get_user_model().objects.filter(
        is_active=True, profile__is_active=True, profile__is_deleted=False, profile__company_id=company_id,
    ).order_by('first_name', 'last_name', 'username')


def find_assignee(company_id, user_id):
    return assignees(company_id).filter(pk=user_id).first()


def can_transfer(user, application):
    return can_user_perform_action(user, 'ASSIGN', 'APPLICATION', obj=application)


def move_related(application, previous, assignee, *, user):
    """Открытые задачи и встречи прежнего ответственного — новому."""
    from apps.tasks.models import Task, TaskLog

    if previous is None:
        return
    closed = (Task.TaskStatus.COMPLETED, Task.TaskStatus.CANCELLED)
    for task in Task.objects.filter(application=application, assignee=previous).exclude(status__in=closed):
        task.assignee = assignee
        task.save(update_fields=['assignee', 'updated_at'])
        TaskLog.objects.create(
            task=task, user=user, action='Задача передана вместе с заявкой',
            old_value={'assignee': employee_name(previous)}, new_value={'assignee': employee_name(assignee)},
        )
    for meeting in Meeting.objects.filter(
            application=application, executor=previous, status=Meeting.MeetingStatus.NEW, is_deleted=False):
        meeting.executor = assignee
        meeting.save(update_fields=['executor', 'updated_at'])
        MeetingLog.objects.create(
            meeting=meeting, user=user,
            action=f'Встреча передана вместе с заявкой: {employee_name(previous)} → {employee_name(assignee)}.')


@transaction.atomic
def transfer(application, assignee, *, user):
    """Назначает нового ответственного. False — он и так ведёт эту заявку."""
    previous = application.created_by
    if previous == assignee:
        return False
    application.created_by = assignee
    application.save(update_fields=['created_by', 'updated_at'])
    after_transfer(application, previous, assignee, user=user)
    return True


def after_transfer(application, previous, assignee, *, user):
    ApplicationLog.objects.create(
        application=application, user=user,
        action=f'Заявка передана: {employee_name(previous) if previous else "без ответственного"} '
               f'→ {employee_name(assignee)}.',
    )
    move_related(application, previous, assignee, user=user)
    status_before = application.status
    on_assigned(application, user=user)
    if application.status == status_before:
        # Этап прежний, но теперь есть кому звонить
        from .callbacks import sync_callbacks
        sync_callbacks(application, user=user)


def transfer_many(queryset, assignee_id, *, user):
    """
    Передаёт заявки пачкой: руководитель раздаёт новые лиды.

    Возвращает (сколько передано, номера, на которые нет права).
    """
    moved, denied = 0, []
    for application in queryset.select_related('created_by', 'client'):
        assignee = find_assignee(application.company_id, assignee_id)
        if assignee is None or not can_transfer(user, application):
            denied.append(application.pk)
            continue
        moved += transfer(application, assignee, user=user)
    return moved, denied


