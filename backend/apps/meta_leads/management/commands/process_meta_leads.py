"""
Повторная обработка лидов Meta, которые не удалось забрать сразу.

Обычно лид становится заявкой в момент уведомления. Сюда попадают те, у
кого это не вышло: Meta не ответила, истёк токен, лидов пришло слишком
много за раз. Запускается планировщиком каждые пять минут; если таких
лидов нет, команда молча завершается.
"""

from django.core.management.base import BaseCommand

from apps.meta_leads.models import MetaLead
from apps.meta_leads.services import due_leads, process_lead


class Command(BaseCommand):
    help = 'Повторно обрабатывает лиды Meta, которые не удалось забрать сразу'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=200,
                            help='Сколько лидов обработать за запуск (по умолчанию 200).')

    def handle(self, *args, limit, **options):
        ids = list(due_leads().values_list('id', flat=True)[:limit])
        if not ids:
            return
        tried = []
        for lead_id in ids:
            tried.append(lead_id)
            if not process_lead(lead_id):
                break
        left = MetaLead.objects.filter(pk__in=tried, status=MetaLead.Status.PENDING).count()
        self.stdout.write(f'Лиды Meta: в очереди {len(ids)}, обработано {len(tried) - left}, '
                          f'отложено {left}')
