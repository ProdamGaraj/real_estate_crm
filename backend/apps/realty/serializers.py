from rest_framework import serializers
from apps.common import EmployeeNameField
from django.conf import settings
from django.db import models
from .models import (
    Project, Building, BuildingType, Property, PropertyLog, Layout, Discount, DiscountLog,
    BuildingLog, ProjectImage, BuildingImage
)


# --- "Листовые" сериализаторы (без зависимостей от других сериализаторов в этом файле) ---

class ProjectImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectImage
        fields = '__all__'
        read_only_fields = ['project']


class BuildingImageSerializer(serializers.ModelSerializer):
    class Meta:
        model = BuildingImage
        fields = '__all__'
        read_only_fields = ['building']

class BuildingTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = BuildingType
        fields = ['id', 'name']


class BuildingMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = Building
        fields = ['id', 'name']


class ProjectMiniSerializer(serializers.ModelSerializer):
    """
    Проект в карточке дома: только название и ссылка.

    Раньше здесь стоял ``ProjectListSerializer``, а он тянет ещё и список
    всех домов проекта — карточке дома он не нужен, клиентская часть берёт
    отсюда только ``name`` (тип ``ProjectMini``).
    """

    class Meta:
        model = Project
        fields = ['id', 'name', 'price_currency', 'deal_currency']


class LayoutMiniSerializer(serializers.ModelSerializer):
    # Возвращаем относительные пути вместо абсолютных URL
    main_layout_image = serializers.SerializerMethodField()
    extra_layout_image = serializers.SerializerMethodField()
    floor_plan_image = serializers.SerializerMethodField()
    usp_image = serializers.SerializerMethodField()

    class Meta:
        model = Layout
        fields = ['id', 'name', 'main_layout_image', 'extra_layout_image', 'floor_plan_image', 'usp_image']

    def get_main_layout_image(self, obj):
        return obj.main_layout_image.url if obj.main_layout_image else None

    def get_extra_layout_image(self, obj):
        return obj.extra_layout_image.url if obj.extra_layout_image else None

    def get_floor_plan_image(self, obj):
        return obj.floor_plan_image.url if obj.floor_plan_image else None

    def get_usp_image(self, obj):
        return obj.usp_image.url if obj.usp_image else None


class LayoutSerializer(serializers.ModelSerializer):
    # Возвращаем относительные пути вместо абсолютных URL
    # Фронтенд сам добавит правильный baseUrl
    main_layout_image = serializers.ImageField(required=False, allow_null=True)
    extra_layout_image = serializers.ImageField(required=False, allow_null=True)
    floor_plan_image = serializers.ImageField(required=False, allow_null=True)
    usp_image = serializers.ImageField(required=False, allow_null=True)

    class Meta:
        model = Layout
        fields = '__all__'
        read_only_fields = ['building']

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        # Возвращаем относительные пути для изображений
        image_fields = ['main_layout_image', 'extra_layout_image', 'floor_plan_image', 'usp_image']
        for field in image_fields:
            file_obj = getattr(instance, field)
            if file_obj:
                ret[field] = file_obj.url
            else:
                ret[field] = None
        return ret


class DiscountLogSerializer(serializers.ModelSerializer):
    user = EmployeeNameField()

    class Meta:
        model = DiscountLog
        fields = ['id', 'user', 'action', 'created_at']
        read_only_fields = ['created_at']


class BuildingLogSerializer(serializers.ModelSerializer):
    user = EmployeeNameField()

    class Meta:
        model = BuildingLog
        fields = ['id', 'user', 'action', 'created_at']
        read_only_fields = ['created_at']


# --- Сериализаторы Объектов (Property) ---

