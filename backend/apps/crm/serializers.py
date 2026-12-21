import re

from rest_framework import serializers
from django.contrib.auth.models import User
from .models import (
    Client, Application, ClientLog, RejectionReason,
    ApplicationLog, ClientPhoneNumber, Meeting, MeetingLog, ClientFile,
    ApplicationStatus, LeadOption, LeadSource, LeadSourceTag
)
from .attribution import UTM_FIELDS, clean_label
from .funnel import LEAD_FIELDS, REQUIRABLE, REQUIRABLE_LABELS, missing_fields, required_for
from apps.realty.serializers import BuildingMiniSerializer
from apps.common import EmployeeNameField

# Сколько записей журнала отдавать в карточке.
# Карточка возвращала всю историю целиком: у долгоживущей записи это сотни
# строк, которые никто не читает целиком. Отдаём последние, а общее число —
# отдельным полем, чтобы счётчик на вкладке оставался честным.
LOG_PAGE_SIZE = 50


# --- Сериализатор для статусов заявок ---

class ApplicationStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = ApplicationStatus
        fields = ['id', 'code', 'name', 'color', 'order', 'is_active', 'is_final',
                  'required_fields', 'auto_callbacks', 'created_at']
        read_only_fields = ['created_at']

    def validate_required_fields(self, value):
        unknown = [key for key in value if key not in REQUIRABLE] if isinstance(value, list) else [value]
        if unknown:
            raise serializers.ValidationError(f'Неизвестные поля: {", ".join(map(str, unknown))}.')
        # Порядок — как в карточке заявки, без повторов
        return [key for key in REQUIRABLE if key in value]

    def validate_code(self, value):
        """
        Код уникален в пределах компании.

        Проверяем явно: company в сериализатор не входит, поэтому
        автоматический валидатор уникальности здесь не работает и дубль
        превратился бы в ошибку базы.
        """
        request = self.context.get('request')
        profile = getattr(getattr(request, 'user', None), 'profile', None)
        company_id = getattr(self.instance, 'company_id', None) or getattr(profile, 'company_id', None)

        queryset = ApplicationStatus.objects.filter(code=value, company_id=company_id)
        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError('Статус с таким кодом уже есть.')
        return value


class LeadOptionSerializer(serializers.ModelSerializer):
    """Вариант поля-меню заявки («30–50 млн», «Ипотека»…)."""
    # Общесистемный вариант правит только администратор — фронт прячет кнопки
    is_shared = serializers.SerializerMethodField()

    class Meta:
        model = LeadOption
        fields = ['id', 'field', 'name', 'name_en', 'name_uz', 'order', 'is_active', 'is_qualified', 'is_shared']
        # Уникальность проверяем сами: компания в сериализатор не входит
        validators = []

    def get_is_shared(self, obj):
        return obj.company_id is None

    def validate(self, data):
        from permissions.reference_scope import company_for_new_record

        field = data.get('field', getattr(self.instance, 'field', None))
        if self.instance is not None and field != self.instance.field:
            raise serializers.ValidationError({'field': 'Поле варианта не меняется: заведите новый.'})
        name = data.get('name', getattr(self.instance, 'name', ''))
        company_id = (self.instance.company_id if self.instance is not None
                      else getattr(company_for_new_record(self.context['request']), 'pk', None))
        same = LeadOption.objects.filter(company_id=company_id, field=field, name=name)
        if self.instance is not None:
            same = same.exclude(pk=self.instance.pk)
        if same.exists():
            raise serializers.ValidationError({'name': 'Такой вариант уже есть.'})
        if data.get('is_qualified') and field != LeadOption.Field.LEAD_QUALITY:
            raise serializers.ValidationError({'is_qualified': 'Отметка есть только у качества лида.'})
        return data


# --- Сериализаторы для Клиентов ---

class ClientFileSerializer(serializers.ModelSerializer):
    uploaded_by = EmployeeNameField()

    class Meta:
        model = ClientFile
        fields = ['id', 'file', 'comment', 'uploaded_at', 'uploaded_by']

    def to_representation(self, instance):
        from real_estate_project.media_access import build_media_url

        representation = super().to_representation(instance)
        # В файлах клиента лежат сканы документов — ссылка подписывается
        representation['file'] = build_media_url(instance.file)
        return representation


class ClientListSerializer(serializers.ModelSerializer):
    primary_phone_number = serializers.SerializerMethodField()

    class Meta:
        model = Client
        fields = ['id', 'full_name', 'primary_phone_number', 'email', 'created_at']
        read_only_fields = ['created_at']

    def get_primary_phone_number(self, obj):
        # Номера перебираются в памяти, а не запросом на каждого клиента.
        #
        # Здесь было `phone_numbers.filter(is_primary=True).first()` плюс
        # второй `.first()`. И то и другое — новый запрос к базе: `filter()`
        # и `first()` на связанном менеджере не смотрят в кеш
        # prefetch_related. Из-за этого `prefetch_related('phone_numbers')`,
        # добавленный в списки клиентов, встреч и платежей именно ради
        # этого поля, не давал ничего: список платежей делал около 3600
        # запросов. `all()` кеш использует — запросов остаётся ноль.
        phones = list(obj.phone_numbers.all())
        if not phones:
            return None
        for phone in phones:
            if phone.is_primary:
                return phone.phone_number
        return phones[0].phone_number


