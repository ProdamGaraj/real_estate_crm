from django.utils import timezone

from django.db import models
from django.conf import settings  # Используем для ссылки на модель User
from apps.realty.models import Property, Building
from real_estate_project.uploads import validate_upload


class PreciseSource(models.Model):
    """ Точный источник (например, рекламная кампания) """
    # Справочник принадлежит компании. Пустое значение — общесистемная запись,
    # заведённая администратором: видна всем, но редактируется только им.
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='%(app_label)s_%(class)ss',
        verbose_name="Компания",
        null=True,
        blank=True
    )
    name = models.CharField(max_length=200, verbose_name="Название точного источника")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        verbose_name="Кем создан"
    )

    class Meta:
        verbose_name = "Точный источник"
        verbose_name_plural = "Точные источники"
        unique_together = ('company', 'name')

    def __str__(self):
        return self.name

class ClientPhoneNumber(models.Model):
    client = models.ForeignKey('Client', on_delete=models.CASCADE, related_name='phone_numbers', verbose_name="Клиент")
    phone_number = models.CharField(max_length=20, verbose_name="Номер телефона")
    is_primary = models.BooleanField(default=False, verbose_name="Основной")

    class Meta:
        verbose_name = "Номер телефона клиента"
        verbose_name_plural = "Номера телефонов клиента"
        unique_together = ('client', 'phone_number') # Номер должен быть уникальным для клиента
        indexes = [
            models.Index(fields=['phone_number']),
        ]

    def save(self, *args, **kwargs):
        # Номер хранится в едином виде: иначе «+998901234567» и «998 90 123 45 67»
        # считаются разными, и на одного человека заводится вторая карточка
        from .phones import normalize_phone

        self.phone_number = normalize_phone(self.phone_number)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.phone_number

class RejectionReason(models.Model):
    class ReasonType(models.TextChoices):
        JUNK = 'JUNK', 'Нецелевая'
        REJECTED = 'REJECTED', 'Отказ'

    # Справочник принадлежит компании. Пустое значение — общесистемная запись,
    # заведённая администратором: видна всем, но редактируется только им.
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='%(app_label)s_%(class)ss',
        verbose_name="Компания",
        null=True,
        blank=True
    )
    name = models.CharField(max_length=255, verbose_name="Причина")
    reason_type = models.CharField(max_length=10, choices=ReasonType.choices, verbose_name="Тип причины")
    is_active = models.BooleanField(default=True, verbose_name="Активна")

    class Meta:
        verbose_name = "Причина отказа"
        verbose_name_plural = "Причины отказа"
        unique_together = ('company', 'name', 'reason_type')


class LeadSourceType(models.TextChoices):
    """ Тип источника — верхний уровень: тип → источник → кампания """
    INTERNET = 'INTERNET', 'Интернет'
    SOCIAL_MEDIA = 'SOCIAL_MEDIA', 'Соц.сети'
    OFFICE = 'OFFICE', 'Офис'
    CALL = 'CALL', 'Звонок'


