"""
Распределение заявок: одна очередь на компанию.

Новая заявка из рекламы или с сайта сама находит ответственного:

1. **Группа.** Группы компании проверяются сверху вниз, заявка уходит в
   первую, чьи условия подходят (тип источника, источник, кампания, проект,
   подключение Meta). Группа без условий принимает все остальные заявки.
2. **Кто на смене.** Внутри группы — по кругу между участниками, которые
   сейчас «на смене» (кнопка в шапке). Смена закрывается сама в полночь,
   утром её включают заново. На смене никого — заявка ждёт и уходит первому,
   кто выйдет.
3. **Взял или нет.** Ответственный получает задачу «Взять в работу». Не
   начал её за отведённые минуты — заявка уходит следующему на смене. Отдать
   больше некому — тем, кто указан в настройках, ставится задача разобраться.

Заявки, заведённые вручную, остаются у автора и в очередь не попадают.
"""

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.crm.models import LeadSourceType


class DistributionSettings(models.Model):
    """Общие правила очереди компании."""

    company = models.OneToOneField(
        'permissions.Company', on_delete=models.CASCADE, related_name='distribution_settings',
        verbose_name="Компания",
    )
    take_minutes = models.PositiveSmallIntegerField(
        default=15, validators=[MinValueValidator(1), MaxValueValidator(24 * 60)],
        verbose_name="Минут, чтобы взять заявку в работу",
    )
    # Пусто — те, кто вправе передавать любые заявки компании (РОП, руководитель)
    notify = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name='+',
        verbose_name="Кому сообщать, если заявку никто не взял",
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата изменения")

    class Meta:
        verbose_name = "Настройки распределения"
        verbose_name_plural = "Настройки распределения"

    def __str__(self):
        return f'Распределение: {self.company}'


class DistributionGroup(models.Model):
    """Группа менеджеров и условия, по которым ей достаются заявки."""

    company = models.ForeignKey(
        'permissions.Company', on_delete=models.CASCADE, related_name='distribution_groups',
        verbose_name="Компания",
    )
    name = models.CharField(max_length=150, verbose_name="Название")
    order = models.PositiveIntegerField(default=0, verbose_name="Порядок проверки")
    is_active = models.BooleanField(default=True, verbose_name="Активна")
    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name='distribution_groups',
        verbose_name="Участники",
    )

    # --- Условия. Пустое условие — подходит любое значение ---
    source_types = models.JSONField(
        default=list, blank=True, verbose_name="Типы источника",
        help_text=f"Коды: {', '.join(LeadSourceType.values)}",
    )
    lead_sources = models.ManyToManyField(
        'crm.LeadSource', blank=True, related_name='+', verbose_name="Источники",
    )
    # Кампании Meta заводятся сами по первому лиду, поэтому условие — слова
    # в названии, а не выбор из списка: новая кампания с тем же словом
    # попадёт в группу без перенастройки
    campaign_keywords = models.CharField(
        max_length=500, blank=True, verbose_name="Слова в названии кампании",
        help_text="Через запятую; достаточно одного совпадения",
    )
    projects = models.ManyToManyField(
        'realty.Project', blank=True, related_name='+', verbose_name="Интересующие проекты",
    )
    meta_sources = models.ManyToManyField(
        'meta_leads.MetaLeadSource', blank=True, related_name='distribution_groups',
        verbose_name="Подключения Meta",
    )

    # Кому досталась последняя заявка по кругу
    last_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name="Последний получивший",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата изменения")

    class Meta:
        verbose_name = "Группа распределения"
        verbose_name_plural = "Группы распределения"
        ordering = ['company_id', 'order', 'id']

    def __str__(self):
        return self.name

    @property
    def keywords(self):
        return [word.strip().lower() for word in self.campaign_keywords.split(',') if word.strip()]

    def has_conditions(self):
        """Группа без условий принимает всё, что не подошло группам выше."""
        return bool(
            self.source_types or self.keywords or self.lead_sources.all()
            or self.projects.all() or self.meta_sources.all()
        )


class Shift(models.Model):
    """
    «На смене» — только в день ``date``.

    В полночь смена закрывается сама, без ночного задания: тот, кто забыл
    выключиться, не получит ночные заявки.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='duty_shift',
        verbose_name="Сотрудник",
    )
    date = models.DateField(verbose_name="На смене в этот день")
    started_at = models.DateTimeField(verbose_name="Вышел на смену")

    class Meta:
        verbose_name = "Смена"
        verbose_name_plural = "Смены"

    def __str__(self):
        return f'{self.user} — {self.date}'


class QueueEntry(models.Model):
    """Путь заявки по очереди: кому отдана, до какого времени взять, кто уже отказался."""

    class State(models.TextChoices):
        WAITING = 'WAITING', 'Ждёт, на смене никого'
        ASSIGNED = 'ASSIGNED', 'Отдана, ждём, что возьмут в работу'
        TAKEN = 'TAKEN', 'Взята в работу'
        ESCALATED = 'ESCALATED', 'Никто не взял, сообщено руководителю'
        MANUAL = 'MANUAL', 'Передана вручную'
        CLOSED = 'CLOSED', 'Заявка закрыта или удалена'

    application = models.OneToOneField(
        'crm.Application', on_delete=models.CASCADE, related_name='queue_entry', verbose_name="Заявка",
    )
    group = models.ForeignKey(
        DistributionGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='entries',
        verbose_name="Группа",
    )
    state = models.CharField(max_length=10, choices=State.choices, default=State.WAITING, verbose_name="Состояние")
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name="Кому отдана",
    )
    assigned_at = models.DateTimeField(null=True, blank=True, verbose_name="Когда отдана")
    deadline = models.DateTimeField(null=True, blank=True, verbose_name="Взять до")
    # Кому заявка уже доставалась в этот раз: по кругу второй раз не отдаём
    tried = models.JSONField(default=list, blank=True, verbose_name="Уже получали")
    task = models.ForeignKey(
        'tasks.Task', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name="Задача «Взять в работу»",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Попала в очередь")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата изменения")

    class Meta:
        verbose_name = "Заявка в очереди"
        verbose_name_plural = "Заявки в очереди"
        indexes = [models.Index(fields=['state', 'deadline'])]

    def __str__(self):
        return f'Заявка №{self.application_id}: {self.get_state_display()}'