class ClientRowSerializer(ClientListSerializer):
    """
    Строка раздела «Клиенты»: к краткой карточке — статус и менеджер.

    Отдельный класс, а не поля в ClientListSerializer: тот вложен в списки
    встреч, сделок и платежей, и менеджер там стоил бы запроса на строку.
    """
    created_by = EmployeeNameField()

    class Meta(ClientListSerializer.Meta):
        fields = ClientListSerializer.Meta.fields + ['status', 'created_by']

class ClientPhoneNumberSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClientPhoneNumber
        fields = ['id', 'phone_number', 'is_primary']

class ClientLogSerializer(serializers.ModelSerializer):
    user = EmployeeNameField()
    class Meta:
        model = ClientLog
        fields = ['id', 'user', 'action', 'created_at']
        read_only_fields = ['created_at']

class ApplicationAuthorField(EmployeeNameField):
    """
    Кто завёл заявку: ФИО менеджера или пометка о внешнем источнике.

    Заявки с сайта и от партнёров создаёт не сотрудник, и поле
    «Кем создана» оставалось пустым — такая заявка выглядела как
    потерянные данные. Ответственного за неё менеджера назначают
    отдельно, а источник виден сразу.

    Без сотрудника заявка подписывается по источнику: «Заявка с сайта»
    только для источника «Интернет», всё остальное (загрузка лидов из
    файла, автоматические записи) — «Система». Иначе лид, загруженный
    из рекламного кабинета, выглядел бы как пришедший с сайта.
    """

    EXTERNAL = 'Заявка с сайта'
    SYSTEM = 'Система'

    def get_attribute(self, instance):
        # Поле отдаёт пометку и тогда, когда сотрудника нет: без этого
        # DRF подставил бы None, не вызывая to_representation
        author = getattr(instance, 'created_by', None)
        if author:
            return author
        source = getattr(instance, 'source', None)
        return self.EXTERNAL if source == Application.ApplicationSource.INTERNET else self.SYSTEM

    def to_representation(self, value):
        if isinstance(value, str):
            return value
        return super().to_representation(value)


# --- Сериализаторы для Заявок ---
class ApplicationListSerializer(serializers.ModelSerializer):
    client = serializers.StringRelatedField()
    precise_source = serializers.StringRelatedField()
    lead_source_name = serializers.CharField(source='lead_source.name', default=None, read_only=True)
    # Заявка с сайта приходит без сотрудника: в списке поле «Кем создана»
    # оставалось пустым, и такие заявки выглядели как потерянные данные
    created_by = ApplicationAuthorField()
    # Для доски заявок: кто ведёт (кружок с инициалами и фильтр по
    # менеджерам), чей это клиент и ближайшая незакрытая задача. Задачи
    # добавляет список (with_next_task); без них поля пустые
    created_by_id = serializers.IntegerField(read_only=True, allow_null=True)
    client_id = serializers.IntegerField(read_only=True)
    next_task_deadline = serializers.SerializerMethodField()
    open_tasks_count = serializers.SerializerMethodField()
    # Чужая заявка, найденная поиском: видно, кто её ведёт, карточка закрыта
    is_foreign = serializers.SerializerMethodField()

    class Meta:
        model = Application
        fields = ['id', 'status', 'source', 'lead_source_name', 'client', 'precise_source',
                  'created_by', 'created_at', 'created_by_id', 'client_id',
                  'next_task_deadline', 'open_tasks_count', 'is_foreign',
                  # Номера вариантов: по ним доска знает, чего не хватает
                  # для следующего этапа, ещё до запроса на сервер
                  *LEAD_FIELDS]
        read_only_fields = fields

    def get_is_foreign(self, obj):
        return bool(getattr(obj, 'is_foreign', False))

    def get_next_task_deadline(self, obj):
        value = getattr(obj, 'next_task_deadline', None)
        return value.isoformat() if value is not None else None

    def get_open_tasks_count(self, obj):
        return getattr(obj, 'open_tasks_count', None) or 0

class ApplicationLogSerializer(serializers.ModelSerializer):
    user = EmployeeNameField()
    class Meta:
        model = ApplicationLog
        fields = ['id', 'user', 'action', 'created_at']
        read_only_fields = ['created_at']

class RejectionReasonSerializer(serializers.ModelSerializer):
    class Meta:
        model = RejectionReason
        fields = '__all__'
        # Компанию проставляет представление по профилю: иначе запись
        # справочника можно было бы перенести в чужую компанию
        read_only_fields = ['company']

# --- Сериализаторы для Встреч ---

class MeetingLogSerializer(serializers.ModelSerializer):
    user = EmployeeNameField()
    class Meta:
        model = MeetingLog
        fields = ['id', 'user', 'action', 'created_at']
        read_only_fields = ['created_at']