class PropertyOccupancyListSerializer(serializers.ListSerializer):
    """
    Занятость всего списка объектов — несколькими запросами, а не на каждый объект.

    Поля «активная сделка», «действующая бронь», «очередь броней» и «ждёт
    возврата» считались отдельными запросами к базе для каждого объекта. В доме
    на 900 объектов шахматка стоила около 2700 запросов: страница дома и
    страница проекта открывались десятки секунд. Здесь те же данные берутся
    четырьмя запросами на весь список, ответ при этом не меняется.
    """

    def to_representation(self, data):
        items = list(data.all() if isinstance(data, models.Manager) else data)
        self.child.load_occupancy(items)
        return [self.child.to_representation(item) for item in items]


class PropertyListSerializer(serializers.ModelSerializer):
    # Статуса «Бронь» у сделки больше нет: объект держит либо живая
    # сделка, либо отдельная бронь (см. active_booking_id)
    ACTIVE_DEAL_STATUSES = ('IN_PROGRESS', 'CLOSED_WON')

    layout = LayoutMiniSerializer(read_only=True)
    active_deal_id = serializers.SerializerMethodField()
    # Действующая бронь объекта и длина очереди за ней: статус «Бронь» сам
    # по себе не говорит, сколько человек стоит за объектом
    active_booking_id = serializers.SerializerMethodField()
    booking_queue_length = serializers.SerializerMethodField()
    booking_end_date = serializers.SerializerMethodField()
    # Расторгнутая сделка с невозвращёнными платежами, которая держит объект занятым
    pending_refund_deal_id = serializers.SerializerMethodField()
    # Цена объекта задана в валюте прайса его проекта
    price_currency = serializers.CharField(source='building.project.price_currency', read_only=True)

    class Meta:
        model = Property
        fields = [
            'id', 'unit_number', 'property_type', 'status', 'area', 'price', 'price_currency',
            'floor', 'entrance', 'riser', 'has_finishing', 'layout', 'description', 'active_deal_id',
            'pending_refund_deal_id', 'active_booking_id', 'booking_queue_length', 'booking_end_date',
            'pending_price',
        ]
        # Занятость объектов загружается на весь список сразу
        list_serializer_class = PropertyOccupancyListSerializer

    # --- Пакетная загрузка занятости ---

    def load_occupancy(self, properties):
        """
        Собирает занятость сразу для всех объектов списка.

        Порядок выбора записей повторяет прежний поштучный: сделка — по
        умолчанию модели (новые раньше), бронь и возврат — по убыванию id.
        Загруженное не сбрасывается, а дополняется: сериализатор может быть
        применён и к списку, и потом к отдельному объекту.
        """
        from apps.deals.models import Booking, Deal
        from apps.finances.models import Payment

        if not hasattr(self, '_loaded_ids'):
            self._loaded_ids = set()
            self._active_deals = {}
            self._active_bookings = {}
            self._queue_lengths = {}
            self._refund_deals = {}

        ids = [obj.pk for obj in properties
               if obj.pk is not None and obj.pk not in self._loaded_ids]
        if not ids:
            return
        self._loaded_ids.update(ids)

        # Живая сделка объекта: «В работе» или «Успешно закрыта»
        for property_id, deal_id in (
            Deal.objects
            .filter(property_id__in=ids, status__in=self.ACTIVE_DEAL_STATUSES)
            .order_by('-created_at', '-pk')
            .values_list('property_id', 'pk')
        ):
            self._active_deals.setdefault(property_id, deal_id)

        # Действующая бронь: по одной на объект (ограничение в базе)
        for property_id, booking_id, end_date in (
            Booking.objects
            .filter(property_id__in=ids, status=Booking.BookingStatus.ACTIVE)
            .order_by('-pk')
            .values_list('property_id', 'pk', 'end_date')
        ):
            self._active_bookings.setdefault(property_id, (booking_id, end_date))

        # Длина очереди броней за объектом
        self._queue_lengths.update(
            Booking.objects
            .filter(property_id__in=ids, status=Booking.BookingStatus.PENDING_QUEUE)
            .values_list('property_id')
            .annotate(total=models.Count('pk'))
            .values_list('property_id', 'total')
        )

        # Расторгнутая сделка с невозвращёнными платежами — она держит объект
        for property_id, deal_id in (
            Deal.objects
            .filter(property_id__in=ids, status=Deal.DealStatus.TERMINATED,
                    payments__status=Payment.PaymentStatus.TO_BE_RETURNED)
            .order_by('-pk')
            .values_list('property_id', 'pk')
        ):
            self._refund_deals.setdefault(property_id, deal_id)

    def _occupancy(self, obj):
        """
        Карты занятости. Для объекта, не попавшего в пакетную загрузку,
        данные берутся на лету: сериализатор могли применить и к одному
        объекту, минуя список.
        """
        if obj.pk not in getattr(self, '_loaded_ids', ()):
            self.load_occupancy([obj])
        return self

    def get_active_deal_id(self, obj):
        """
        Ищет активную сделку (не отмененную/расторгнутую/завершенную) для этого объекта
        и возвращает ее ID.
        """
        return self._occupancy(obj)._active_deals.get(obj.pk)

    def get_active_booking_id(self, obj):
        booking = self._occupancy(obj)._active_bookings.get(obj.pk)
        return booking[0] if booking else None

    def get_booking_end_date(self, obj):
        """До какого числа объект занят бронью: нужно и на шахматке."""
        booking = self._occupancy(obj)._active_bookings.get(obj.pk)
        return booking[1] if booking else None

    def get_booking_queue_length(self, obj):
        """Сколько броней ждёт очереди. Действующая бронь здесь не считается."""
        return self._occupancy(obj)._queue_lengths.get(obj.pk, 0)

    def get_pending_refund_deal_id(self, obj):
        """
        Занятый объект без живой сделки: после расторжения он ждёт возврата
        платежей. Карточка показывает, какая сделка его держит, — иначе в ней не
        было ни брони, ни перехода в сделку, и казалось, что бронь «не снимается».
        """
        if obj.status not in ('BOOKING', 'IN_DEAL', 'SOLD') or self.get_active_deal_id(obj):
            return None
        return self._occupancy(obj)._refund_deals.get(obj.pk)


