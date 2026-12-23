"""
Отправка SMS через провайдеров Узбекистана.

``SmsGateway`` — подключение компании к провайдеру: Eskiz или SMS Xabar
(Play Mobile). Подключений у компании может быть несколько; сообщение уходит
через первое по порядку, а если провайдер отказал или недоступен — через
следующее. Так запасной провайдер подхватывает отправку без участия людей.

``PaymentReminderSettings`` — кому, когда и какими словами напоминать о
платежах; сама рассылка — в ``reminders.py``.

``SmsMessage`` — журнал: что, кому и через кого ушло и чем закончилось.
По нему видно, дошло ли напоминание до клиента, и по нему же провайдер
сообщает о доставке.
"""

import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from permissions.crypto import decrypt_api_key, encrypt_api_key


class SmsGateway(models.Model):
    """Подключение компании к SMS-провайдеру."""

    class Provider(models.TextChoices):
        ESKIZ = 'ESKIZ', 'Eskiz'
        PLAYMOBILE = 'PLAYMOBILE', 'SMS Xabar (Play Mobile)'

    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='sms_gateways',
        verbose_name="Компания",
    )
    provider = models.CharField(max_length=16, choices=Provider.choices, verbose_name="Провайдер")
    is_active = models.BooleanField(default=True, verbose_name="Включено")
    # Порядок перебора: меньше — раньше. Первое включённое подключение основное,
    # остальные запасные
    priority = models.PositiveSmallIntegerField(default=0, verbose_name="Очерёдность")

    # --- Доступ ---
    # Eskiz: почта кабинета; Play Mobile: логин из договора
    login = models.CharField(max_length=255, verbose_name="Логин")
    password_encrypted = models.TextField(editable=False, verbose_name="Пароль")
    # Eskiz: имя отправителя или 4546; Play Mobile: originator из договора
    sender = models.CharField(max_length=32, blank=True, verbose_name="Отправитель")
    # Адрес отправки Play Mobile выдаёт каждому клиенту свой
    api_url = models.CharField(max_length=255, blank=True, verbose_name="Адрес API")
    # Токен Eskiz живёт 30 дней: храним, чтобы не входить перед каждым SMS
    token_encrypted = models.TextField(blank=True, editable=False, verbose_name="Токен")
    token_obtained_at = models.DateTimeField(null=True, blank=True, editable=False,
                                             verbose_name="Токен получен")

    # --- Отчёты о доставке ---
    # Ключ в адресе называет подключение: по нему отчёт находит свои сообщения
    callback_key = models.UUIDField(default=uuid.uuid4, unique=True, editable=False,
                                    verbose_name="Ключ адреса отчётов")
    # Полный адрес запоминается, когда подключение сохраняют из CRM: напоминания
    # уходят из планировщика, а у него нет запроса, по которому узнать домен
    callback_url = models.CharField(max_length=500, blank=True, editable=False,
                                    verbose_name="Адрес отчётов о доставке")

    # --- Состояние ---
    last_check_at = models.DateTimeField(null=True, blank=True, verbose_name="Последняя проверка")
    last_check_info = models.CharField(max_length=255, blank=True, verbose_name="Итог проверки")
    last_sent_at = models.DateTimeField(null=True, blank=True, verbose_name="Последняя отправка")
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
        verbose_name = "Подключение SMS"
        verbose_name_plural = "Подключения SMS"
        ordering = ['company', 'priority', 'id']
        constraints = [
            models.UniqueConstraint(fields=['company', 'provider'], name='sms_gateway_company_provider'),
        ]

    def __str__(self):
        return f'{self.get_provider_display()} — {self.company}'

    @property
    def password(self):
        return decrypt_api_key(self.password_encrypted)

    @password.setter
    def password(self, value):
        self.password_encrypted = encrypt_api_key(value)

    @property
    def token(self):
        return decrypt_api_key(self.token_encrypted) if self.token_encrypted else ''

    @token.setter
    def token(self, value):
        self.token_encrypted = encrypt_api_key(value) if value else ''


def default_days_before():
    return [10, 1]