class LeadSource(models.Model):
    """ Источник обращений: Instagram, Google, OLX… """
    # Пустая компания — общесистемная запись, как и в остальных справочниках
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='lead_sources',
        verbose_name="Компания",
        null=True,
        blank=True
    )
    name = models.CharField(max_length=100, verbose_name="Название источника")
    source_type = models.CharField(max_length=20, choices=LeadSourceType.choices, verbose_name="Тип источника")
    order = models.PositiveIntegerField(default=0, verbose_name="Порядок сортировки")
    is_active = models.BooleanField(default=True, verbose_name="Активен")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    class Meta:
        verbose_name = "Источник обращений"
        verbose_name_plural = "Источники обращений"
        unique_together = ('company', 'name')
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class LeadSourceTag(models.Model):
    """
    Метка, по которой узнаётся источник: значение utm_source или площадка Meta.

    Метка хранится отдельно от источника, чтобы компания могла добавить
    свою к общесистемному источнику, не меняя его для остальных.
    """
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='lead_source_tags',
        verbose_name="Компания",
        null=True,
        blank=True
    )
    lead_source = models.ForeignKey(LeadSource, on_delete=models.CASCADE, related_name='tags',
                                    verbose_name="Источник")
    value = models.CharField(max_length=255, verbose_name="Метка")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    class Meta:
        verbose_name = "Метка источника"
        verbose_name_plural = "Метки источников"
        ordering = ['value']
        constraints = [
            models.UniqueConstraint(fields=['company', 'value'], name='crm_leadsourcetag_company_value'),
            # NULL в обычном ограничении не равен NULL, поэтому общесистемным
            # меткам нужно своё: иначе одна метка указала бы на два источника
            models.UniqueConstraint(fields=['value'], condition=models.Q(company__isnull=True),
                                    name='crm_leadsourcetag_shared_value'),
        ]

    def __str__(self):
        return f'{self.value} → {self.lead_source}'

    @staticmethod
    def normalize(value):
        """Метки сравниваются без учёта регистра: «Instagram» и «instagram» — одно."""
        return str(value or '').strip().lower()

    def save(self, *args, **kwargs):
        self.value = self.normalize(self.value)
        super().save(*args, **kwargs)


class ApplicationStatus(models.Model):
    """ Статус заявки (настраиваемый справочник) """
    # Справочник принадлежит компании. Пустое значение — общесистемная запись,
    # заведённая администратором: видна всем, но редактируется только им.
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='%(app_label)s_%(class)ss',
        verbose_name="Компания",
        null=True,
        blank=True
    )
    code = models.CharField(max_length=50, verbose_name="Код статуса")
    name = models.CharField(max_length=100, verbose_name="Название статуса")
    color = models.CharField(max_length=7, default='#9e9e9e', verbose_name="Цвет (HEX)")
    order = models.PositiveIntegerField(default=0, verbose_name="Порядок сортировки")
    is_active = models.BooleanField(default=True, verbose_name="Активен")
    is_final = models.BooleanField(default=False, verbose_name="Финальный статус")
    # Что должно быть заполнено, чтобы заявку можно было перевести на этот
    # этап: ключи полей из apps/crm/funnel.py (REQUIRABLE). Пусто — без условий
    required_fields = models.JSONField(default=list, blank=True, verbose_name="Обязательные поля этапа")
    # Пока заявка на этом этапе, CRM ставит задачи перезвонить клиенту по
    # расписанию из apps/crm/callbacks.py
    auto_callbacks = models.BooleanField(default=False, verbose_name="Ставить задачи на повторный звонок")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    class Meta:
        verbose_name = "Статус заявки"
        verbose_name_plural = "Статусы заявок"
        unique_together = ('company', 'code')
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class LeadOption(models.Model):
    """
    Вариант поля-меню заявки: «30–50 млн», «Ипотека», «Клиент A»…

    Варианты лежат в справочнике, а не в коде: диапазоны и причины у каждой
    компании свои, и менять их должен администратор в настройках. Отключённый
    вариант пропадает из выбора, но остаётся в заявках, где его поставили.
    """

    class Field(models.TextChoices):
        # Значение совпадает с именем поля заявки
        INITIAL_PAYMENT = 'initial_payment', 'Первоначальный взнос'
        DESIRED_AREA = 'desired_area', 'Желаемая площадь'
        PAYMENT_METHOD = 'payment_method', 'Способ оплаты'
        REGION = 'region', 'Регион'
        LEAD_QUALITY = 'lead_quality', 'Качество лида'
        PURCHASE_TERM = 'purchase_term', 'Когда купит'
        CLIENT_TYPE = 'client_type', 'Тип клиента'

    # Пустая компания — общесистемная запись, как и в остальных справочниках
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='lead_options',
        verbose_name="Компания",
        null=True,
        blank=True
    )
    field = models.CharField(max_length=20, choices=Field.choices, verbose_name="Поле заявки")
    name = models.CharField(max_length=100, verbose_name="Название")
    # Пустой перевод — показывается основное название
    name_en = models.CharField(max_length=100, blank=True, verbose_name="Название (английский)")
    name_uz = models.CharField(max_length=100, blank=True, verbose_name="Название (узбекский)")
    order = models.PositiveIntegerField(default=0, verbose_name="Порядок")
    is_active = models.BooleanField(default=True, verbose_name="Действует")
    # Только для «Качества лида»: такой лид считается качественным в отчёте «Конверсия»
    is_qualified = models.BooleanField(default=False, verbose_name="Качественный лид")

    class Meta:
        verbose_name = "Вариант поля заявки"
        verbose_name_plural = "Варианты полей заявки"
        ordering = ['field', 'order', 'id']
        constraints = [
            models.UniqueConstraint(fields=['company', 'field', 'name'], name='lead_option_unique_name'),
        ]

    def __str__(self):
        return self.name

    def label(self, lang='ru'):
        return getattr(self, f'name_{lang}', '') or self.name