class MeetingSerializer(serializers.ModelSerializer):
    client = ClientListSerializer(read_only=True)
    client_id = serializers.IntegerField(write_only=True)
    application_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    creator = EmployeeNameField()
    executor = EmployeeNameField()
    executor_id = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), source='executor')
    interested_building = BuildingMiniSerializer(read_only=True)
    interested_building_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    is_overdue = serializers.BooleanField(read_only=True)
    logs = MeetingLogSerializer(many=True, read_only=True)

    class Meta:
        model = Meeting
        fields = [
            'id', 'client', 'client_id', 'application_id', 'status', 'planned_date', 'actual_date',
            'creator', 'executor', 'executor_id', 'comment', 'result_comment',
            'interested_building', 'interested_building_id', 'is_auto_created',
            'is_overdue', 'created_at', 'logs', 'is_deleted', 'deleted_at'
        ]
        read_only_fields = [
            'is_auto_created', 'is_overdue', 'created_at', 'logs', 'creator',
            'is_deleted', 'deleted_at',
        ]
        extra_kwargs = {
            'planned_date': {'required': True},
        }

    def validate_executor_id(self, value):
        """Проверяем что исполнитель из доступной компании"""
        request_user = self.context['request'].user
        if not request_user.is_superuser and hasattr(request_user, 'profile') and not request_user.profile.is_system_admin:
            if request_user.profile.company and hasattr(value, 'profile') and value.profile.company != request_user.profile.company:
                raise serializers.ValidationError('Исполнитель не принадлежит вашей компании.')
        return value

    def validate_client_id(self, value):
        """Проверяем scope-доступ к клиенту"""
        from permissions.backends import get_filtered_queryset
        from .models import Client
        user = self.context['request'].user
        if not get_filtered_queryset(user, Client.objects.filter(pk=value), 'CLIENT').exists():
            raise serializers.ValidationError('Клиент не найден или недоступен.')
        return value

    def validate_application_id(self, value):
        """Проверяем scope-доступ к заявке — она не проверялась наравне с клиентом"""
        if value is None:
            return value
        from permissions.backends import get_filtered_queryset
        user = self.context['request'].user
        if not get_filtered_queryset(
            user, Application.objects.filter(pk=value), 'APPLICATION'
        ).exists():
            raise serializers.ValidationError('Заявка не найдена или недоступна.')
        return value

    def validate_interested_building_id(self, value):
        """Проверяем scope-доступ к зданию"""
        if value is None:
            return value
        from apps.realty.views import _filter_by_company_scope
        from apps.realty.models import Building
        user = self.context['request'].user
        if not _filter_by_company_scope(user, Building.objects.filter(pk=value), 'project__company', 'BUILDING').exists():
            raise serializers.ValidationError('Здание не найдено или недоступно.')
        return value

    def validate_planned_date(self, value):
        """
        Новую встречу нельзя назначить в прошлом.

        Такая встреча сразу попадала в просроченные, а через неделю
        закрывалась автоматически как несостоявшаяся. У существующей встречи
        дату оставляем редактируемой: перенос назад бывает нужен, чтобы
        привести запись в соответствие с тем, как всё прошло на самом деле.
        """
        from django.utils import timezone as dj_timezone

        if self.instance is None and value and value < dj_timezone.now():
            raise serializers.ValidationError(
                'Плановая дата в прошлом. Если встреча уже прошла, создайте её '
                'и сразу закройте результатом.'
            )
        return value

    def validate(self, data):
        """
        Проверяем, что при закрытии встречи (успешном или нет)
        обязательно указан комментарий с результатом.
        """
        status = data.get('status')
        result_comment = data.get('result_comment')

        # Проверяем только при изменении статуса на "закрывающий"
        if status in [Meeting.MeetingStatus.COMPLETED, Meeting.MeetingStatus.CANCELLED]:
            if not result_comment:
                raise serializers.ValidationError({
                    "result_comment": "Необходимо указать результат встречи при ее закрытии."
                })
            # Без фактической даты нельзя понять, когда встреча реально прошла
            actual_date = data.get('actual_date') or getattr(self.instance, 'actual_date', None)
            if status == Meeting.MeetingStatus.COMPLETED and not actual_date:
                raise serializers.ValidationError({
                    "actual_date": "Укажите фактическую дату состоявшейся встречи."
                })
        return data

