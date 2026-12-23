"""Обмен с 1С по всем включённым подключениям. Запускается планировщиком каждые пять минут."""

from django.core.management.base import BaseCommand

from apps.onec.models import OneCConnection
from apps.onec.services import sync


class Command(BaseCommand):
    help = 'Передаёт договоры в 1С и загружает оттуда оплаты'

    def handle(self, *args, **options):
        for connection in OneCConnection.objects.filter(is_active=True).select_related('company'):
            result = sync(connection)
            if result is None:
                self.stdout.write(f'1С, {connection.company}: предыдущий обмен ещё идёт')
                continue
            self.stdout.write(
                f"1С, {connection.company}: договоров передано {result['sent']}, отказов {result['failed']}, "
                f"оплат получено {result['payments']}")
            for problem in result['problems']:
                self.stderr.write(f'  {problem}')