def lead_option_field(field):
    # PROTECT: удаление варианта обезличило бы заявки. Ненужный отключают
    return models.ForeignKey('LeadOption', on_delete=models.PROTECT, null=True, blank=True,
                             related_name='+', verbose_name=field.label)


class Application(models.Model):
    """ Заявка от клиента """
    # --- Привязка к компании ---
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.PROTECT,
        related_name='applications',
        verbose_name="Компания",
        null=True,
        blank=True
    )

    # Сохраняем для обратной совместимости и миграции
    class ApplicationStatusChoices(models.TextChoices):
        NEW = 'NEW', 'Новая'
        IN_PROGRESS = 'IN_PROGRESS', 'В работе'
        JUNK = 'JUNK', 'Нецелевая'
        REJECTED = 'REJECTED', 'Отказ'
        CLOSED_WON = 'CLOSED_WON', 'Успешно закрыта'
        CLOSED_LOST = 'CLOSED_LOST', 'Неуспешно закрыта'

    ApplicationSource = LeadSourceType

    # --- Основная информация ---
    client = models.ForeignKey('Client', on_delete=models.CASCADE, related_name='applications', verbose_name="Клиент")
    status = models.CharField(max_length=50, choices=ApplicationStatusChoices.choices, default=ApplicationStatusChoices.NEW,
                              verbose_name="Статус заявки")

    # --- Источник ---
    # Три уровня: тип → источник → кампания. Как они определяются по меткам —
    # см. apps/crm/attribution.py
    source = models.CharField(max_length=20, choices=ApplicationSource.choices, verbose_name="Тип источника")
    # PROTECT: удаление источника обезличило бы историю. Ненужный отключают
    lead_source = models.ForeignKey('LeadSource', on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='applications', verbose_name="Источник")
    precise_source = models.ForeignKey('PreciseSource', on_delete=models.SET_NULL, null=True, blank=True,
                                       verbose_name="Кампания")
    # Метки хранятся как пришли: справочник могут поменять, а исходные данные
    # рекламы уже не восстановить
    utm_source = models.CharField(max_length=255, blank=True, verbose_name="utm_source")
    utm_medium = models.CharField(max_length=255, blank=True, verbose_name="utm_medium")
    utm_campaign = models.CharField(max_length=255, blank=True, verbose_name="utm_campaign")
    utm_content = models.CharField(max_length=255, blank=True, verbose_name="utm_content")
    utm_term = models.CharField(max_length=255, blank=True, verbose_name="utm_term")

    # --- Интересы клиента ---
    interested_projects = models.ManyToManyField('realty.Project', blank=True, verbose_name="Интересующие проекты")
    interested_property_type = models.CharField(
        max_length=20,
        choices=Property.PropertyType.choices,
        blank=True,
        verbose_name="Интересующий тип недвижимости"
    )
    min_area = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                   verbose_name="Площадь от (кв.м)")
    max_area = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True,
                                   verbose_name="Площадь до (кв.м)")
    min_floor = models.IntegerField(null=True, blank=True, verbose_name="Этаж от")
    max_floor = models.IntegerField(null=True, blank=True, verbose_name="Этаж до")

    # --- Данные лида: менеджер выбирает из меню (справочник LeadOption) ---
    initial_payment = lead_option_field(LeadOption.Field.INITIAL_PAYMENT)
    desired_area = lead_option_field(LeadOption.Field.DESIRED_AREA)
    payment_method = lead_option_field(LeadOption.Field.PAYMENT_METHOD)
    region = lead_option_field(LeadOption.Field.REGION)
    lead_quality = lead_option_field(LeadOption.Field.LEAD_QUALITY)
    purchase_term = lead_option_field(LeadOption.Field.PURCHASE_TERM)
    client_type = lead_option_field(LeadOption.Field.CLIENT_TYPE)

    # --- Причина отказа/нецелевой ---
    rejection_reason = models.ForeignKey(
        'RejectionReason',
        on_delete=models.SET_NULL,
        null=True, blank=True,
        verbose_name="Причина (отказ/нецелевая)"
    )

    # --- Прочее ---
    notes = models.TextField(blank=True, verbose_name="Комментарии")

    # --- Системные поля ---
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата последнего изменения")
    # Когда заявка попала на текущий этап: от этого дня считаются повторные
    # звонки «Недозвона» (apps/crm/callbacks.py)
    status_changed_at = models.DateTimeField(null=True, blank=True, verbose_name="На этапе с")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Ответственный менеджер"
    )


    # --- Мягкое удаление ---
    # Физическое удаление уносило вместе с записью весь её журнал (CASCADE),
    # поэтому запись помечается удалённой и пропадает из выдачи, но остаётся
    # в базе вместе с историей.
    is_deleted = models.BooleanField(default=False, verbose_name="Удалена")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="Когда удалена")
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='deleted_%(class)ss',
        verbose_name="Кем удалена"
    )

    class Meta:
        verbose_name = "Заявка"
        verbose_name_plural = "Заявки"
        ordering = ['-created_at']
        # is_deleted входит в фильтр каждого списка заявок
        indexes = [
            models.Index(fields=['company', 'status', 'is_deleted']),
            models.Index(fields=['client', 'is_deleted']),
            models.Index(fields=['created_by', '-created_at']),
            models.Index(fields=['updated_at']),
        ]

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        # Только если статус загружен: обращение к отложенному полю сделало
        # бы лишний запрос на каждую строку списка
        if 'status' in instance.__dict__:
            instance._loaded_status = instance.status
        return instance

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        if 'status' in self.__dict__:
            self._loaded_status = self.status

    def save(self, *args, **kwargs):
        """Запоминает момент перехода на этап, откуда бы его ни сделали."""
        if self.status_changed_at is None or self.status != getattr(self, '_loaded_status', self.status):
            self.status_changed_at = timezone.now()
            update_fields = kwargs.get('update_fields')
            if update_fields is not None:
                kwargs['update_fields'] = {*update_fields, 'status_changed_at'}
        super().save(*args, **kwargs)
        self._loaded_status = self.status

    def soft_delete(self, user=None):
        """Помечает запись удалённой, сохраняя её историю."""
        from django.utils import timezone as dj_timezone

        self.is_deleted = True
        self.deleted_at = dj_timezone.now()
        self.deleted_by = user
        self.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by', 'updated_at'])

    def restore(self):
        """Возвращает запись в работу."""
        self.is_deleted = False
        self.deleted_at = None
        self.deleted_by = None
        self.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by', 'updated_at'])

    def __str__(self):
        return f"Заявка №{self.id} от {self.client.full_name}"


