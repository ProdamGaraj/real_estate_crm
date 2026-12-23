"""
Звонки колл-центра.

Разговор менеджера с клиентом — такой же след работы, как заявка или
встреча, но до сих пор он жил вне CRM: в телефоне сотрудника и в облаке
стороннего сервиса. Руководитель не мог ни послушать разговор по спорной
сделке, ни увидеть, сколько звонков сделал менеджер за день.

Откуда берутся записи, принципиально не важно: модели рассчитаны сразу на
три источника и различают их полем ``source``.

* ``mobile`` — телефон менеджера, запись забирается из облака оператора
  приложения по его API (сейчас «Мои Звонки»);
* ``pbx``    — АТС: офисная на Asterisk присылает звонки сама (``pbx.py``);
* ``manual`` — звонок, заведённый сотрудником руками: разговор с личного
  номера, звонок из мессенджера, встреча по телефону.

Поэтому ``Call`` не знает ничего о конкретном поставщике: всё, что от него
приходит, укладывается в ``provider`` и ``external_id``. Сменить сервис
значит написать новый загрузчик, а не переделывать раздел.

Видимость записей. Права в системе строятся как ДЕЙСТВИЕ × РЕСУРС ×
ОБЛАСТЬ, а запросы фильтрует ``permissions.backends.get_filtered_queryset``.
Он разбирает модель по именам полей: ``company`` для области COMPANY,
``department`` для DEPARTMENT и ``created_by`` / ``creator`` / ``user``
для OWN. Поэтому сотрудник, которому принадлежит звонок, назван ``user``,
а не ``manager``: иначе менеджер не увидел бы собственные разговоры, пока
в общий механизм прав не добавят отдельную ветку под звонки.

Запись разговора вынесена в отдельную модель и отдельный ресурс прав
намеренно. «Видеть, что звонок был» и «слушать, о чём говорили» — разные
полномочия: первое нужно всему отделу продаж для отчётности, второе
затрагивает тайну переписки и персональные данные обеих сторон. Поэтому
``VIEW_CALL`` и ``VIEW_CALL_RECORDING`` выдаются независимо.
"""

from django.conf import settings
from django.db import models

from apps.crm.phones import normalize_phone


class CallResult(models.Model):
    """
    Итог разговора: «договорились о встрече», «недозвон», «отказ».

    Справочник настраиваемый и принадлежит компании — у каждого отдела
    продаж своя воронка. Пустая компания означает общесистемную запись,
    заведённую администратором: её видят все, а меняет только он. Так же
    устроены статусы заявок и причины отказа.
    """

    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='%(app_label)s_%(class)ss',
        null=True,
        blank=True,
        verbose_name="Компания",
    )
    code = models.CharField(max_length=50, verbose_name="Код")
    name = models.CharField(max_length=255, verbose_name="Название")
    # Разговор состоялся или нет. По этому признаку строится доля
    # недозвонов в отчёте, иначе его пришлось бы считать по названиям,
    # которые у каждой компании свои
    is_success = models.BooleanField(default=False, verbose_name="Результативный")
    order = models.PositiveIntegerField(default=0, verbose_name="Порядок")
    is_active = models.BooleanField(default=True, verbose_name="Активен")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='%(app_label)s_%(class)ss_created',
        verbose_name="Кем создан",
    )

    class Meta:
        verbose_name = "Результат звонка"
        verbose_name_plural = "Результаты звонков"
        unique_together = ('company', 'code')
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class TrackingNumber(models.Model):
    """
    Рабочий номер компании и сотрудник, за которым он закреплён.

    Без этой таблицы звонок не к кому привязать: от оператора приходит пара
    номеров и идентификатор устройства, но не фамилия менеджера. Здесь же
    решается кадровый вопрос — номер остаётся у компании, когда сотрудник
    уходит, и переназначается на другого.

    ``external_id`` — идентификатор устройства или линии на стороне
    поставщика. По нему загрузчик сопоставляет звонок с сотрудником, если
    номер в выгрузке записан иначе, чем у нас.
    """

    class Source(models.TextChoices):
        MOBILE = 'mobile', 'Мобильный телефон'
        PBX = 'pbx', 'Виртуальная АТС'

    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='%(app_label)s_%(class)ss',
        null=True,
        blank=True,
        verbose_name="Компания",
    )
    number = models.CharField(max_length=20, db_index=True, verbose_name="Номер")
    label = models.CharField(max_length=255, blank=True, verbose_name="Описание")
    source = models.CharField(
        max_length=10,
        choices=Source.choices,
        default=Source.MOBILE,
        verbose_name="Тип линии",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tracking_numbers',
        verbose_name="Сотрудник",
    )
    external_id = models.CharField(
        max_length=100,
        blank=True,
        db_index=True,
        verbose_name="Идентификатор у поставщика",
    )
    is_active = models.BooleanField(default=True, verbose_name="Активен")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")

    class Meta:
        verbose_name = "Рабочий номер"
        verbose_name_plural = "Рабочие номера"
        unique_together = ('company', 'number')
        ordering = ['number']

    def __str__(self):
        return f'{self.number} — {self.label}' if self.label else self.number

    def save(self, *args, **kwargs):
        # Номер приходит из формы и из выгрузки оператора в разном
        # написании. Без приведения к единому виду сопоставление звонка
        # с сотрудником промахивается на пробелах и скобках
        self.number = normalize_phone(self.number)
        super().save(*args, **kwargs)


