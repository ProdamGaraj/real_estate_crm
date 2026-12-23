"""
Обмен с 1С.

Договор и график создаются в CRM и передаются в 1С; оплаты вносятся только
в 1С, и CRM их забирает. ``OneCConnection`` — доступ и состояние обмена,
``OneCDeal`` — что и когда передано по каждой сделке. Сами поступления —
``finances.Receipt``.
"""

from django.conf import settings
from django.db import models

from permissions.crypto import decrypt_api_key, encrypt_api_key


class OneCConnection(models.Model):
    """Подключение компании к её базе 1С. У компании оно одно."""

    company = models.OneToOneField('permissions.Company', on_delete=models.CASCADE,
                                   related_name='onec_connection', verbose_name="Компания")
    base_url = models.URLField(max_length=300, verbose_name="Адрес API 1С")
    login = models.CharField(max_length=100, verbose_name="Логин")
    password_encrypted = models.TextField(editable=False, verbose_name="Пароль")

    is_active = models.BooleanField(default=False, verbose_name="Обмен включён")
    # Отдельно от включения обмена: пока история из 1С не загружена и не
    # сверена, оплаты продолжают отмечать в CRM
    payments_master = models.BooleanField(default=False, verbose_name="Оплаты вносятся только в 1С")

    # 1С отдаёт оплаты только по переданным договорам: без расторгнутых не
    # придут их оплаты, возвраты и переносы. Выключено, пока интегратор не
    # подтвердил, что старые договоры не заведутся в 1С вторыми
    send_terminated = models.BooleanField(default=False, verbose_name="Передавать старые расторгнутые договоры")

    # --- Состояние ---
    # Метка, с которой 1С продолжит отдавать изменения; пусто — с начала
    payments_cursor = models.CharField(max_length=255, blank=True, editable=False, verbose_name="Метка загрузки")
    # Обмен идёт: второй запуск не начинается, пока не кончится первый
    running_since = models.DateTimeField(null=True, blank=True, editable=False, verbose_name="Обмен начат")
    last_sync_at = models.DateTimeField(null=True, blank=True, verbose_name="Последний обмен")
    last_payments_at = models.DateTimeField(null=True, blank=True, verbose_name="Последняя загрузка оплат")
    last_error = models.TextField(blank=True, verbose_name="Последняя ошибка")

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата изменения")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name='+', verbose_name="Кем создано")

    class Meta:
        verbose_name = "Подключение 1С"
        verbose_name_plural = "Подключения 1С"

    def __str__(self):
        return f'1С: {self.company}'

    @property
    def password(self):
        return decrypt_api_key(self.password_encrypted)

    @password.setter
    def password(self, value):
        self.password_encrypted = encrypt_api_key(value)


class OneCDeal(models.Model):
    """Состояние договора в 1С: что передано и что мешает передать."""

    deal = models.OneToOneField('deals.Deal', on_delete=models.CASCADE, related_name='onec',
                                verbose_name="Сделка")
    # Отпечаток переданных данных: изменился — договор отправляется снова
    sent_hash = models.CharField(max_length=64, blank=True, verbose_name="Отпечаток переданного")
    sent_at = models.DateTimeField(null=True, blank=True, verbose_name="Передан")
    # Отпечаток, на котором случилась ошибка: исправленные данные уходят
    # сразу, не дожидаясь паузы между повторами
    failed_hash = models.CharField(max_length=64, blank=True, verbose_name="Отпечаток с ошибкой")
    attempts = models.PositiveSmallIntegerField(default=0, verbose_name="Неудачных попыток")
    next_attempt_at = models.DateTimeField(null=True, blank=True, verbose_name="Следующая попытка")
    error = models.TextField(blank=True, verbose_name="Ошибка")

    class Meta:
        verbose_name = "Договор в 1С"
        verbose_name_plural = "Договоры в 1С"

    def __str__(self):
        return f'Сделка №{self.deal_id} в 1С'