class ApplicationLog(models.Model):
    """ Логирование изменений по заявке """
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="logs", verbose_name="Заявка")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        verbose_name="Пользователь"
    )
    action = models.TextField(verbose_name="Совершенное действие")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Время")

    class Meta:
        verbose_name = "Лог заявки"
        verbose_name_plural = "Логи заявок"
        ordering = ['-created_at']

    def __str__(self):
        return f"Лог для заявки №{self.application.id} в {self.created_at.strftime('%Y-%m-%d %H:%M')}"


class Client(models.Model):
    """ Клиент """
    # --- Привязка к компании ---
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.PROTECT,
        related_name='clients',
        verbose_name="Компания",
        null=True,
        blank=True
    )

    class Gender(models.TextChoices):
        MALE = 'MALE', 'Мужской'
        FEMALE = 'FEMALE', 'Женский'

    class MaritalStatus(models.TextChoices):
        SINGLE = 'SINGLE', 'Холост/Не замужем'
        MARRIED = 'MARRIED', 'Женат/Замужем'
        DIVORCED = 'DIVORCED', 'В разводе'
        WIDOWED = 'WIDOWED', 'Вдовец/Вдова'

    # ДОБАВЛЕНО: Статус клиента
    class ClientStatus(models.TextChoices):
        ACTIVE = 'ACTIVE', 'Активный'
        INACTIVE = 'INACTIVE', 'Неактивный'
        ARCHIVED = 'ARCHIVED', 'В архиве'

    # --- Основная информация ---
    full_name = models.CharField(max_length=255, verbose_name="Полное имя")
    # УДАЛЕНО: phone_number = models.CharField(max_length=20, unique=True, verbose_name="Номер телефона")
    # Один и тот же человек может быть клиентом нескольких компаний: это
    # разные, никак не связанные карточки. Поэтому email уникален в пределах
    # компании, а не во всей системе.
    email = models.EmailField(blank=True, null=True, verbose_name="Email")
    date_of_birth = models.DateField(blank=True, null=True, verbose_name="Дата рождения")
    gender = models.CharField(max_length=10, choices=Gender.choices, blank=True, verbose_name="Пол")
    marital_status = models.CharField(max_length=10, choices=MaritalStatus.choices, blank=True,
                                      verbose_name="Семейный статус")
    status = models.CharField(max_length=10, choices=ClientStatus.choices, default=ClientStatus.ACTIVE,
                              verbose_name="Статус клиента")

    # --- Паспортные данные ---
    passport_series = models.CharField(max_length=10, blank=True, verbose_name="Серия паспорта")  # ИЗМЕНЕНО
    passport_number = models.CharField(max_length=20, blank=True, verbose_name="Номер паспорта")  # ИЗМЕНЕНО
    passport_issued_by = models.CharField(max_length=255, blank=True, verbose_name="Кем выдан паспорт")
    passport_issued_date = models.DateField(blank=True, null=True, verbose_name="Когда выдан паспорт")

    # --- Дополнительные идентификаторы ---
    inn = models.CharField(max_length=14, blank=True, verbose_name="ИНН")  # ДОБАВЛЕНО
    pinfl = models.CharField(max_length=14, blank=True, verbose_name="ПИНФЛ")

    # --- Адреса и прочее ---
    registration_address = models.TextField(blank=True, verbose_name="Адрес прописки")
    billing_address = models.TextField(blank=True, verbose_name="Расчетный адрес")  # ДОБАВЛЕНО
    comment = models.TextField(blank=True, verbose_name="Комментарий")  # ДОБАВЛЕНО

    # --- Связи ---
    relatives = models.ManyToManyField('self', blank=True, verbose_name="Родственники")

    # --- Системные поля ---
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата последнего изменения")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_clients',
        verbose_name="Создатель"
    )

    class Meta:
        verbose_name = "Клиент"
        verbose_name_plural = "Клиенты"
        unique_together = ('company', 'email')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['company', 'status']),
            models.Index(fields=['created_by', '-created_at']),
        ]

    def __str__(self):
        return self.full_name

    # Паспортные данные идут в договор. Без них сделку нельзя перевести
    # в работу (сохранить первый график платежей) и закрыть
    PASSPORT_REQUIRED_FIELDS = (
        'passport_series', 'passport_number', 'passport_issued_by', 'passport_issued_date', 'pinfl',
    )

    def missing_passport_fields(self):
        """Коды незаполненных обязательных паспортных полей; пустой список — всё заполнено."""
        return [name for name in self.PASSPORT_REQUIRED_FIELDS if not str(getattr(self, name) or '').strip()]

    def passport_required_error(self, purpose):
        """
        Текст отказа для сделки: «Чтобы <purpose>, заполните паспортные данные
        клиента …» с перечнем пустых полей, или None, если всё заполнено.
        """
        missing = self.missing_passport_fields()
        if not missing:
            return None
        names = ', '.join(str(self._meta.get_field(name).verbose_name) for name in missing)
        return f'Чтобы {purpose}, заполните паспортные данные клиента «{self.full_name}»: {names}.'