class Call(models.Model):
    """
    Один разговор.

    Запись создаётся загрузчиком или сотрудником вручную и после этого не
    переписывается: правятся только итог и комментарий. Остальное —
    свидетельство того, что произошло, и менять его задним числом нельзя,
    иначе раздел перестаёт быть доказательством.
    """

    class Direction(models.TextChoices):
        IN = 'in', 'Входящий'
        OUT = 'out', 'Исходящий'

    class Status(models.TextChoices):
        ANSWERED = 'answered', 'Состоялся'
        NO_ANSWER = 'no_answer', 'Без ответа'
        BUSY = 'busy', 'Занято'
        FAILED = 'failed', 'Не дозвонился'
        CANCELED = 'canceled', 'Отменён'

    class Source(models.TextChoices):
        MOBILE = 'mobile', 'Мобильный телефон'
        PBX = 'pbx', 'Виртуальная АТС'
        MANUAL = 'manual', 'Заведён вручную'

    # --- Принадлежность и видимость -----------------------------------
    # Поля ниже читает get_filtered_queryset: company → область COMPANY,
    # department → DEPARTMENT, user → OWN. Компания и отдел проставляются
    # загрузчиком из профиля сотрудника и остаются у записи навсегда:
    # перевод менеджера в другой отдел не должен уносить туда его прошлые
    # разговоры и не должен прятать их от прежнего руководителя
    company = models.ForeignKey(
        'permissions.Company',
        on_delete=models.CASCADE,
        related_name='%(app_label)s_%(class)ss',
        null=True,
        blank=True,
        verbose_name="Компания",
    )
    department = models.ForeignKey(
        'permissions.Department',
        on_delete=models.SET_NULL,
        related_name='%(app_label)s_%(class)ss',
        null=True,
        blank=True,
        verbose_name="Отдел",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='calls',
        verbose_name="Сотрудник",
    )

    # --- Откуда запись ------------------------------------------------
    source = models.CharField(
        max_length=10,
        choices=Source.choices,
        default=Source.MOBILE,
        db_index=True,
        verbose_name="Источник",
    )
    provider = models.CharField(
        max_length=50,
        blank=True,
        verbose_name="Поставщик",
        help_text="Служебное имя сервиса, из которого загружена запись",
    )
    external_id = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Идентификатор у поставщика",
    )
    tracking_number = models.ForeignKey(
        TrackingNumber,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='calls',
        verbose_name="Рабочий номер",
    )

    # --- Сам разговор -------------------------------------------------
    direction = models.CharField(
        max_length=3,
        choices=Direction.choices,
        db_index=True,
        verbose_name="Направление",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ANSWERED,
        db_index=True,
        verbose_name="Состояние",
    )
    client_phone = models.CharField(max_length=20, db_index=True, verbose_name="Номер клиента")
    company_phone = models.CharField(max_length=20, blank=True, verbose_name="Номер компании")

    started_at = models.DateTimeField(db_index=True, verbose_name="Начало")
    answered_at = models.DateTimeField(null=True, blank=True, verbose_name="Ответ")
    ended_at = models.DateTimeField(null=True, blank=True, verbose_name="Окончание")
    # Две длительности, и путать их нельзя: duration считается от набора
    # номера, talk — от момента ответа. Руководителя интересует вторая
    # (сколько реально говорили), а первая нужна для расчётов с оператором
    duration_sec = models.PositiveIntegerField(default=0, verbose_name="Длительность, с")
    talk_sec = models.PositiveIntegerField(default=0, verbose_name="Разговор, с")

    # --- Связи с CRM --------------------------------------------------
    client = models.ForeignKey(
        'crm.Client',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='calls',
        verbose_name="Клиент",
    )
    application = models.ForeignKey(
        'crm.Application',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='calls',
        verbose_name="Заявка",
    )

    # --- Что менеджер отметил после разговора --------------------------
    result = models.ForeignKey(
        CallResult,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='calls',
        verbose_name="Результат",
    )
    comment = models.TextField(blank=True, verbose_name="Комментарий")

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Загружен")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Изменён")
    # Поля ``created_by`` здесь намеренно нет, хотя оно есть почти во всех
    # моделях системы. ``get_filtered_queryset`` для области OWN перебирает
    # поля по очереди — ``created_by``, затем ``creator``, затем ``user`` —
    # и останавливается на первом, какое у модели найдёт. У выгруженного
    # звонка автора не существует: его никто не заводил, он просто
    # состоялся. Будь поле на месте, проверка упиралась бы в пустое
    # ``created_by``, и менеджер не видел бы собственных разговоров.
    # Для звонка, заведённого руками, автор и есть ``user``, а отличить
    # такую запись от подтверждённой оператором позволяет ``source``.

    class Meta:
        verbose_name = "Звонок"
        verbose_name_plural = "Звонки"
        ordering = ['-started_at']
        constraints = [
            # Повторный проход загрузчика по тем же данным не должен
            # удваивать записи. Ограничение в базе надёжнее проверки в
            # коде: загрузчик может работать в двух экземплярах после
            # перезапуска контейнера
            models.UniqueConstraint(
                fields=['provider', 'external_id'],
                condition=~models.Q(external_id=''),
                name='calls_call_unique_external',
            ),
        ]
        indexes = [
            # Основная выдача раздела: звонки сотрудника за период
            models.Index(fields=['user', '-started_at'], name='calls_user_started_idx'),
            # Карточка клиента: история разговоров по номеру
            models.Index(fields=['client_phone', '-started_at'], name='calls_phone_started_idx'),
            models.Index(fields=['company', '-started_at'], name='calls_company_started_idx'),
        ]

    def __str__(self):
        return f'{self.get_direction_display()} {self.client_phone} от {self.started_at:%d.%m.%Y %H:%M}'

    def save(self, *args, **kwargs):
        self.client_phone = normalize_phone(self.client_phone)
        if self.company_phone:
            self.company_phone = normalize_phone(self.company_phone)
        super().save(*args, **kwargs)