class PaymentReminderSettings(models.Model):
    """Напоминания о платежах: правила одной компании. По умолчанию выключены."""

    company = models.OneToOneField(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='payment_reminder_settings',
        verbose_name="Компания",
    )
    is_enabled = models.BooleanField(default=False, verbose_name="Включены")
    # За сколько дней до срока; пустой список — до срока не напоминать
    days_before = models.JSONField(default=default_days_before, blank=True, verbose_name="За сколько дней до срока")
    # 0 — о просрочке не напоминать
    overdue_every_days = models.PositiveSmallIntegerField(
        default=3, validators=[MaxValueValidator(90)], verbose_name="При просрочке каждые, дней")
    # Пусто — напоминать, пока долг не погашен
    overdue_limit_days = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)], verbose_name="Не дольше, дней просрочки")
    # Часы по времени сервера: с send_from включительно до send_until
    send_from = models.PositiveSmallIntegerField(default=10, validators=[MaxValueValidator(23)],
                                                 verbose_name="Отправлять с, час")
    send_until = models.PositiveSmallIntegerField(
        default=19, validators=[MinValueValidator(1), MaxValueValidator(24)], verbose_name="Отправлять до, час")
    text_before = models.TextField(blank=True, verbose_name="Текст до срока")
    text_overdue = models.TextField(blank=True, verbose_name="Текст при просрочке")

    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата изменения")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
        verbose_name="Кто изменил",
    )

    class Meta:
        verbose_name = "Напоминания о платежах"
        verbose_name_plural = "Напоминания о платежах"

    def __str__(self):
        return f'Напоминания о платежах: {self.company}'


class SmsMessage(models.Model):
    """Одно отправленное (или не отправленное) SMS."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Отправляется'
        SENT = 'SENT', 'Принято провайдером'
        DELIVERED = 'DELIVERED', 'Доставлено'
        UNDELIVERED = 'UNDELIVERED', 'Не доставлено'
        FAILED = 'FAILED', 'Не отправлено'

    class Purpose(models.TextChoices):
        TEST = 'TEST', 'Проверка подключения'
        MANUAL = 'MANUAL', 'Вручную'
        PAYMENT_REMINDER = 'PAYMENT_REMINDER', 'Напоминание о платеже'

    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='sms_messages',
        verbose_name="Компания",
    )
    gateway = models.ForeignKey(
        SmsGateway,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='messages',
        verbose_name="Через какое подключение",
    )
    # Провайдер запоминается отдельно: подключение могут удалить, а журнал остаётся
    provider = models.CharField(max_length=16, blank=True, choices=SmsGateway.Provider.choices,
                                verbose_name="Провайдер")
    phone = models.CharField(max_length=20, verbose_name="Телефон")
    text = models.TextField(verbose_name="Текст")
    purpose = models.CharField(max_length=20, choices=Purpose.choices, default=Purpose.MANUAL,
                               verbose_name="Назначение")
    client = models.ForeignKey(
        'crm.Client',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sms_messages',
        verbose_name="Клиент",
    )
    deal = models.ForeignKey(
        'deals.Deal',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sms_messages',
        verbose_name="Сделка",
    )
    # О чём напоминание («before:10:2027-01-19»): по ключу одно и то же не
    # уходит дважды. Новая попытка — только после отказа провайдера
    reminder_key = models.CharField(max_length=40, blank=True, editable=False, verbose_name="Ключ напоминания")
    attempt = models.PositiveSmallIntegerField(default=1, editable=False, verbose_name="Попытка")

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING,
                              verbose_name="Состояние")
    # Номер сообщения у провайдера: по нему приходит отчёт о доставке
    provider_message_id = models.CharField(max_length=64, blank=True, verbose_name="Номер у провайдера")
    # Статус словами провайдера (DELIVRD, EXPIRED…): по нему ищут причину недоставки
    provider_status = models.CharField(max_length=32, blank=True, verbose_name="Статус провайдера")
    error = models.TextField(blank=True, verbose_name="Причина")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
        verbose_name="Кто отправил",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Создано")
    sent_at = models.DateTimeField(null=True, blank=True, verbose_name="Передано провайдеру")
    delivered_at = models.DateTimeField(null=True, blank=True, verbose_name="Итог доставки")

    class Meta:
        verbose_name = "SMS"
        verbose_name_plural = "SMS"
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['gateway', 'provider_message_id'], name='sms_message_provider_id'),
            models.Index(fields=['company', '-created_at'], name='sms_message_company_date'),
        ]
        constraints = [
            # Два прохода одновременно не отправят одно напоминание дважды
            models.UniqueConstraint(fields=['deal', 'reminder_key', 'attempt'],
                                    condition=~models.Q(reminder_key=''), name='uniq_sms_reminder_attempt'),
        ]

    def __str__(self):
        return f'{self.phone}: {self.get_status_display()}'