# --- Детальные сериализаторы ---
class ClientDetailSerializer(serializers.ModelSerializer):
    def validate_email(self, value):
        """
        Email уникален внутри компании.

        Один и тот же человек может быть клиентом нескольких компаний —
        это разные карточки, поэтому глобальной уникальности больше нет,
        а совпадение внутри компании проверяем сами.
        """
        if not value:
            return value

        request = self.context.get('request')
        profile = getattr(getattr(request, 'user', None), 'profile', None)
        company_id = getattr(self.instance, 'company_id', None) or getattr(profile, 'company_id', None)

        queryset = Client.objects.filter(email=value, company_id=company_id)
        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError('Клиент с таким email уже есть в вашей компании.')
        return value

    def validate_status(self, value):
        """Архивировать клиента с незакрытой сделкой нельзя — работа не окончена."""
        if value != Client.ClientStatus.ARCHIVED or self.instance is None:
            return value
        if self.instance.status == Client.ClientStatus.ARCHIVED:
            return value

        from apps.deals.models import Deal

        active = self.instance.deals.filter(status=Deal.DealStatus.IN_PROGRESS)
        if active.exists():
            numbers = ", ".join(f"№{deal.id}" for deal in active[:5])
            raise serializers.ValidationError(
                f'По клиенту идут сделки: {numbers}. Сначала завершите или отмените их.'
            )

        # Брони клиента держат его так же, как сделки: по снятой в архив
        # карточке менеджер потерял бы контакты посреди живой брони
        from apps.deals.models import Booking

        bookings = self.instance.bookings.filter(status__in=Booking.LIVE_STATUSES)
        if bookings.exists():
            numbers = ", ".join(f"№{booking.id}" for booking in bookings[:5])
            raise serializers.ValidationError(
                f'По клиенту есть брони: {numbers}. Сначала снимите их или оформите в сделку.'
            )
        return value

    def validate_relatives(self, value):
        """
        Родственниками могут быть только клиенты той же компании.

        Один и тот же человек, заведённый в двух компаниях, — это две разные
        карточки, и связывать их между собой нельзя: иначе через связь видно
        клиента соседней компании.
        """
        if not value:
            return value
        request = self.context.get('request')
        instance_company_id = getattr(self.instance, 'company_id', None)
        if instance_company_id is None and request is not None:
            profile = getattr(request.user, 'profile', None)
            instance_company_id = getattr(profile, 'company_id', None)
        if instance_company_id is None:
            return value

        foreign = [c.pk for c in value if c.company_id != instance_company_id]
        if foreign:
            raise serializers.ValidationError(
                f'Клиенты {sorted(foreign)} принадлежат другой компании.'
            )
        return value

    applications = ApplicationListSerializer(many=True, read_only=True)
    logs = serializers.SerializerMethodField()
    logs_total = serializers.SerializerMethodField()

    def get_logs(self, obj):
        # select_related('user'): автор записи выводится как ФИО
        # (EmployeeNameField), и без этого журнал стоил по запросу
        # на каждую из 50 строк
        recent = obj.logs.select_related('user')[:LOG_PAGE_SIZE]
        return ClientLogSerializer(recent, many=True).data

    def get_logs_total(self, obj):
        return obj.logs.count()
    phone_numbers = ClientPhoneNumberSerializer(many=True, required=False)
    meetings = MeetingSerializer(many=True, read_only=True)
    files = ClientFileSerializer(many=True, read_only=True)

    phone_number = serializers.CharField(write_only=True, required=False)
    # Подтверждение, что клиент-дубликат заводится осознанно: без него
    # совпадение по телефону, ПИНФЛ или паспорту отклоняется
    confirm_duplicate = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = Client
        fields = [
            'id', 'full_name', 'email', 'date_of_birth', 'gender', 'status',
            'marital_status', 'passport_series', 'passport_number', 'passport_issued_by',
            'passport_issued_date', 'inn', 'pinfl', 'registration_address', 'billing_address',
            'comment', 'relatives', 'created_at', 'updated_at',
            'created_by', 'applications', 'logs', 'logs_total', 'phone_numbers',
            'phone_number', 'meetings', 'files', 'confirm_duplicate'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'created_by']

    # Поля, по совпадению которых клиент считается тем же человеком
    DUPLICATE_LABELS = {
        'phone': 'номеру телефона',
        'pinfl': 'ПИНФЛ',
        'passport': 'серии и номеру паспорта',
    }

    def _company_id(self):
        """Компания карточки: у существующей — своя, у новой — компания сотрудника."""
        company_id = getattr(self.instance, 'company_id', None)
        if company_id is not None:
            return company_id
        request = self.context.get('request')
        profile = getattr(getattr(request, 'user', None), 'profile', None)
        return getattr(profile, 'company_id', None)

    def _submitted_phones(self, data):
        """Телефоны из запроса в том виде, в котором они хранятся."""
        from .phones import normalize_phone

        numbers = []
        single = data.get('phone_number')
        if single:
            numbers.append(single)
        for item in data.get('phone_numbers') or []:
            number = item.get('phone_number') if isinstance(item, dict) else None
            if number:
                numbers.append(number)
        return [normalize_phone(number) for number in numbers]

    def _find_duplicates(self, data):
        """
        Клиенты той же компании, похожие на вводимого.

        Один и тот же человек заводился дважды: карточки «Кодиров Кобилжон
        Кахрамон» с одним и тем же телефоном отличались только ID. Сравниваем
        по телефону, ПИНФЛ и паспорту — тому, что принадлежит человеку, а не
        написанию имени.
        """
        from django.db.models import Q

        company_id = self._company_id()
        queryset = Client.objects.filter(company_id=company_id)
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)

        def current(field):
            """
            Значение поля, которое нужно проверить.

            У существующей карточки проверяем только то, что сейчас меняют:
            иначе правка клиента, у которого дубль уже есть в базе, упиралась
            бы в предупреждение при каждом сохранении.
            """
            if field not in data:
                return ''
            value = str(data.get(field) or '').strip()
            if self.instance is not None and value == str(getattr(self.instance, field, '') or '').strip():
                return ''
            return value

        matches = {}

        phones = [number for number in self._submitted_phones(data) if number]
        if phones and self.instance is not None:
            # Номера, которые у карточки уже были, заново не проверяем
            known = set(self.instance.phone_numbers.values_list('phone_number', flat=True))
            phones = [number for number in phones if number not in known]
        if phones:
            for client in queryset.filter(phone_numbers__phone_number__in=phones).distinct():
                matches.setdefault(client.pk, (client, 'phone'))

        pinfl = current('pinfl')
        if pinfl:
            for client in queryset.filter(pinfl=pinfl):
                matches.setdefault(client.pk, (client, 'pinfl'))

        series, number = current('passport_series'), current('passport_number')
        if series and number:
            for client in queryset.filter(
                Q(passport_series__iexact=series) & Q(passport_number=number)
            ):
                matches.setdefault(client.pk, (client, 'passport'))

        return list(matches.values())

    # Формат документов. Проверяется только то, что сейчас вводят или
    # меняют: в базе уже лежат записи вроде «Шахабжанова Январкхон ХХХ»
    # и ПИНФЛ из трёх цифр, и если требовать формат от всей карточки,
    # менеджер не сможет сохранить даже исправленный телефон такого
    # клиента. Новые и исправленные данные при этом уже чистые.
    IDENTITY_FORMATS = {
        'pinfl': (r'^\d{14}$', 'ПИНФЛ — ровно 14 цифр.'),
        'inn': (r'^\d{9}$', 'ИНН (СТИР) — ровно 9 цифр.'),
        'passport_series': (r'^[A-ZА-ЯЁ]{2}$', 'Серия паспорта — две буквы, например AA.'),
        'passport_number': (r'^\d{7}$', 'Номер паспорта — ровно 7 цифр.'),
    }

    # Поля документов, которые вставляют с пробелами — из скана или Excel
    SPACED_IDENTITY_FIELDS = ('pinfl', 'inn', 'passport_series', 'passport_number')

    def to_internal_value(self, data):
        """
        Убирает пробелы в номерах документов до проверки длины.

        ПИНФЛ вставляют как «1234 5678 9012 34»: 17 символов упирались
        в ограничение модели (14) и давали непонятную ошибку о длине
        поля вместо нормально сохранённого номера.
        """
        if isinstance(data, dict):
            data = data.copy()
            for field in self.SPACED_IDENTITY_FIELDS:
                value = data.get(field)
                if isinstance(value, str):
                    data[field] = re.sub(r'\s+', '', value)
        return super().to_internal_value(data)

    def _changed_value(self, data, field):
        """
        Введённое значение поля, если оно отличается от сохранённого.

        Пустая строка — поля нет в запросе, оно пустое или его не меняли:
        проверять нечего.
        """
        if field not in data:
            return ''
        value = str(data.get(field) or '').strip()
        if not value:
            return ''
        if self.instance is not None and value == str(getattr(self.instance, field, '') or '').strip():
            return ''
        return value

    def _validate_identity(self, data):
        """
        Проверка формата паспорта, ПИНФЛ, ИНН и ФИО.

        Заказчик показал на записи «Шахабжанова Январкхон ХХХ» и ПИНФЛ,
        заполненный произвольными символами: эти данные идут в договор,
        и опечатку потом ищут вручную по всей базе. Значения заодно
        приводятся к единому виду — серия паспорта в верхнем регистре,
        цифровые поля без пробелов.
        """
        errors = {}

        for field, (pattern, message) in self.IDENTITY_FORMATS.items():
            value = self._changed_value(data, field)
            if not value:
                continue
            normalized = re.sub(r'\s+', '', value).upper()
            if not re.match(pattern, normalized):
                errors[field] = message
            else:
                data[field] = normalized

        full_name = self._changed_value(data, 'full_name')
        if full_name:
            # Цифры и «ХХХ» вместо отчества — то, что заказчик нашёл в базе
            if re.search(r'\d', full_name):
                errors['full_name'] = 'ФИО не должно содержать цифр.'
            elif re.search(r'(.)\1{2,}', full_name, flags=re.IGNORECASE):
                errors['full_name'] = (
                    'Проверьте ФИО: одна и та же буква повторяется три раза подряд '
                    '(заполнители вида «ХХХ» в договор попадать не должны).'
                )
            elif len([part for part in re.split(r'[\s-]+', full_name) if len(part) > 1]) < 2:
                errors['full_name'] = 'Укажите фамилию и имя полностью.'

        if errors:
            raise serializers.ValidationError(errors)
        return data

    def validate(self, data):
        data = super().validate(data)
        data = self._validate_identity(data)
        # Флаг служебный: в модели такого поля нет
        confirmed = data.pop('confirm_duplicate', False)
        duplicates = self._find_duplicates(data)
        if duplicates and not confirmed:
            listed = "; ".join(
                f"«{client.full_name}» (ID {client.pk}) — по {self.DUPLICATE_LABELS[reason]}"
                for client, reason in duplicates[:5]
            )
            raise serializers.ValidationError({
                'duplicate_client': [
                    f'Такой клиент уже есть: {listed}. Откройте карточку или '
                    f'подтвердите создание, если это другой человек.'
                ],
                'duplicates': [
                    {'id': client.pk, 'full_name': client.full_name, 'match': reason}
                    for client, reason in duplicates[:5]
                ],
            })
        return data

    def create(self, validated_data):
        validated_data.pop('confirm_duplicate', None)
        phone_numbers_data = validated_data.pop('phone_numbers', [])
        initial_phone = validated_data.pop('phone_number', None)
        client = Client.objects.create(**validated_data)
        if initial_phone:
            ClientPhoneNumber.objects.create(client=client, phone_number=initial_phone, is_primary=True)
        elif phone_numbers_data:
            for phone_data in phone_numbers_data:
                ClientPhoneNumber.objects.create(client=client, **phone_data)
        return client

    def update(self, instance, validated_data):
        validated_data.pop('confirm_duplicate', None)
        phone_numbers_data = validated_data.pop('phone_numbers', None)
        instance = super().update(instance, validated_data)

        if phone_numbers_data is not None:
            instance.phone_numbers.all().delete()
            for phone_data in phone_numbers_data:
                ClientPhoneNumber.objects.create(client=instance, **phone_data)
        return instance

