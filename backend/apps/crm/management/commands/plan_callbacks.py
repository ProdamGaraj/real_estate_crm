"""
Ставит задачи «Перезвонить» по заявкам, где клиент не взял трубку.

Обычно задача появляется сразу: при переходе на этап и при закрытии прежней.
Команда подбирает остальное — заявки, которые попали на этап до включения
правила, загрузкой из файла или без ответственного. Запускается планировщиком
раз в час, повторный запуск вторую задачу не ставит.

    python manage.py plan_callbacks [--dry-run]
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.crm.callbacks import CLOSED, applications_to_call, sync_callbacks
from apps.tasks.models import Task


class Command(BaseCommand):
    help = 'Ставит задачи на повторный звонок по заявкам на этапе «Недозвон»'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Только посчитать, ничего не меняя')

    def handle(self, *args, **options):
        waiting = applications_to_call().exclude(tasks__in=Task.objects.filter(
            auto_kind=Task.AutoKind.CALLBACK).exclude(status__in=CLOSED))
        if options['dry_run']:
            self.stdout.write(f'Заявок без задачи на звонок: {waiting.count()}')
            return
        created = 0
        for application in waiting.iterator(chunk_size=200):
            with transaction.atomic():
                created += sync_callbacks(application) is not None
        if created:
            self.stdout.write(self.style.SUCCESS(f'Поставлено задач на звонок: {created}'))