class PropertyLogSerializer(serializers.ModelSerializer):
    user = EmployeeNameField()

    class Meta:
        model = PropertyLog
        fields = ['id', 'user', 'action', 'created_at']
        read_only_fields = ['created_at']


class PropertyDetailSerializer(serializers.ModelSerializer):
    """
    Ручное редактирование объекта.

    Статусы «Бронь», «Сделка в работе» и «Сделка проведена» ставит и снимает
    только сам процесс сделки — руками их менять нельзя, иначе проданный объект
    возвращается в подбор и продаётся повторно.
    """

    # Статусы, которыми управляет процесс брони и сделки, а не пользователь
    DEAL_MANAGED_STATUSES = (
        Property.PropertyStatus.BOOKING,
        Property.PropertyStatus.IN_DEAL,
        Property.PropertyStatus.SOLD,
    )

    class Meta:
        model = Property
        fields = ['status', 'description']

    def validate_status(self, value):
        current_status = self.instance.status if self.instance else None
        if value == current_status:
            return value

        if value in self.DEAL_MANAGED_STATUSES:
            raise serializers.ValidationError(
                'Этот статус выставляется автоматически при работе со сделкой.'
            )

        if current_status in self.DEAL_MANAGED_STATUSES:
            if current_status == Property.PropertyStatus.BOOKING:
                raise serializers.ValidationError(
                    'Объект забронирован. Сначала снимите бронь — или она снимется сама, '
                    'когда истечёт её срок.'
                )
            raise serializers.ValidationError(
                f'Объект занят сделкой (статус — «{self.instance.get_status_display()}»). '
                f'Сначала отмените или расторгните сделку.'
            )

        return value


# --- Сериализаторы Скидок (Discount) ---

