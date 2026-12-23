"""
Напоминания о платежах — проход каждые пять минут из планировщика.

    python manage.py send_payment_reminders
    python manage.py send_payment_reminders --dry-run   # только посчитать

Уходит только у компаний, которые включили напоминания в «Настройки → SMS»,
и только в заданные ими часы.
"""

from django.core.management.base import BaseCommand

from apps.sms.models import PaymentReminderSettings
from apps.sms.reminders import preview, send_due


class Command(BaseCommand):
    help = 'Отправляет клиентам SMS о ближайших и просроченных платежах'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Показать, сколько SMS ждёт отправки, и ничего не слать')

    def handle(self, *args, **options):
        if options['dry_run']:
            for rules in PaymentReminderSettings.objects.select_related('company'):
                plan = preview(rules)
                self.stdout.write(
                    f'{rules.company}: {"включены" if rules.is_enabled else "выключены"}; до срока {plan["before"]}, '
                    f'просрочка {plan["overdue"]}, частей SMS {plan["parts"]}, пропустим {plan["skipped_count"]}')
            return
        sent, failed = send_due()
        if sent or failed:
            self.stdout.write(f'Напоминания о платежах: отправлено {sent}, отказов {failed}')