class ClientFile(models.Model):
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name='files', verbose_name="Клиент")
    file = models.FileField(upload_to='client_files/', validators=[validate_upload], verbose_name="Файл")
    comment = models.TextField(blank=True, verbose_name="Комментарий")
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата загрузки")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, verbose_name="Кем загружен")

    class Meta:
        verbose_name = "Файл клиента"
        verbose_name_plural = "Файлы клиента"
        ordering = ['-uploaded_at']


class ClientLog(models.Model):
    """ Логирование изменений по клиенту """
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="logs", verbose_name="Клиент")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        verbose_name="Пользователь"
    )
    action = models.TextField(verbose_name="Совершенное действие")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Время")

    class Meta:
        verbose_name = "Лог клиента"
        verbose_name_plural = "Логи клиентов"
        ordering = ['-created_at']

    def __str__(self):
        return f"Лог для {self.client} в {self.created_at.strftime('%Y-%m-%d %H:%M')}"


class ClientAccessLog(models.Model):
    """ Кто и когда открывал персональные данные клиента (см. access_log.py) """

    class Section(models.TextChoices):
        CARD = 'CARD', 'Карточка'
        FILES = 'FILES', 'Файлы'

    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name='access_logs', verbose_name="Клиент")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='client_access_logs',
        verbose_name="Сотрудник"
    )
    section = models.CharField(max_length=10, choices=Section.choices, verbose_name="Что открыто")
    ip_address = models.CharField(max_length=45, blank=True, verbose_name="IP-адрес")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Время")

    class Meta:
        verbose_name = "Просмотр клиента"
        verbose_name_plural = "Журнал просмотра клиентов"
        ordering = ['-created_at']

    def __str__(self):
        return f"Просмотр клиента #{self.client_id} ({self.get_section_display()})"