class ApplicationDetailSerializer(serializers.ModelSerializer):
    created_by = ApplicationAuthorField()
    client = ClientDetailSerializer(read_only=True)
    client_id = serializers.IntegerField(write_only=True)
    lead_source_name = serializers.CharField(source='lead_source.name', default=None, read_only=True)
    campaign = serializers.CharField(source='precise_source.name', default=None, read_only=True)
    logs = serializers.SerializerMethodField()
    logs_total = serializers.SerializerMethodField()

    def get_logs(self, obj):
        # select_related('user'): автор записи выводится как ФИО
        # (EmployeeNameField), и без этого журнал стоил по запросу
        # на каждую из 50 строк
        recent = obj.logs.select_related('user')[:LOG_PAGE_SIZE]
        return ApplicationLogSerializer(recent, many=True).data

    def get_logs_total(self, obj):
        return obj.logs.count()
    rejection_reason = RejectionReasonSerializer(read_only=True)
    rejection_reason_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    # Кто ведёт заявку. Меняется здесь, только чтобы назначить менеджера и
    # перевести на этап одним действием; просто передать — ApplicationTransferView
    created_by_id = serializers.IntegerField(read_only=True, allow_null=True)
    responsible_id = serializers.IntegerField(write_only=True, required=False)
    # Чего не хватает для этапа, на котором заявка стоит: она могла попасть
    # на него сама, по событию
    missing_fields = serializers.SerializerMethodField()

    def get_missing_fields(self, obj):
        return missing_fields(required_for(obj.company_id, obj.status), obj)
    meetings = MeetingSerializer(many=True, read_only=True)
    # Статус проверяется по настраиваемому справочнику, а не по зашитому
    # списку choices: иначе добавленный в настройках статус никуда не применялся
    status = serializers.CharField(required=False)
    # Оформление статуса берётся из справочника — фронт не хранит цвета сам
    status_info = serializers.SerializerMethodField()

    def _status_queryset(self, company_id=None):
        """
        Статусы, доступные заявке: своей компании и общесистемные.

        Без этого ограничения компания могла поставить заявке статус
        из воронки соседней компании.
        """
        from django.db.models import Q

        if company_id is None:
            company_id = getattr(self.instance, 'company_id', None)
        if company_id is None:
            request = self.context.get('request')
            profile = getattr(getattr(request, 'user', None), 'profile', None)
            company_id = getattr(profile, 'company_id', None)

        queryset = ApplicationStatus.objects.all()
        if company_id is None:
            return queryset.filter(company__isnull=True)
        return queryset.filter(Q(company_id=company_id) | Q(company__isnull=True))

    def get_status_info(self, obj):
        status = self._status_queryset(obj.company_id).filter(code=obj.status).first()
        if status is None:
            return {'code': obj.status, 'name': obj.get_status_display(),
                    'color': '#9e9e9e', 'is_final': False}
        return {'code': status.code, 'name': status.name,
                'color': status.color, 'is_final': status.is_final}

    def validate(self, data):
        data = super().validate(data)
        status_value = data.get('status', getattr(self.instance, 'status', None))
        reason_id = data.get('rejection_reason_id', ...)
        if reason_id is ...:
            reason_id = getattr(self.instance, 'rejection_reason_id', None)

        # Аналитика причин отказов строилась на выборочно заполненном поле:
        # закрывающие статусы теперь требуют указать причину
        rejection_statuses = {
            Application.ApplicationStatusChoices.JUNK,
            Application.ApplicationStatusChoices.REJECTED,
        }
        if status_value in rejection_statuses and not reason_id:
            raise serializers.ValidationError({
                'rejection_reason_id': 'Укажите причину: она нужна для аналитики отказов.'
            })
        self._align_source(data)
        self._check_lead_options(data)
        self._check_responsible(data)
        self._check_stage(data)
        return data

    def _company_id(self, data):
        """Компания заявки: своя или, у новой, компания её клиента."""
        if self.instance is not None:
            return self.instance.company_id
        company_id = Client.objects.filter(pk=data.get('client_id')).values_list('company_id', flat=True).first()
        if company_id is None:
            company_id = getattr(getattr(self.context['request'].user, 'profile', None), 'company_id', None)
        return company_id

    def _check_lead_options(self, data):
        """Вариант — из своего поля, своей компании и действующий."""
        for key in LEAD_FIELDS:
            option = data.get(key)
            if option is None or option.pk == getattr(self.instance, f'{key}_id', None):
                continue
            if option.field != key or not option.is_active or option.company_id not in (None, self._company_id(data)):
                raise serializers.ValidationError({key: 'Такого варианта нет в списке.'})

    def _check_responsible(self, data):
        from .transfer import can_transfer, find_assignee

        if 'responsible_id' not in data:
            return
        user_id = data.pop('responsible_id')
        if self.instance is not None and user_id == self.instance.created_by_id:
            return
        if self.instance is None or not can_transfer(self.context['request'].user, self.instance):
            raise serializers.ValidationError({'responsible_id': 'Нет права передавать эту заявку.'})
        assignee = find_assignee(self.instance.company_id, user_id)
        if assignee is None:
            raise serializers.ValidationError({'responsible_id': 'Сотрудник не найден или не работает в компании.'})
        data['created_by'] = assignee

    def _check_stage(self, data):
        """
        На новый этап — только с заполненными полями этого этапа.

        Проверяется смена этапа, а не любая правка: заявку, которая уже
        стоит на этапе без данных, нужно мочь сохранить, чтобы их внести.
        """
        status = data.get('status')
        if not status or status == getattr(self.instance, 'status', Application.ApplicationStatusChoices.NEW):
            return
        required = required_for(self._company_id(data), status)
        changes = dict(data)
        if self.instance is None:
            # Новую заявку ведёт тот, кто её заводит
            changes['created_by'] = self.context['request'].user
        missing = missing_fields(required, self.instance, changes)
        if missing:
            names = ', '.join(REQUIRABLE_LABELS[key].lower() for key in missing)
            raise serializers.ValidationError({
                'detail': [f'Заполните для этого этапа: {names}.'],
                'missing_fields': missing,
            })

    def validate_status(self, value):
        if not value:
            return value
        available = self._status_queryset()
        if available.filter(code=value, is_active=True).exists():
            return value
        # Справочник может быть пуст на старых установках — тогда работает
        # прежний зашитый список
        if not available.filter(is_active=True).exists():
            valid = dict(Application.ApplicationStatusChoices.choices)
            if value in valid:
                return value
        raise serializers.ValidationError(
            f'Статус «{value}» не найден среди активных статусов заявок вашей компании.'
        )

    class Meta:
        model = Application
        fields = [
            'id', 'client', 'client_id', 'status', 'source', 'lead_source', 'lead_source_name',
            'precise_source', 'campaign', *UTM_FIELDS,
            'interested_projects', 'interested_property_type',
            'min_area', 'max_area', 'min_floor', 'max_floor',
            *LEAD_FIELDS, 'missing_fields',
            'notes', 'created_by', 'created_by_id', 'responsible_id', 'created_at', 'updated_at',
            'rejection_reason', 'rejection_reason_id', 'logs', 'meetings',
            'status_info', 'status_changed_at', 'is_deleted', 'deleted_at', 'logs_total'
        ]
        # Признак удаления меняется только кнопками удаления и восстановления
        # Метки пришли из рекламы: переписанные вручную, они ничего не доказывают
        read_only_fields = ['created_at', 'updated_at', 'status_changed_at', 'is_deleted', 'deleted_at', *UTM_FIELDS]

    def _align_source(self, data):
        """
        Держит тип и источник согласованными: у «Instagram» тип — соцсети.

        Выбран источник — тип берётся у него. Сменили только тип — прежний
        источник другого типа больше не подходит и снимается.
        """
        lead_source = data.get('lead_source')
        if lead_source:
            # Администратор видит источники всех компаний, но заявке подходит
            # только источник её собственной
            company_id = self.instance.company_id if self.instance else Client.objects.filter(
                pk=data.get('client_id')).values_list('company_id', flat=True).first()
            if lead_source.company_id not in (None, company_id):
                raise serializers.ValidationError({'lead_source': 'Источник принадлежит другой компании.'})
            data['source'] = lead_source.source_type
        elif 'source' in data and 'lead_source' not in data and self.instance is not None:
            current = self.instance.lead_source
            if current and current.source_type != data['source']:
                data['lead_source'] = None

    def validate_lead_source(self, value):
        """Только источники своей компании и общесистемные, и только действующие."""
        from permissions.reference_scope import scope_reference_queryset

        if value is None or value.pk == getattr(self.instance, 'lead_source_id', None):
            return value
        user = self.context['request'].user
        if not scope_reference_queryset(user, LeadSource.objects.filter(pk=value.pk, is_active=True)).exists():
            raise serializers.ValidationError('Источник не найден или отключён.')
        return value

    def validate_client_id(self, value):
        """Проверяем scope-доступ к клиенту"""
        from permissions.backends import get_filtered_queryset
        from .models import Client
        user = self.context['request'].user
        if not get_filtered_queryset(user, Client.objects.filter(pk=value), 'CLIENT').exists():
            raise serializers.ValidationError('Клиент не найден или недоступен.')
        return value

    def validate_interested_projects(self, value):
        """
        Интересующие ЖК — только доступные пользователю.

        Поле принимало любой ЖК по идентификатору: в заявку компании А
        попадал проект компании Б, а вместе с ним — его название в выдаче
        и чужие цифры в отчётах по проектам.
        """
        if not value:
            return value
        from apps.realty.models import Project
        from apps.realty.views import _filter_by_company_scope

        user = self.context['request'].user
        ids = [project.pk for project in value]
        allowed = set(_filter_by_company_scope(
            user, Project.objects.filter(pk__in=ids), 'company', 'PROJECT'
        ).values_list('pk', flat=True))
        denied = sorted(set(ids) - allowed)
        if denied:
            raise serializers.ValidationError(
                'Проекты %s не найдены или недоступны.' % denied)
        return value

    def create(self, validated_data):
        validated_data['client_id'] = validated_data.pop('client_id')
        return super().create(validated_data)

