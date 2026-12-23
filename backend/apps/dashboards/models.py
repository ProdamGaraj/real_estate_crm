"""
Настраиваемые дашборды.

Что показывать на дашборде, решает сам сотрудник: доски (вкладки) и виджеты
на них хранятся одним JSON у пользователя. Пока сотрудник ничего не менял,
записи нет, и он видит доски по умолчанию — шаблон компании для его роли
или встроенный набор (см. ``presets.py``). Так правка шаблона
администратором доходит до всех, кто свой дашборд не настраивал.

Состав JSON описан и проверяется в ``config.py``; данные виджетов считает
``engine.py`` по каталогу ``catalog.py``.
"""

from django.conf import settings
from django.db import models


class DashboardLayout(models.Model):
    """Доски одного сотрудника."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='dashboard_layout', verbose_name="Сотрудник",
    )
    boards = models.JSONField(default=list, verbose_name="Доски")
    active_board = models.CharField(max_length=40, blank=True, verbose_name="Открытая доска")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Изменено")

    class Meta:
        verbose_name = "Дашборд сотрудника"
        verbose_name_plural = "Дашборды сотрудников"

    def __str__(self):
        return f"Дашборд {self.user}"


class DashboardTemplate(models.Model):
    """
    Доска-образец компании.

    Администратор сохраняет настроенную доску как шаблон и назначает ролям:
    сотрудник с такой ролью, ещё не настраивавший дашборд, видит её по
    умолчанию, остальные могут добавить её себе из списка шаблонов.
    """
    company = models.ForeignKey(
        'permissions.Company', on_delete=models.CASCADE, null=True, blank=True,
        related_name='dashboard_templates', verbose_name="Компания",
    )
    name = models.CharField(max_length=120, verbose_name="Название")
    board = models.JSONField(default=dict, verbose_name="Доска")
    roles = models.ManyToManyField(
        'permissions.Role', blank=True, related_name='dashboard_templates',
        verbose_name="Роли, которым доска по умолчанию",
    )
    order = models.PositiveIntegerField(default=0, verbose_name="Порядок")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Кем создан",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создан")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Изменён")

    class Meta:
        verbose_name = "Шаблон дашборда"
        verbose_name_plural = "Шаблоны дашборда"
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class ConversionSettings(models.Model):
    """
    Пороги цветов отчёта «Конверсия» у компании.

    ``{доля: {'warn': 5, 'good': 10}}``; чего здесь нет — по начальным
    порогам из ``conversion.py``. Без компании — настройка системного
    администратора, который ни к одной компании не привязан.
    """
    company = models.OneToOneField(
        'permissions.Company', on_delete=models.CASCADE, null=True, blank=True,
        related_name='conversion_settings', verbose_name="Компания",
    )
    thresholds = models.JSONField(default=dict, blank=True, verbose_name="Пороги")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+', verbose_name="Кем изменено",
    )
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Изменено")

    class Meta:
        verbose_name = "Настройки отчёта «Конверсия»"
        verbose_name_plural = "Настройки отчёта «Конверсия»"

    def __str__(self):
        return f"Конверсия: {self.company or 'без компании'}"
