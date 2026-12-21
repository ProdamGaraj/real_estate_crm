"""
Настраивает воронку заявок по таблице заказчика «Sotuv varonkasi» (20.12.2026):
этапы, их порядок и названия, обязательные поля, задачи на повторный звонок и
причины неуспеха.

    python manage.py setup_sales_funnel            # показать, что изменится
    python manage.py setup_sales_funnel --apply    # изменить

Меняются только общесистемные записи справочника. Всё то же правится руками в
«Настройки → Заявки», поэтому повторный запуск вернёт значения из таблицы и
перепишет ручные правки этих этапов — вывод без ``--apply`` их покажет.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.crm.models import Application, ApplicationStatus, LeadOption, RejectionReason

RESPONSIBLE = 'responsible'
F = LeadOption.Field
BASE = [RESPONSIBLE, F.DESIRED_AREA, F.PAYMENT_METHOD, F.REGION, F.LEAD_QUALITY]
WARM = [*BASE, F.PURCHASE_TERM, F.CLIENT_TYPE]
FULL = [RESPONSIBLE, *F.values]

# код, название, цвет новой записи, обязательные поля
STAGES = [
    ('NEW', 'Новый лид', '#2196F3', []),
    ('IN_PROGRESS', 'Квалификация', '#FF9800', [RESPONSIBLE]),
    ('NO_ANSWER', 'Недозвон', '#FF5722', [RESPONSIBLE]),
    ('BUY_LATER', 'Купит позже', '#00BCD4', BASE),
    ('THINKING', 'Думают', '#9C27B0', WARM),
    ('MEETING_SCHEDULED', 'Назначение встречи', '#3F51B5', WARM),
    ('NO_SHOW', 'Не пришёл в офис', '#795548', []),
    ('VISITED', 'Пришёл', '#8BC34A', FULL),
    ('DEAL', 'Купил', '#4CAF50', FULL),
    ('REJECTED', 'Условно отказано', '#F44336', [RESPONSIBLE, F.LEAD_QUALITY]),
    ('JUNK', 'Неуспешный', '#9E9E9E', [RESPONSIBLE, F.LEAD_QUALITY]),
    ('CLOSED_WON', 'Успешный', '#2E7D32', FULL),
]
FINAL = ('DEAL', 'REJECTED', 'JUNK', 'CLOSED_WON')
CALLBACKS = ('NO_ANSWER',)
# Есть у нас, но нет в таблице: отключаются, если в них не осталось заявок
EXTRA = ('BOOKED', 'CLOSED_LOST')

# «Omidigan bo'ldi» — разговорное «olmaydigan bo'ldi»: передумал покупать
REASONS = [
    'Дорого', 'Купил в другом месте', 'Передумал покупать', 'Оставил заявку по ошибке',
    'Неверный номер', 'Не подошла локация', 'Нет денег', 'Без причины',
]
# Пробные записи, оставшиеся с запуска
PLACEHOLDER_REASONS = ('Причина1', 'Причина2')


class Command(BaseCommand):
    help = 'Настраивает этапы заявок, обязательные поля и причины по таблице заказчика'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Записать изменения (без ключа — только показать)')

    @transaction.atomic
    def handle(self, *args, **options):
        self.changes = 0
        self.apply = options['apply']
        for order, (code, name, color, required) in enumerate(STAGES, start=1):
            self.stage(order, code, name, color, [str(key) for key in required])
        for code in EXTRA:
            self.disable_stage(code)
        self.reasons()

        if not self.changes:
            self.stdout.write('Всё уже настроено.')
        elif self.apply:
            self.stdout.write(self.style.SUCCESS(f'Готово, изменений: {self.changes}.'))
        else:
            self.stdout.write(self.style.WARNING(
                f'Изменений: {self.changes}. Ничего не записано — повторите с ключом --apply.'))

    def note(self, line):
        self.changes += 1
        self.stdout.write(f'  {line}')

    def stage(self, order, code, name, color, required):
        own = ApplicationStatus.objects.filter(code=code, company__isnull=False).select_related('company')
        for status in own:
            self.stdout.write(self.style.WARNING(
                f'  ! У компании «{status.company}» свой этап {code} «{status.name}» — он не меняется'))
        status = ApplicationStatus.objects.filter(code=code, company__isnull=True).first()
        if status is None:
            self.note(f'+ этап «{name}» ({code}), обязательно: {", ".join(required) or "—"}')
            status = ApplicationStatus(code=code, color=color)
        wanted = {
            'name': name, 'order': order, 'is_active': True, 'is_final': code in FINAL,
            'required_fields': required, 'auto_callbacks': code in CALLBACKS,
        }
        for field, value in wanted.items():
            current = getattr(status, field)
            if current != value:
                if status.pk:
                    self.note(f'{code}: {ApplicationStatus._meta.get_field(field).verbose_name.lower()} '
                              f'{current!r} → {value!r}')
                setattr(status, field, value)
        if self.apply:
            status.save()

    def disable_stage(self, code):
        status = ApplicationStatus.objects.filter(code=code, company__isnull=True, is_active=True).first()
        if status is None:
            return
        used = Application.objects.filter(status=code, is_deleted=False).count()
        if used:
            # Отключённый этап пропадает с доски вместе со своими заявками
            self.stdout.write(self.style.WARNING(
                f'  ! Этап «{status.name}» в таблице не упомянут, но в нём {used} заявок — оставлен'))
            return
        self.note(f'этап «{status.name}» ({code}) отключается: в таблице его нет, заявок в нём тоже')
        if self.apply:
            status.is_active = False
            status.save(update_fields=['is_active'])

    def reasons(self):
        kind = RejectionReason.ReasonType.JUNK
        for name in REASONS:
            if not RejectionReason.objects.filter(company__isnull=True, name=name, reason_type=kind).exists():
                self.note(f'+ причина «{name}»')
                if self.apply:
                    RejectionReason.objects.create(name=name, reason_type=kind)
        for reason in RejectionReason.objects.filter(
                company__isnull=True, name__in=PLACEHOLDER_REASONS, is_active=True, application__isnull=True):
            self.note(f'пробная причина «{reason.name}» отключается')
            if self.apply:
                reason.is_active = False
                reason.save(update_fields=['is_active'])