class Meeting(models.Model):
    """ Встреча с клиентом """
    # --- Привязка к компании ---
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.PROTECT,
        related_name='meetings',
        verbose_name="Компания",
        null=True,
        blank=True
    )

    class MeetingStatus(models.TextChoices):
        NEW = 'NEW', 'Новая встреча'
        COMPLETED = 'COMPLETED', 'Встреча состоялась'
        CANCELLED = 'CANCELLED', 'Встреча не состоялась'

    # --- Связи ---
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name='meetings', verbose_name="Клиент")
    application = models.ForeignKey(Application, on_delete=models.SET_NULL, null=True, blank=True, related_name='meetings', verbose_name="Заявка")
    interested_building = models.ForeignKey(Building, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Интересующий дом")

    # --- Участники ---
    creator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, # Может быть null, если постановщик - Система
        related_name='created_meetings',
        verbose_name="Постановщик"
    )
    executor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='assigned_meetings',
        verbose_name="Исполнитель"
    )

    # --- Даты и Статус ---
    status = models.CharField(max_length=20, choices=MeetingStatus.choices, default=MeetingStatus.NEW, verbose_name="Статус")
    planned_date = models.DateTimeField(verbose_name="Плановая дата и время")
    actual_date = models.DateTimeField(null=True, blank=True, verbose_name="Фактическая дата и время")

    # --- Содержание ---
    comment = models.TextField(blank=True, verbose_name="Комментарий к встрече")
    result_comment = models.TextField(blank=True, verbose_name="Результат встречи")

    # --- Системные поля ---
    is_auto_created = models.BooleanField(default=False, verbose_name="Создана автоматически")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата последнего изменения")


    # --- Мягкое удаление ---
    # Физическое удаление уносило вместе с записью весь её журнал (CASCADE),
    # поэтому запись помечается удалённой и пропадает из выдачи, но остаётся
    # в базе вместе с историей.
    is_deleted = models.BooleanField(default=False, verbose_name="Удалена")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="Когда удалена")
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name='deleted_%(class)ss',
        verbose_name="Кем удалена"
    )

    class Meta:
        verbose_name = "Встреча"
        verbose_name_plural = "Встречи"
        ordering = ['-planned_date']
        indexes = [
            models.Index(fields=['status', 'planned_date']),
            models.Index(fields=['executor', 'status']),
            models.Index(fields=['company', 'is_deleted']),
        ]

    def soft_delete(self, user=None):
        """Помечает запись удалённой, сохраняя её историю."""
        from django.utils import timezone as dj_timezone

        self.is_deleted = True
        self.deleted_at = dj_timezone.now()
        self.deleted_by = user
        self.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by', 'updated_at'])

    def restore(self):
        """Возвращает запись в работу."""
        self.is_deleted = False
        self.deleted_at = None
        self.deleted_by = None
        self.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by', 'updated_at'])


    @property
    def is_overdue(self):
        """ Свойство для определения просроченной встречи """
        return self.status == self.MeetingStatus.NEW and self.planned_date < timezone.now()

    def __str__(self):
        return f"Встреча с {self.client.full_name} на {self.planned_date.strftime('%Y-%m-%d %H:%M')}"