class CallRecording(models.Model):
    """
    Файл записи разговора.

    Отдельная модель, а не поле в ``Call``, по трём причинам. Файл
    появляется позже самого звонка — облако оператора отдаёт его не сразу.
    Загрузка может не получиться, и тогда нужно место для причины и для
    счётчика попыток. И главное: право слушать выдаётся отдельно от права
    видеть звонки, а разные права удобнее вешать на разные таблицы.

    Файлы лежат в ``media/calls/`` — каталоге, которого нет в списке
    публичных (``PUBLIC_MEDIA_PREFIXES``). Значит, прямая ссылка на запись
    не работает: API отдаёт ссылку с подписанным токеном ограниченного
    срока жизни. Для записи чужого разговора это обязательное условие.
    """

    class Status(models.TextChoices):
        PENDING = 'pending', 'Ожидает загрузки'
        READY = 'ready', 'Загружена'
        FAILED = 'failed', 'Ошибка загрузки'
        # Облако поставщика хранит файлы ограниченное время (у «Моих
        # Звонков» — 30 дней). Если мы не успели забрать, запись потеряна
        # безвозвратно, и это надо показывать честно, а не пустым плеером
        EXPIRED = 'expired', 'Удалена у поставщика'

    call = models.OneToOneField(
        Call,
        on_delete=models.CASCADE,
        related_name='recording',
        verbose_name="Звонок",
    )
    file = models.FileField(
        upload_to='calls/%Y/%m/',
        null=True,
        blank=True,
        max_length=255,
        verbose_name="Файл",
    )
    remote_url = models.URLField(
        max_length=500,
        blank=True,
        verbose_name="Ссылка у поставщика",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
        verbose_name="Состояние",
    )
    size_bytes = models.PositiveBigIntegerField(default=0, verbose_name="Размер, байт")
    duration_sec = models.PositiveIntegerField(default=0, verbose_name="Длительность, с")
    content_type = models.CharField(max_length=100, blank=True, verbose_name="Тип файла")
    attempts = models.PositiveSmallIntegerField(default=0, verbose_name="Попыток загрузки")
    error = models.TextField(blank=True, verbose_name="Последняя ошибка")
    downloaded_at = models.DateTimeField(null=True, blank=True, verbose_name="Загружена")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Дата создания")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Дата изменения")

    class Meta:
        verbose_name = "Запись разговора"
        verbose_name_plural = "Записи разговоров"
        ordering = ['-created_at']

    def __str__(self):
        return f'Запись звонка #{self.call_id}'


class CallSyncState(models.Model):
    """
    Докуда загрузчик дошёл в прошлый раз.

    Поставщик отдаёт звонки постранично, от указанного идентификатора.
    Хранить позицию в файле или в памяти процесса нельзя: контейнер
    планировщика перезапускается, и загрузчик начинал бы каждый раз с
    нуля — лишние тысячи запросов к чужому API и риск упереться в его
    ограничения.
    """

    provider = models.CharField(max_length=50, verbose_name="Поставщик")
    account = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Учётная запись",
        help_text="Поддомен или идентификатор кабинета у поставщика",
    )
    last_external_id = models.CharField(max_length=100, blank=True, verbose_name="Последний идентификатор")
    last_run_at = models.DateTimeField(null=True, blank=True, verbose_name="Последний запуск")
    last_error = models.TextField(blank=True, verbose_name="Последняя ошибка")
    # Что АТС рассказала о себе: линии оператора и внутренние номера. Из этого
    # списка в настройках выбирают, какой номер чей, — вручную их не вводят
    details = models.JSONField(default=dict, blank=True, verbose_name="Сведения от АТС")

    class Meta:
        verbose_name = "Состояние загрузки звонков"
        verbose_name_plural = "Состояния загрузки звонков"
        unique_together = ('provider', 'account')

    def __str__(self):
        return f'{self.provider}:{self.account or "—"}'