class DiscountBuildingsScopeMixin:
    """
    Общая проверка домов, к которым привязывают скидку.

    Дома должны быть доступны пользователю: иначе скидку можно привязать
    к чужому проекту и раздать свои условия соседней компании.
    """

    def validate_buildings(self, value):
        from .views import _filter_by_company_scope

        if not value:
            return value

        request = self.context.get('request')
        if request is None:
            return value

        ids = [building.pk for building in value]
        accessible = _filter_by_company_scope(
            request.user, Building.objects.filter(pk__in=ids), 'project__company', 'BUILDING'
        )
        denied = set(ids) - set(accessible.values_list('pk', flat=True))
        if denied:
            raise serializers.ValidationError(
                f'Дома {sorted(denied)} не найдены или недоступны.'
            )
        return value

    def validate_payment_plans(self, value):
        """Только планы оплаты (типы с видом плана) своей компании или общие."""
        from permissions.reference_scope import scope_reference_queryset
        from apps.finances.models import PaymentType

        request = self.context.get('request')
        not_plans = [plan.name for plan in value if not plan.plan_kind]
        if not_plans:
            raise serializers.ValidationError(
                f'Это не планы оплаты: {", ".join(not_plans)}. Задайте им план в «Настройки» → «Финансы».')
        if request is not None:
            ids = [plan.pk for plan in value]
            visible = set(scope_reference_queryset(request.user, PaymentType.objects.filter(pk__in=ids))
                          .values_list('pk', flat=True))
            if set(ids) - visible:
                raise serializers.ValidationError('Планы оплаты не найдены или недоступны.')
        return value

    def validate(self, data):
        data = super().validate(data)
        start_date = data.get('start_date', getattr(self.instance, 'start_date', None))
        end_date = data.get('end_date', getattr(self.instance, 'end_date', None))
        if start_date and end_date and end_date < start_date:
            raise serializers.ValidationError(
                {'end_date': 'Дата окончания не может быть раньше даты начала.'}
            )
        return data


class DiscountListSerializer(DiscountBuildingsScopeMixin, serializers.ModelSerializer):
    buildings_info = serializers.StringRelatedField(source='buildings', many=True, read_only=True)
    payment_plans_info = serializers.StringRelatedField(source='payment_plans', many=True, read_only=True)

    class Meta:
        model = Discount
        # buildings доступно на запись: без него любая созданная скидка
        # становилась глобальной, хотя интерфейс предлагал выбрать дома
        fields = [
            'id', 'name', 'percentage_value', 'property_type', 'start_date', 'end_date',
            'buildings', 'buildings_info', 'payment_plans', 'payment_plans_info', 'comment', 'is_active',
        ]


class DiscountDetailSerializer(DiscountBuildingsScopeMixin, serializers.ModelSerializer):
    buildings_info = serializers.StringRelatedField(source='buildings', many=True, read_only=True)
    payment_plans_info = serializers.StringRelatedField(source='payment_plans', many=True, read_only=True)
    logs = DiscountLogSerializer(many=True, read_only=True)
    # Кто завёл и кто менял условия: в карточке были только идентификаторы,
    # и на вопрос «кто дал эту скидку» ответа не было
    created_by_name = EmployeeNameField(source='created_by')
    updated_by_name = EmployeeNameField(source='updated_by')

    class Meta:
        model = Discount
        fields = '__all__'
        # buildings убрано из read_only: привязку к домам нужно уметь менять.
        # company назначается по профилю создателя и вручную не переносится.
        read_only_fields = ['created_by', 'updated_by', 'created_at', 'updated_at', 'company']


# --- Сериализаторы Проектов (Project) ---

class ProjectListSerializer(serializers.ModelSerializer):
    buildings = BuildingMiniSerializer(many=True, read_only=True)
    company_name = serializers.CharField(source='company.name', read_only=True, allow_null=True)

    class Meta:
        model = Project
        fields = ['id', 'name', 'address', 'price_currency', 'deal_currency', 'created_at',
                  'buildings', 'company', 'company_name']
        read_only_fields = ['created_at']


