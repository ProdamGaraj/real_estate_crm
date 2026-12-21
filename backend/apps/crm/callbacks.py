"""
Повторные звонки тем, кто не взял трубку.

Правило заказчика (таблица «Sotuv varonkasi», этап «Недозвон»): три дня звонить
каждый день, затем неделю — через день, дальше так же растягивая. Точных
сроков после десятого дня в таблице нет, поэтому принято: три звонка раз в
четыре дня, затем раз в неделю, и через три месяца попытки прекращаются.

CRM держит одну открытую задачу на заявку: следующая ставится, когда закрыта
прежняя. Невыполненная остаётся просроченной и видна на доске — вторая поверх
неё только спрятала бы первую. Заявка ушла с этапа — открытая задача
отменяется сама.

Правило включается у статуса («Ставить задачи на повторный звонок») и
работает на любом этапе, где включено.
"""

from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.tasks.models import Task, TaskLog

from .models import Application

# На какой день от попадания на этап звонить
FIRST_DAYS = (1, 2, 3, 5, 7, 9, 13, 17, 21)
THEN_EVERY = 7
LAST_DAY = 90
CALL_DAYS = (*FIRST_DAYS, *range(FIRST_DAYS[-1] + THEN_EVERY, LAST_DAY + 1, THEN_EVERY))
# Срок задачи — конец рабочего дня
DEADLINE = time(18, 0)

CLOSED = (Task.TaskStatus.COMPLETED, Task.TaskStatus.CANCELLED)


def next_call(started, after):
    """Ближайший день звонка позже ``after`` и его номер по счёту, либо None."""
    for number, day in enumerate(CALL_DAYS, start=1):
        date = started + timedelta(days=day)
        if date > after:
            return date, number
    return None


def _tasks(application):
    return Task.objects.filter(application=application, auto_kind=Task.AutoKind.CALLBACK)


def _cancel_open(application, user):
    for task in _tasks(application).exclude(status__in=CLOSED):
        previous = task.status
        task.status = Task.TaskStatus.CANCELLED
        task.save(update_fields=['status', 'updated_at'])
        TaskLog.objects.create(
            task=task, user=user, action='Задача отменена: заявка ушла с этапа, звонить больше не нужно',
            old_value={'status': previous}, new_value={'status': task.status},
        )


def sync_callbacks(application, *, user=None):
    """Приводит задачи на звонок в соответствие с этапом заявки."""
    from .funnel import find_status

    # Отмена стоит одного запроса; без открытых задач справочник не читаем
    status = find_status(application.company_id, application.status)
    if application.is_deleted or status is None or not status.auto_callbacks:
        _cancel_open(application, user)
        return None

    responsible = application.created_by
    if responsible is None or application.company_id is None:
        # Звонить некому: задача появится, когда заявку передадут менеджеру
        return None
    if _tasks(application).exclude(status__in=CLOSED).exists():
        return None

    today = timezone.localdate()
    since = application.status_changed_at or application.updated_at
    started = timezone.localtime(since).date()
    done = _tasks(application).filter(status__in=CLOSED, created_at__gte=since).order_by('-updated_at').first()
    last = timezone.localtime(done.completed_at or done.updated_at).date() if done else started
    # Пропущенные дни не догоняем пачкой: ближайший звонок — не раньше сегодня
    planned = next_call(started, max(last, today - timedelta(days=1)))
    if planned is None:
        return None
    date, number = planned

    client = application.client
    phone = client.phone_numbers.order_by('-is_primary', 'id').values_list('phone_number', flat=True).first()
    task = Task.objects.create(
        title=f'Перезвонить: {client.full_name or phone or f"заявка №{application.pk}"}'[:255],
        description=(
            f'Клиент не взял трубку. Попытка {number}.'
            + (f'\nТелефон: {phone}' if phone else '')
            + '\nДозвонились — переведите заявку на следующий этап, и новые задачи ставиться не будут.'
        ),
        auto_kind=Task.AutoKind.CALLBACK,
        creator=responsible, assignee=responsible,
        company_id=application.company_id,
        department=getattr(getattr(responsible, 'profile', None), 'department', None),
        application=application, client=client,
        deadline=timezone.make_aware(datetime.combine(date, DEADLINE)),
    )
    TaskLog.objects.create(task=task, user=user, action='Задача поставлена автоматически: клиент не взял трубку')
    return task


def applications_to_call():
    """Заявки на этапах, где включены повторные звонки."""
    from .models import ApplicationStatus

    condition = Q(pk__in=[])
    for status in ApplicationStatus.objects.filter(auto_callbacks=True):
        if status.company_id is not None:
            condition |= Q(status=status.code, company_id=status.company_id)
        else:
            # Общесистемный статус не действует там, где у компании свой с этим кодом
            own = ApplicationStatus.objects.filter(code=status.code, company__isnull=False).values('company_id')
            condition |= Q(status=status.code) & ~Q(company_id__in=own)
    return Application.objects.filter(
        condition, is_deleted=False, created_by__isnull=False, company__isnull=False,
    ).select_related('client', 'created_by__profile__department')
