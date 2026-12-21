"""
Выгрузка задач в Excel — прямо из раздела «Задачи», с фильтрами раздела.

Сводные листы отвечают на вопросы руководителя: у кого сколько задач и в
каком состоянии, кто ставит задачи и доводятся ли они до конца, сколько
закрыто с опозданием.
"""

from apps.common import employee_name
from apps.crm.exports import CLIENT, NUMBER, TOTAL_COUNT, primary_phone, phones_prefetch
from apps.table_export import Column, Summary, TableExport, count, grouped, local_date, share, tr

from .models import Task

STATUS = {
    Task.TaskStatus.NEW: tr('Новая', 'New', 'Yangi'),
    Task.TaskStatus.IN_PROGRESS: tr('В работе', 'In progress', 'Jarayonda'),
    Task.TaskStatus.REVIEW: tr('На проверке', 'In review', 'Tekshiruvda'),
    Task.TaskStatus.BLOCKED: tr('Заблокирована', 'Blocked', 'Bloklangan'),
    Task.TaskStatus.COMPLETED: tr('Завершена', 'Completed', 'Bajarilgan'),
    Task.TaskStatus.CANCELLED: tr('Отменена', 'Cancelled', 'Bekor qilingan'),
}
PRIORITY = {
    Task.TaskPriority.LOW: tr('Низкий', 'Low', 'Past'),
    Task.TaskPriority.NORMAL: tr('Обычный', 'Normal', 'Oddiy'),
    Task.TaskPriority.HIGH: tr('Высокий', 'High', 'Yuqori'),
    Task.TaskPriority.URGENT: tr('Срочный', 'Urgent', 'Shoshilinch'),
}
ASSIGNEE = tr('Исполнитель', 'Assignee', 'Ijrochi')
CREATOR = tr('Постановщик', 'Created by', "Topshiriq bergan")

DONE = Task.TaskStatus.COMPLETED
CLOSED = (Task.TaskStatus.COMPLETED, Task.TaskStatus.CANCELLED)


def overdue(task):
    return task.is_overdue


def status_count(status):
    return count(STATUS[status], lambda task: task.status == status)


MEASURES = [
    count(TOTAL_COUNT),
    count(tr('Открытых', 'Open', 'Ochiq'), lambda task: task.status not in CLOSED),
    status_count(Task.TaskStatus.NEW),
    status_count(Task.TaskStatus.IN_PROGRESS),
    status_count(Task.TaskStatus.REVIEW),
    status_count(Task.TaskStatus.BLOCKED),
    status_count(Task.TaskStatus.COMPLETED),
    status_count(Task.TaskStatus.CANCELLED),
    count(tr('Просрочено сейчас', 'Overdue now', "Hozir muddati o'tgan"), overdue),
    count(tr('Завершено с опозданием', 'Completed late', 'Kechikib bajarilgan'),
          lambda task: task.status == DONE and task.completed_with_delay),
    share(tr('Завершено, %', 'Completed, %', 'Bajarilgan, %'), lambda task: task.status == DONE),
]


def summary(key, title, by, order='count', measures=None):
    return Summary(key, title, lambda objects, ctx: grouped(objects, by, measures or MEASURES, ctx['lang'], order=order))


TASKS_EXPORT = TableExport(
    name='tasks',
    resource='TASK',
    columns=[
        Column('id', NUMBER, lambda task, ctx: task.id),
        Column('title', tr('Задача', 'Task', 'Vazifa'), lambda task, ctx: task.title),
        Column('status', tr('Статус', 'Status', 'Holat'), lambda task, ctx: STATUS.get(task.status, task.status)),
        Column('priority', tr('Приоритет', 'Priority', 'Muhimlik'),
               lambda task, ctx: PRIORITY.get(task.priority, task.priority)),
        Column('assignee', ASSIGNEE, lambda task, ctx: employee_name(task.assignee)),
        Column('creator', CREATOR, lambda task, ctx: employee_name(task.creator)),
        Column('deadline', tr('Срок', 'Deadline', 'Muddat'), lambda task, ctx: task.deadline),
        Column('overdue', tr('Просрочена', 'Overdue', "Muddati o'tgan"), lambda task, ctx: overdue(task)),
        Column('client', CLIENT, lambda task, ctx: task.client.full_name if task.client else ''),
        Column('application', tr('№ заявки', 'Lead No.', 'Ariza №'), lambda task, ctx: task.application_id),
        Column('created_at', tr('Создана', 'Created', 'Yaratilgan'), lambda task, ctx: task.created_at),
        Column('completed_at', tr('Дата завершения', 'Completed on', 'Bajarilgan sana'),
               lambda task, ctx: task.completed_at),
        Column('client_phone', tr('Телефон клиента', 'Client phone', 'Mijoz telefoni'),
               lambda task, ctx: primary_phone(task.client), default=False),
        Column('description', tr('Описание', 'Description', 'Tavsif'), lambda task, ctx: task.description, default=False),
        Column('started_at', tr('Начата', 'Started', 'Boshlangan'), lambda task, ctx: task.started_at, default=False),
        Column('completed_with_delay', tr('С опозданием', 'Late', 'Kechikkan'),
               lambda task, ctx: task.completed_with_delay, default=False),
        Column('department', tr('Отдел', 'Department', "Bo'lim"),
               lambda task, ctx: task.department.name if task.department else '', default=False),
        Column('estimated_hours', tr('Оценка, ч', 'Estimate, h', 'Baholash, soat'),
               lambda task, ctx: task.estimated_hours, default=False),
        Column('actual_hours', tr('Факт, ч', 'Actual, h', 'Haqiqiy, soat'),
               lambda task, ctx: task.actual_hours, default=False),
        Column('tags', tr('Метки', 'Tags', 'Teglar'), lambda task, ctx: task.tags, default=False),
        Column('parent_task', tr('Родительская задача', 'Parent task', 'Asosiy vazifa'),
               lambda task, ctx: task.parent_task_id, default=False),
    ],
    summaries=[
        summary('by_assignee', tr('По исполнителям', 'By assignee', "Ijrochilar bo'yicha"),
                [(ASSIGNEE, lambda task: employee_name(task.assignee))]),
        summary('by_creator', tr('По постановщикам', 'By creator', "Topshiriq beruvchilar bo'yicha"),
                [(CREATOR, lambda task: employee_name(task.creator))]),
        summary('by_status', tr('По статусам', 'By status', "Holatlar bo'yicha"),
                [(tr('Статус', 'Status', 'Holat'), lambda task: task.status, STATUS.get)],
                measures=[count(TOTAL_COUNT), count(tr('Просрочено сейчас', 'Overdue now', "Hozir muddati o'tgan"), overdue)]),
        summary('by_priority', tr('По приоритетам', 'By priority', "Muhimlik bo'yicha"),
                [(tr('Приоритет', 'Priority', 'Muhimlik'), lambda task: task.priority, PRIORITY.get)]),
        summary('by_deadline', tr('По срокам', 'By deadline', "Muddatlar bo'yicha"),
                [(tr('Срок', 'Deadline', 'Muddat'), lambda task: local_date(task.deadline))], order='key'),
    ],
    # Комментарии, наблюдатели и подзадачи из списка файлу не нужны
    prepare=lambda queryset: queryset.prefetch_related(None).select_related(
        'creator', 'assignee', 'department', 'client',
    ).prefetch_related(phones_prefetch('client__')),
)