# --- Публичные сериализаторы ---
class PublicApplicationSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=255, required=False)
    phone_number = serializers.CharField(max_length=20)
    # Необязателен: по меткам тип определяется сам, а без них это сайт
    source = serializers.ChoiceField(
        choices=Application.ApplicationSource.choices, default=Application.ApplicationSource.INTERNET)
    notes = serializers.CharField(required=False, allow_blank=True)
    # Метки рекламы: либо готовые значения, либо адрес страницы с ними.
    # Длину не проверяем: длинная метка не повод потерять заявку, её обрежут
    page_url = serializers.CharField(required=False, allow_blank=True)
    utm_source = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    utm_medium = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    utm_campaign = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    utm_content = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    utm_term = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    def validate_phone_number(self, value):
        if not value.replace('+', '').isdigit():
            raise serializers.ValidationError("Номер телефона должен содержать только цифры и знак '+'")
        return value

# --- Источники обращений ---
class LeadSourceTagSerializer(serializers.ModelSerializer):
    # Чью метку видит пользователь: свою можно удалить, общесистемную — нет
    is_shared = serializers.SerializerMethodField()

    class Meta:
        model = LeadSourceTag
        fields = ['id', 'lead_source', 'value', 'is_shared']
        # Уникальность проверяем сами: встроенная проверка потребовала бы
        # компанию в запросе
        validators = []

    def get_is_shared(self, obj):
        return obj.company_id is None

    def validate_value(self, value):
        value = LeadSourceTag.normalize(clean_label(value))
        if not value:
            raise serializers.ValidationError('Введите метку.')
        return value

    def validate_lead_source(self, value):
        from permissions.reference_scope import scope_reference_queryset

        user = self.context['request'].user
        if not scope_reference_queryset(user, LeadSource.objects.filter(pk=value.pk)).exists():
            raise serializers.ValidationError('Источник не найден.')
        return value

    def validate(self, data):
        from permissions.reference_scope import is_admin

        user = self.context['request'].user
        # Метка администратора действует там же, где сам источник; остальные
        # заводят метки только для своей компании
        company = data['lead_source'].company if is_admin(user) else getattr(user.profile, 'company', None)
        if company is None and not is_admin(user):
            raise serializers.ValidationError('У вашего профиля не указана компания.')
        ensure_tag_is_free(company, data['value'])
        data['company'] = company
        return data