# --- "Составные" сериализаторы (зависят от определенных выше) ---

class BuildingCardSerializer(serializers.ModelSerializer):
    """
    Дом без объектов: для списка домов проекта и для карточки проекта.

    И список домов, и карточка проекта отдавали каждый дом целиком — вместе
    со всеми его объектами, журналом изменений и вложенным проектом. Страница
    проекта показывает в таблице только название и этажность, а платила за это
    двумя запросами по ~2700 SQL каждый (дом на 900 объектов). Здесь остаются
    только собственные поля дома: ``project`` — идентификатором, как и ждёт
    клиентская часть (тип ``Building``).
    """

    building_type = BuildingTypeSerializer(read_only=True)
    building_type_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)

    class Meta:
        model = Building
        fields = '__all__'
        # project — только для чтения: дом создаётся внутри своего проекта
        # (его подставляет view), а в ответе остаётся идентификатором
        read_only_fields = ['project', 'created_by', 'updated_by', 'created_at', 'updated_at']


class BuildingSerializer(serializers.ModelSerializer):
    building_type = BuildingTypeSerializer(read_only=True)
    building_type_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    properties = PropertyListSerializer(many=True, read_only=True)
    project = ProjectMiniSerializer(read_only=True)
    logs = BuildingLogSerializer(many=True, read_only=True)
    gallery_images = BuildingImageSerializer(many=True, read_only=True)

    class Meta:
        model = Building
        fields = '__all__'
        read_only_fields = ['created_by', 'updated_by', 'created_at', 'updated_at']


class ProjectDetailSerializer(serializers.ModelSerializer):
    buildings = BuildingCardSerializer(many=True, read_only=True)
    gallery_images = ProjectImageSerializer(many=True, read_only=True)
    company_name = serializers.CharField(source='company.name', read_only=True, allow_null=True)

    class Meta:
        model = Project
        fields = '__all__'
        read_only_fields = ['created_by', 'updated_by', 'created_at', 'updated_at']

    def validate_company(self, value):
        """
        Компания проекта: обязательна при создании, меняется с оговорками.

        Раньше поле стояло в `read_only_fields`, и DRF молча выбрасывал его
        из запроса: страница отвечала 200, а компания оставалась прежней.
        """
        if value is None and not self.instance:
            raise serializers.ValidationError("Необходимо указать компанию для проекта.")
        if self.instance is not None and value == self.instance.company:
            return value

        # Импорт внутри метода: views импортирует этот модуль, на уровне
        # файла получилась бы кольцевая зависимость
        from .views import sees_all_companies

        request = self.context.get('request')
        user = getattr(request, 'user', None)
        sees_all = sees_all_companies(user, 'PROJECT')
        if self.instance is None:
            own_id = getattr(getattr(user, 'profile', None), 'company_id', None)
            if not sees_all and value.pk != own_id:
                raise serializers.ValidationError('Создать проект можно только в своей компании.')
            return value

        if not sees_all:
            raise serializers.ValidationError(
                'Передать проект другой компании может только тот, кто видит обе компании.')

        # Сделки и брони остались бы у прежней компании, а объекты ушли бы
        # к новой: отчёты и доступы разошлись бы необратимо
        from apps.deals.models import Booking, Deal

        deals = Deal.objects.filter(
            property__building__project=self.instance).exclude(company=value).count()
        bookings = Booking.objects.filter(
            property__building__project=self.instance).exclude(company=value).count()
        if deals or bookings:
            raise serializers.ValidationError(
                'По проекту есть записи другой компании: сделок %s, броней %s. '
                'Передать его нельзя — они остались бы у прежней компании.'
                % (deals, bookings))
        return value