class MeetingLog(models.Model):
    """ Логирование изменений по встрече """
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE, related_name="logs", verbose_name="Встреча")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, verbose_name="Пользователь")
    action = models.TextField(verbose_name="Совершенное действие")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Время")

    class Meta:
        verbose_name = "Лог встречи"
        verbose_name_plural = "Логи встреч"
        ordering = ['-created_at']

    def __str__(self):
        return f"Лог для встречи №{self.meeting.id}"


class Note(models.Model):
    """
    Заметка в ленте карточки: заявки или клиента.

    Раньше записать итог разговора можно было только в поле «Комментарии»
    заявки — одно на всю заявку, без автора и времени: следующий менеджер
    затирал написанное предыдущим. Заметка — отдельная запись с автором и
    временем, и в ленте она стоит рядом со звонками и задачами.

    Клиент заполнен всегда: заметка, оставленная в заявке, видна и в
    карточке клиента.
    """
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.PROTECT,
        related_name='crm_notes',
        verbose_name="Компания",
        null=True,
        blank=True,
    )
    # feed_notes, а не notes: у заявки уже есть текстовое поле «notes»
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name='feed_notes', verbose_name="Клиент")
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='feed_notes',
        verbose_name="Заявка",
    )
    text = models.TextField(verbose_name="Текст")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='crm_notes',
        verbose_name="Автор",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Время")

    class Meta:
        verbose_name = "Заметка"
        verbose_name_plural = "Заметки"
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['client', '-created_at']),
            models.Index(fields=['application', '-created_at']),
        ]

    def __str__(self):
        return f"Заметка №{self.pk} по клиенту {self.client_id}"
