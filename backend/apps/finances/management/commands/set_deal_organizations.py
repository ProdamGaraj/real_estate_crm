"""
Проставляет организацию сделкам, у которых её ещё нет, по дате договора.

Без ``--apply`` только показывает, что будет сделано. Уже указанную
организацию не меняет. Договоры, переведённые с одной организации на
другую, правятся в карточке сделки: для них нужны номер прежнего договора
и дата перевода.
"""

from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.deals.models import Deal
from apps.finances.models import Organization


class Command(BaseCommand):
    help = 'Проставляет организацию сделкам по дате договора'

    def add_arguments(self, parser):
        parser.add_argument('--company', type=int, required=True, help='ID компании')
        parser.add_argument('--split-date', type=date.fromisoformat, required=True,
                            help='С этой даты договоры заключает новая организация (ГГГГ-ММ-ДД)')
        parser.add_argument('--before-inn', required=True, help='ИНН организации до этой даты')
        parser.add_argument('--from-inn', required=True, help='ИНН организации с этой даты')
        parser.add_argument('--apply', action='store_true', help='Записать изменения')

    def _organization(self, company, inn):
        found = Organization.objects.filter(company_id=company, inn=inn).first()
        if found is None:
            raise CommandError(f'Организации с ИНН {inn} нет: заведите её в «Настройки → Финансы».')
        return found

    def handle(self, *args, **options):
        before = self._organization(options['company'], options['before_inn'])
        after = self._organization(options['company'], options['from_inn'])
        deals = Deal.objects.filter(company_id=options['company'], organization__isnull=True)
        groups = [(before, deals.filter(contract_date__lt=options['split_date'])),
                  (after, deals.filter(contract_date__gte=options['split_date']))]
        undated = deals.filter(contract_date__isnull=True).count()
        for organization, queryset in groups:
            count = queryset.update(organization=organization) if options['apply'] else queryset.count()
            self.stdout.write(f'{organization}: {count}')
        self.stdout.write(f'Без даты договора, пропущено: {undated}')
        if not options['apply']:
            self.stdout.write('Пробный запуск. Чтобы записать, добавьте --apply.')
