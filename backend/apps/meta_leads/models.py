"""
Лиды из рекламы Instagram и Facebook (Meta Lead Ads).

``MetaLeadSource`` — подключённая страница: ключи доступа, кому раздавать
лиды и в каком состоянии подключение. ``MetaLead`` — входящие: каждое
уведомление Meta сначала записывается сюда и только потом превращается в
заявку. Без этой записи лид, данные которого не удалось получить сразу
(истёк токен, Meta недоступна), пропал бы бесследно.

Имя, телефон и ответы человека здесь намеренно не хранятся: они живут в
карточке клиента и в заявке, под обычными правами доступа.
"""

import secrets
import uuid

from django.conf import settings
from django.db import models

from permissions.crypto import decrypt_api_key, encrypt_api_key


def new_verify_token():
    return secrets.token_urlsafe(24)


class MetaLeadSource(models.Model):
    """Страница Facebook, лиды которой приходят в CRM."""

    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='meta_lead_sources',
        verbose_name="Компания",
    )
    name = models.CharField(max_length=255, verbose_name="Название")
    # Уникален на всю систему: по нему уведомление находит свою компанию
    page_id = models.CharField(max_length=64, unique=True, verbose_name="ID страницы")
    page_name = models.CharField(max_length=255, blank=True, verbose_name="Страница в Facebook")

    # --- Адрес вебхука ---
    # Ключ в адресе называет подключение до проверки подписи: подпись
    # считается секретом приложения, а он у каждой компании свой
    webhook_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False,
                                   verbose_name="Ключ адреса вебхука")
    verify_token = models.CharField(max_length=64, default=new_verify_token, editable=False,
                                    verbose_name="Маркер подтверждения")

    # --- Доступ ---
    # Секреты лежат в базе зашифрованными и наружу не отдаются (см. сериализатор)
    app_secret_encrypted = models.TextField(editable=False, verbose_name="Секрет приложения")
    access_token_encrypted = models.TextField(editable=False, verbose_name="Токен доступа")
    page_token_encrypted = models.TextField(blank=True, editable=False, verbose_name="Токен страницы")

    # --- Распределение ---
    assignees = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='meta_lead_sources',
        verbose_name="Кому распределять лиды",
    )
    last_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
        verbose_name="Кому достался последний лид",
    )

    # --- Состояние ---
    is_active = models.BooleanField(default=True, verbose_name="Активно")
    verified_at = models.DateTimeField(null=True, blank=True, verbose_name="Адрес подтверждён")
    subscribed_at = models.DateTimeField(null=True, blank=True, verbose_name="Страница подключена")
    last_event_at = models.DateTimeField(null=True, blank=True, verbose_name="Последнее уведомление")
    last_lead_at = models.DateTimeField(null=True, blank=True, verbose_name="Последний лид")
    last_error = models.TextField(blank=True, verbose_name="Последняя ошибка")

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата изменения")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='+',
        verbose_name="Кем создано",
    )

    class Meta:
        verbose_name = "Подключение Meta Lead Ads"
        verbose_name_plural = "Подключения Meta Lead Ads"
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} ({self.page_name or self.page_id})'

    @property
    def app_secret(self):
        return decrypt_api_key(self.app_secret_encrypted)

    @app_secret.setter
    def app_secret(self, value):
        self.app_secret_encrypted = encrypt_api_key(value)

    @property
    def access_token(self):
        return decrypt_api_key(self.access_token_encrypted)

    @access_token.setter
    def access_token(self, value):
        self.access_token_encrypted = encrypt_api_key(value)

    @property
    def page_token(self):
        """Токен страницы; до подключения — тот токен, что ввёл администратор."""
        return decrypt_api_key(self.page_token_encrypted) or self.access_token

    @page_token.setter
    def page_token(self, value):
        self.page_token_encrypted = encrypt_api_key(value)


class MetaLead(models.Model):
    """Уведомление о лиде и то, что с ним стало."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Ожидает обработки'
        DONE = 'DONE', 'Заявка создана'
        SKIPPED = 'SKIPPED', 'Пропущен'
        FAILED = 'FAILED', 'Не удалось получить'

    source = models.ForeignKey(MetaLeadSource, on_delete=models.CASCADE, related_name='leads',
                               verbose_name="Подключение")
    # Meta повторяет уведомление, пока не получит ответ, поэтому один и тот
    # же лид приходит несколько раз. Уникальность защищает от второй заявки
    leadgen_id = models.CharField(max_length=64, unique=True, verbose_name="ID лида в Meta")
    form_id = models.CharField(max_length=64, blank=True, verbose_name="ID формы")
    ad_id = models.CharField(max_length=64, blank=True, verbose_name="ID объявления")

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING,
                              verbose_name="Состояние")
    attempts = models.PositiveSmallIntegerField(default=0, verbose_name="Попыток")
    next_attempt_at = models.DateTimeField(null=True, blank=True, verbose_name="Следующая попытка")
    error = models.TextField(blank=True, verbose_name="Причина")
    application = models.ForeignKey(
        'crm.Application',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='meta_leads',
        verbose_name="Заявка",
    )
    received_at = models.DateTimeField(auto_now_add=True, verbose_name="Получен")
    processed_at = models.DateTimeField(null=True, blank=True, verbose_name="Обработан")

    class Meta:
        verbose_name = "Лид Meta"
        verbose_name_plural = "Лиды Meta"
        ordering = ['-received_at', '-id']
        indexes = [
            models.Index(fields=['status', 'next_attempt_at']),
            models.Index(fields=['source', '-received_at']),
        ]

    def __str__(self):
        return f'Лид {self.leadgen_id}: {self.get_status_display()}'