class PublicImageLayoutSerializer(serializers.ModelSerializer):
    """ Сериализатор для планировок, отдает полные URL изображений """
    main_layout_image = serializers.SerializerMethodField()
    extra_layout_image = serializers.SerializerMethodField()
    floor_plan_image = serializers.SerializerMethodField()
    usp_image = serializers.SerializerMethodField()

    class Meta:
        model = Layout
        fields = ['id', 'name', 'main_layout_image', 'extra_layout_image', 'floor_plan_image', 'usp_image']

    def get_main_layout_image(self, obj):
        if obj.main_layout_image:
            return f"{settings.SITE_URL}{obj.main_layout_image.url}"
        return None
    def get_extra_layout_image(self, obj):
        if obj.extra_layout_image:
            return f"{settings.SITE_URL}{obj.extra_layout_image.url}"
        return None
    def get_floor_plan_image(self, obj):
        if obj.floor_plan_image:
            return f"{settings.SITE_URL}{obj.floor_plan_image.url}"
        return None
    def get_usp_image(self, obj):
        if obj.usp_image:
            return f"{settings.SITE_URL}{obj.usp_image.url}"
        return None


class PublicPropertySerializer(serializers.ModelSerializer):
    """ Сериализатор для объектов недвижимости (публичный) """
    # Партнёру без валюты цена непонятна
    price_currency = serializers.CharField(source='building.project.price_currency', read_only=True)
    layout = PublicImageLayoutSerializer(read_only=True)
    class Meta:
        model = Property
        fields = [
            'id', 'unit_number', 'property_type', 'status', 'area', 'price', 'price_currency',
            'floor', 'entrance', 'has_finishing', 'layout'
        ]

class PublicBuildingImageSerializer(serializers.ModelSerializer):
    """ Сериализатор для галереи дома (публичный) """
    image = serializers.SerializerMethodField()
    class Meta:
        model = BuildingImage
        fields = ['id', 'image', 'caption']
    def get_image(self, obj):
        return f"{settings.SITE_URL}{obj.image.url}"


class PublicBuildingDetailSerializer(serializers.ModelSerializer):
    """ Сериализатор для детальной карточки дома (публичный) """
    properties = PublicPropertySerializer(many=True, read_only=True)
    gallery_images = PublicBuildingImageSerializer(many=True, read_only=True)
    class Meta:
        model = Building
        fields = ['id', 'name', 'floors_count', 'status', 'properties', 'gallery_images']


class PublicProjectImageSerializer(serializers.ModelSerializer):
    """ Сериализатор для галереи проекта (публичный) """
    image = serializers.SerializerMethodField()
    class Meta:
        model = ProjectImage
        fields = ['id', 'image', 'caption']
    def get_image(self, obj):
        return f"{settings.SITE_URL}{obj.image.url}"


class PublicProjectListSerializer(serializers.ModelSerializer):
    """ Сериализатор для списка проектов (публичный) """
    logo = serializers.SerializerMethodField()
    class Meta:
        model = Project
        fields = ['id', 'name', 'address', 'logo']
    def get_logo(self, obj):
        if obj.logo:
            return f"{settings.SITE_URL}{obj.logo.url}"
        return None

class PublicProjectDetailSerializer(serializers.ModelSerializer):
    """ Сериализатор для детальной карточки проекта (публичный) """
    buildings = PublicBuildingDetailSerializer(many=True, read_only=True)
    gallery_images = PublicProjectImageSerializer(many=True, read_only=True)
    logo = serializers.SerializerMethodField()
    class Meta:
        model = Project
        fields = [
            'id', 'name', 'address', 'description', 'logo', 'usp_1',
            'usp_2', 'usp_3', 'buildings', 'gallery_images'
        ]
    def get_logo(self, obj):
        if obj.logo:
            return f"{settings.SITE_URL}{obj.logo.url}"
        return None


class PropertyRowSerializer(serializers.ModelSerializer):
    """Строка объекта без занятости и очереди — для простого списка."""
    price_currency = serializers.CharField(source='building.project.price_currency', read_only=True)

    class Meta:
        model = Property
        fields = ['id', 'unit_number', 'property_type', 'entrance', 'floor', 'area', 'status', 'price',
                  'price_currency', 'has_finishing']