def ensure_tag_is_free(company, value):
    taken = LeadSourceTag.objects.filter(company=company, value=value).select_related('lead_source').first()
    if taken:
        raise serializers.ValidationError(
            {'value': f'Метка «{value}» уже привязана к источнику «{taken.lead_source.name}».'})


class LeadSourceSerializer(serializers.ModelSerializer):
    tags = serializers.SerializerMethodField()
    # Метки нового источника; дальше они добавляются и удаляются поштучно
    tag_values = serializers.ListField(
        child=serializers.CharField(allow_blank=True), write_only=True, required=False)
    is_shared = serializers.SerializerMethodField()

    class Meta:
        model = LeadSource
        fields = ['id', 'name', 'source_type', 'order', 'is_active', 'is_shared', 'tags', 'tag_values']

    def get_is_shared(self, obj):
        return obj.company_id is None

    def get_tags(self, obj):
        """Метки своей компании и общесистемные: чужие — не наше дело."""
        from permissions.reference_scope import is_admin

        user = self.context['request'].user
        own = getattr(getattr(user, 'profile', None), 'company_id', None)
        rows = [tag for tag in obj.tags.all()
                if tag.company_id is None or tag.company_id == own or is_admin(user)]
        return LeadSourceTagSerializer(rows, many=True, context=self.context).data

    def validate_tag_values(self, values):
        cleaned = [LeadSourceTag.normalize(clean_label(value)) for value in values]
        return list(dict.fromkeys(value for value in cleaned if value))

    def create(self, validated_data):
        values = validated_data.pop('tag_values', [])
        company = validated_data.get('company')
        if LeadSource.objects.filter(company=company, name__iexact=validated_data['name']).exists():
            raise serializers.ValidationError({'name': 'Такой источник уже есть.'})
        for value in values:
            ensure_tag_is_free(company, value)
        source = super().create(validated_data)
        LeadSourceTag.objects.bulk_create(
            [LeadSourceTag(company=company, lead_source=source, value=value) for value in values])
        return source

    def update(self, instance, validated_data):
        validated_data.pop('tag_values', None)
        name = validated_data.get('name', instance.name)
        if LeadSource.objects.filter(company=instance.company, name__iexact=name).exclude(pk=instance.pk).exists():
            raise serializers.ValidationError({'name': 'Такой источник уже есть.'})
        return super().update(instance, validated_data)


# --- СЕРИАЛИЗАТОР ДЛЯ ПОЛЬЗОВАТЕЛЕЙ ---
class UserSerializer(serializers.ModelSerializer):
    """ Сериализатор для вывода списка пользователей (менеджеров) """
    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name']