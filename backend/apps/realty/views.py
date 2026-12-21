import io
import logging
from decimal import Decimal, InvalidOperation

import pandas as pd
from django.http import HttpResponse
from rest_framework import generics, status
from rest_framework.pagination import CursorPagination
from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiParameter
from drf_spectacular.types import OpenApiTypes

logger = logging.getLogger(__name__)
from permissions.permissions import (
    DiscountPermission, ProjectPermission, BuildingPermission, 
    BuildingTypePermission, PropertyPermission, LayoutPermission,
    HasPartnerViewProjectsScope, HasPartnerViewBuildingsScope, HasPartnerViewLayoutsScope
)
from permissions.backends import can_user_perform_action
from real_estate_project.import_errors import import_error_message
from .serializers import (
    PublicProjectListSerializer, PublicProjectDetailSerializer, PublicBuildingDetailSerializer,
    PropertyLogSerializer,
)
from permissions.reference_scope import CompanyScopedReferenceMixin
from .filters import ProjectFilter, BuildingFilter, PropertyFilter
from .exports import PROPERTIES_EXPORT
from apps.table_export import ExcelExportMixin
from apps.common import excel_ready, format_field_change
from .models import (
    Project, Building, BuildingType, Property, PropertyLog, Layout, Discount, DiscountLog, BuildingLog, ProjectImage, BuildingImage
)
from apps.deals.occupancy import OCCUPIED_STATUSES
from .services import (
    apply_pending_price, apply_pending_prices_bulk, log_property, property_is_free, set_pending_price,
)
from .serializers import (
    ProjectListSerializer, ProjectDetailSerializer,
    BuildingSerializer, BuildingCardSerializer, BuildingTypeSerializer,  # <-- Добавьте BuildingMiniSerializer
    LayoutSerializer, PropertyDetailSerializer, PropertyRowSerializer,
    DiscountListSerializer, DiscountDetailSerializer, ProjectImageSerializer, BuildingImageSerializer, BuildingMiniSerializer
)


def _read_excel_price(row, column, index, errors_list):
    """
    Цена из ячейки или None.

    Нечитаемое значение не обрывает загрузку: строка попадает в отчёт,
    а остальные объекты обновляются.
    """
    value = row.get(column)
    if not pd.notna(value):
        return None
    try:
        return Decimal(str(value)).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        errors_list.append(
            f"Строка {index + 2}: не удалось прочитать цену «{value}» в столбце «{column}»"
        )
        return None


def _parse_excel_bool(value):
    """
    Разбор логического значения из Excel.

    bool("FALSE") — истина, поэтому прямое приведение к bool превращало
    все объекты из файла в «с отделкой», если столбец заполнен словами.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    return text in {'true', 'да', 'yes', '1', 'есть', '+', 'y'}


def sees_all_companies(user, resource_type=None):
    """
    Видит ли пользователь данные всех компаний.

    Те же три условия, по которым `_filter_by_company_scope` отдаёт выборку
    целиком. Вынесено отдельно, потому что права нужны не только на чтение:
    передать проект другой компании может лишь тот, кто обе компании видит, —
    иначе сотрудник уводил бы проект из своей компании в чужую.
    """
    if user is None or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = getattr(user, 'profile', None)
    if profile is None or not profile.is_active or profile.is_deleted:
        return False
    if profile.is_system_admin:
        return True
    return bool(resource_type
                and profile.has_permission_for_action('VIEW', resource_type, 'SYSTEM'))


def _filter_by_company_scope(user, queryset, company_field='company', resource_type=None):
    """
    Фильтрация queryset по доступным компаниям пользователя (scope-aware).

    company_field — путь к FK компании (например 'company', 'project__company',
    'building__project__company').

    resource_type — ресурс из Permission.Resource. Если у пользователя есть
    право VIEW на этот ресурс с областью SYSTEM, он видит записи всех компаний.

    Раньше «видит все компании» определялось областью РОЛИ
    (Role.scope == SYSTEM), а во всех остальных модулях — областью РАЗРЕШЕНИЯ.
    Из-за расхождения пользователь с системной ролью, но правами уровня
    «только свои», видел недвижимость всех компаний.
    """
    if user.is_superuser:
        return queryset
    if not hasattr(user, 'profile'):
        return queryset.none()
    
    profile = user.profile
    
    # Деактивированный или удалённый профиль — ничего не видит
    if not profile.is_active or profile.is_deleted:
        return queryset.none()
    
    if profile.is_system_admin:
        return queryset

    # Деактивированная компания — доступа нет
    if profile.company and not profile.company.is_active:
        return queryset.none()

    if resource_type and profile.has_permission_for_action('VIEW', resource_type, 'SYSTEM'):
        return queryset

    if profile.company:
        return queryset.filter(**{f'{company_field}': profile.company})
    
    return queryset.none()


# --- Views for Projects ---
class ProjectListView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, ProjectPermission]
    filterset_class = ProjectFilter
    
    def get_queryset(self):
        """
        Фильтрация проектов по доступным компаниям пользователя.
        """
        # Компания и список домов — заранее: на странице проектов иначе
        # по запросу на каждый проект и каждый его дом
        queryset = Project.objects.select_related('company').prefetch_related('buildings')
        return _filter_by_company_scope(self.request.user, queryset, 'company', 'PROJECT')
    
    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ProjectDetailSerializer
        return ProjectListSerializer

    def perform_create(self, serializer):
        """
        При создании проекта автоматически назначаем компанию пользователя.
        Системные администраторы могут указать компанию вручную.
        """
        user = self.request.user
        company = serializer.validated_data.get('company', None)
        
        # Если компания не указана в запросе — берём из профиля
        if company is None and hasattr(user, 'profile') and user.profile.company:
            company = user.profile.company
        
        if company is None:
            from rest_framework import serializers as drf_serializers
            raise drf_serializers.ValidationError(
                {'company': 'Необходимо указать компанию для проекта.'}
            )
        
        serializer.save(created_by=user, company=company)

class ProjectImageDetailView(generics.DestroyAPIView):
    """ View для удаления изображения из галереи """
    serializer_class = ProjectImageSerializer
    permission_classes = [IsAuthenticated, ProjectPermission]

    def get_queryset(self):
        project_pk = self.kwargs['project_pk']
        queryset = ProjectImage.objects.filter(project_id=project_pk)
        return _filter_by_company_scope(self.request.user, queryset, 'project__company', 'PROJECT')

class ProjectImageCreateView(generics.CreateAPIView):
    """ View для загрузки нового изображения в галерею проекта """
    serializer_class = ProjectImageSerializer
    permission_classes = [IsAuthenticated, ProjectPermission]
    parser_classes = [MultiPartParser] # Для обработки загрузки файлов

    def perform_create(self, serializer):
        user = self.request.user
        project_pk = self.kwargs['project_pk']
        
        queryset = Project.objects.filter(pk=project_pk)
        queryset = _filter_by_company_scope(user, queryset, 'company', 'PROJECT')
        
        project = queryset.first()
        if not project:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Проект не найден или недоступен.')
        serializer.save(project=project)

class ProjectDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ProjectDetailSerializer
    permission_classes = [IsAuthenticated, ProjectPermission]

    def get_queryset(self):
        # Дома и галерея — заранее: иначе на каждый дом уходил отдельный запрос
        queryset = Project.objects.select_related('company').prefetch_related(
            'buildings__building_type', 'gallery_images',
        )
        return _filter_by_company_scope(self.request.user, queryset, 'company', 'PROJECT')


# --- Views for Buildings ---
class BuildingListCreateView(generics.ListCreateAPIView):
    # Список домов проекта — без объектов каждого дома: таблица на странице
    # проекта показывает название и этажность, а полный сериализатор дома
    # тянул все объекты, журнал и вложенный проект
    serializer_class = BuildingCardSerializer
    permission_classes = [IsAuthenticated, BuildingPermission]
    filterset_class = BuildingFilter # <--- ДОБАВЛЕНО

    def get_queryset(self):
        project_id = self.kwargs['project_pk']
        queryset = Building.objects.filter(project_id=project_id).select_related('building_type')
        return _filter_by_company_scope(self.request.user, queryset, 'project__company', 'BUILDING')

    def perform_create(self, serializer):
        # Scope-check: проверяем доступ к проекту
        project_qs = _filter_by_company_scope(
            self.request.user,
            Project.objects.filter(pk=self.kwargs['project_pk']),
            'company',
            'PROJECT',
        )
        project = project_qs.first()
        if not project:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Проект не найден или недоступен.')
        serializer.save(created_by=self.request.user, project=project)


class BuildingDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = BuildingSerializer
    permission_classes = [IsAuthenticated, BuildingPermission]

    def get_queryset(self):
        project_id = self.kwargs['project_pk']
        # Объекты дома с планировками, журнал с авторами и галерея — заранее:
        # шахматка дома на 900 объектов иначе делает тысячи запросов
        queryset = (
            Building.objects
            .filter(project_id=project_id)
            .select_related('project', 'building_type')
            .prefetch_related('properties__layout', 'logs__user', 'gallery_images')
        )
        return _filter_by_company_scope(self.request.user, queryset, 'project__company', 'BUILDING')

    @staticmethod
    def _log_value(value):
        """
        Значение поля для журнала; вложенный справочник (тип дома) — названием.

        Каждая сторона смотрится отдельно: тип могли назначить впервые или
        снять. Раньше первое писало в журнал словарь целиком, а второе
        роняло сохранение с ошибкой 500.
        """
        if isinstance(value, dict):
            value = value.get('name')
        return value or 'пусто'

    def perform_update(self, serializer):
        # Журнал сравнивает только собственные поля дома. Полный сериализатор
        # здесь разворачивал все объекты дома дважды за одно сохранение —
        # сохранение дома на 900 объектов стоило около 5400 запросов
        old_data = BuildingCardSerializer(
            Building.objects.select_related('building_type').get(pk=serializer.instance.pk)
        ).data

        instance = serializer.save(updated_by=self.request.user)
        new_data = BuildingCardSerializer(instance).data

        changes = []
        # Сравниваем старые и новые данные
        for key in old_data:
            if old_data.get(key) != new_data.get(key):
                # Исключаем поля, которые не нужно логировать
                if key not in ['updated_at', 'updated_by', 'logs', 'properties', 'gallery_images', 'project',
                               'created_at']:
                    old_val_str = self._log_value(old_data.get(key))
                    new_val_str = self._log_value(new_data.get(key))

                    if old_val_str != new_val_str:
                        changes.append(f"Поле '{key}' изменено с '{old_val_str}' на '{new_val_str}'")

        if changes:
            action_text = "Данные дома обновлены. " + "; ".join(changes)
            BuildingLog.objects.create(
                building=instance,
                user=self.request.user,
                action=action_text
            )


# --- Views for Building Types ---
class BuildingTypeListView(CompanyScopedReferenceMixin, generics.ListCreateAPIView):
    queryset = BuildingType.objects.all()
    serializer_class = BuildingTypeSerializer
    permission_classes = [IsAuthenticated, BuildingTypePermission]


class BuildingTypeDetailView(CompanyScopedReferenceMixin, generics.DestroyAPIView):
    queryset = BuildingType.objects.all()
    serializer_class = BuildingTypeSerializer
    permission_classes = [IsAuthenticated, BuildingTypePermission]


# --- Views for Excel ---
class PropertyTemplateDownloadView(APIView):
    permission_classes = [IsAuthenticated, PropertyPermission]

    def get(self, request, project_pk, building_pk, *args, **kwargs):
        # Scope-check: проверяем доступ к зданию
        building_qs = _filter_by_company_scope(
            request.user,
            Building.objects.filter(pk=building_pk, project_id=project_pk),
            'project__company',
            'BUILDING',
        )
        if not building_qs.exists():
            return Response({'error': 'Здание не найдено или недоступно.'}, status=status.HTTP_404_NOT_FOUND)

        header_map = {
            'unit_number': 'Номер объекта', 'floor': 'Этаж', 'entrance': 'Подъезд',
            'riser': 'Стояк', 'area': 'Площадь (кв.м)', 'price': 'Стоимость',
            # Ожидающая цена выгружается рядом с текущей: у занятого объекта
            # повышение копится именно в ней, и без этого столбца поднять
            # прайс на процент файлом нельзя — умножать было бы нечего
            'pending_price': 'Ожидающая цена',
            'property_type': 'Тип объекта', 'status': 'Статус',
            'layout__name': 'Название планировки',
            'has_finishing': 'Наличие отделки (TRUE/FALSE)', 'description': 'Описание',
        }
        properties_qs = Property.objects.filter(building_id=building_pk).select_related('layout')
        properties_data = list(properties_qs.values(*header_map.keys()))
        if properties_data:
            df = pd.DataFrame(properties_data)
        else:
            df = pd.DataFrame(columns=header_map.keys())
        # Коды типов и статусов остаются как есть (не преобразуем в названия),
        # т.к. при импорте ожидаются именно коды для поддержки мультиязычности
        df.rename(columns=header_map, inplace=True)
        # Подсказки содержат коды (pt[0]), которые ожидаются при импорте
        property_types = [pt[0] for pt in Property.PropertyType.choices]
        statuses = [st[0] for st in Property.PropertyStatus.choices]
        max_len = max(len(property_types), len(statuses))
        property_types.extend([None] * (max_len - len(property_types)))
        statuses.extend([None] * (max_len - len(statuses)))
        hints_df = pd.DataFrame({
            'Допустимые значения для "Тип объекта"': property_types,
            'Допустимые значения для "Статус"': statuses
        })
        output = io.BytesIO()
        # Цены и площади приходят из базы как Decimal: без приведения к числу
        # pandas запишет их строкой, и Excel покажет текст с точкой вместо
        # разделителя по локали — формула по столбцу даст «#ЗНАЧ!»
        excel_ready(df)
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Объекты для загрузки')
            hints_df.to_excel(writer, index=False, sheet_name='Подсказки')
        output.seek(0)
        response = HttpResponse(
            output, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = 'attachment; filename="property_template.xlsx"'
        return response


class PropertyUploadView(APIView):
    permission_classes = [IsAuthenticated, PropertyPermission]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, project_pk, building_pk, format=None):
        file_obj = request.FILES.get('file')
        if not file_obj:
            return Response({'error': 'Файл не найден', 'details': f'FILES: {list(request.FILES.keys())}, DATA: {list(request.data.keys())}'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            df = pd.read_excel(file_obj)
            # Scope-check: проверяем доступ к зданию
            building_qs = _filter_by_company_scope(
                request.user,
                Building.objects.filter(pk=building_pk, project_id=project_pk),
                'project__company',
                'BUILDING',
            )
            building = building_qs.first()
            if not building:
                return Response({'error': 'Здание не найдено или недоступно.'}, status=status.HTTP_404_NOT_FOUND)
            
            # Логирование для отладки
            total_rows = len(df)
            columns = list(df.columns)
            
            # Проверяем дубликаты в файле по номеру объекта.
            # Заполняем NaN пустой строкой перед формированием ключа
            # Номер объекта уникален в доме, поэтому и дубли в файле ищем по нему
            df['_unit_key'] = df['Номер объекта'].fillna('').astype(str).str.strip()
            duplicates_in_file = df[df['_unit_key'].duplicated()]['_unit_key'].unique().tolist()
            
            # Маппинг кодов: код -> код (для валидации что код существует)
            valid_types = {k: k for k, v in Property.PropertyType.choices}
            valid_statuses = {k: k for k, v in Property.PropertyStatus.choices}
            allowed_statuses_from_excel = [Property.PropertyStatus.SELECTION, Property.PropertyStatus.RESERVE]
            created_count = 0
            updated_count = 0
            skipped_in_deal = 0
            # Цены, отложенные до освобождения объекта, и применённые сразу
            price_deferred = 0
            price_applied = 0
            skipped_empty = 0
            skipped_no_unit = 0
            skipped_duplicates = 0
            errors_list = []
            
            # Отслеживаем обработанные номера в этой загрузке
            processed_units = set()
            
            for index, row in df.iterrows():
                if row.isnull().all():
                    skipped_empty += 1
                    continue
                    
                unit_number = row.get('Номер объекта')
                # Проверяем на NaN и пустые значения
                if pd.isna(unit_number) or unit_number is None or str(unit_number).strip() == '':
                    skipped_no_unit += 1
                    continue
                    
                # Приводим к строке и убираем пробелы
                unit_number = str(unit_number).strip()
                
                # Пропускаем дубликаты в файле (берём только первое вхождение)
                unit_key = unit_number
                if unit_key in processed_units:
                    skipped_duplicates += 1
                    continue
                processed_units.add(unit_key)
                
                layout_name = row.get('Название планировки')
                layout_obj = None
                if layout_name and pd.notna(layout_name):
                    layout_obj, _ = Layout.objects.get_or_create(
                        building=building,
                        name=str(layout_name).strip()
                    )
                
                # Безопасное получение и преобразование значений
                floor_val = row.get('Этаж')
                entrance_val = row.get('Подъезд')
                riser_val = row.get('Стояк')
                area_val = row.get('Площадь (кв.м)')
                # Цена из файла не пишется в `price` напрямую: она проходит
                # через `pending_price` и применяется, только когда объект
                # свободен. Так новая цена сохраняется и у занятых объектов —
                # раньше их пропускали, и новых цен по ним в базе не было
                # вовсе, поэтому после отказа по договору объект уходил
                # в продажу по цене до повышения
                price_from_file = _read_excel_price(row, 'Стоимость', index, errors_list)
                if price_from_file is not None and price_from_file <= 0:
                    errors_list.append(
                        f"Строка {index + 2}: цена «{price_from_file}» должна быть больше нуля — "
                        f"не применена"
                    )
                    price_from_file = None

                # Столбец «Ожидающая цена» выгружается для сведения и при
                # загрузке не читается. Он показывает цену, которая применится
                # при освобождении занятого объекта: от неё считают новую цену,
                # но записывают её в «Стоимость».
                #
                # Читать его было нельзя: правило «применяется изменённая
                # колонка» сравнивало файл с базой, а не с тем, что было
                # выгружено. После удачной загрузки столбец в файле совпадает
                # с базой, правило молча переключалось на «Стоимость» — там
                # лежит цена до подъёма, — и повторная загрузка того же файла
                # откатывала повышение. 04.12.2026 так откатились цены всего
                # дома 26.

                property_data = {
                    'floor': int(floor_val) if pd.notna(floor_val) else 0,
                    'entrance': str(entrance_val).strip() if pd.notna(entrance_val) else None,
                    'riser': str(riser_val).strip() if pd.notna(riser_val) else '',
                    'area': float(area_val) if pd.notna(area_val) else 0,
                    'has_finishing': _parse_excel_bool(row.get('Наличие отделки (TRUE/FALSE)')),
                    'description': str(row.get('Описание', '')).strip() if pd.notna(row.get('Описание')) else '',
                    'property_type': valid_types.get(row.get('Тип объекта'), Property.PropertyType.APARTMENT),
                    # Значение по умолчанию оставлено, но о подмене сообщаем ниже
                    'layout': layout_obj,
                }
                
                # Сообщаем о подменённых значениях: раньше опечатка в столбце
                # молча превращала парковку в квартиру, и в отчёте это не отражалось
                raw_type = row.get('Тип объекта')
                if pd.notna(raw_type) and str(raw_type).strip() and str(raw_type).strip() not in valid_types:
                    errors_list.append(
                        f"Строка {index + 2}: неизвестный тип «{raw_type}» — записан как «Квартира»"
                    )
                raw_status = row.get('Статус')
                status_cell = str(raw_status).strip() if pd.notna(raw_status) else ''
                if status_cell and status_cell not in valid_statuses:
                    errors_list.append(
                        f"Строка {index + 2}: неизвестный статус «{raw_status}» — не учтён"
                    )

                # Пустая или неизвестная ячейка — статус не задан: существующий
                # объект его сохраняет, новый получает «Подбор». Раньше пустая
                # ячейка означала «Подбор», и загрузка прайса без столбца
                # статусов молча снимала резерв со всех объектов
                status_from_file = valid_statuses.get(status_cell)
                
                try:
                    # Ищем по building + unit_number: этаж и подъезд у объекта
                    # могут быть исправлены загрузкой, поэтому в поиск не входят
                    existing_property = Property.objects.filter(
                        building=building,
                        unit_number=unit_number,
                    ).first()
                    if existing_property:
                        # В шаблон «Стоимость» выгружается равной текущей цене
                        # объекта, поэтому значение, совпавшее с ней, означает
                        # «строку не правили». Назначать по нему цену нельзя:
                        # у занятого объекта это стёрло бы ожидающее повышение,
                        # и объект вернулся бы в продажу по цене до подъёма
                        if price_from_file == existing_property.price:
                            price_from_file = None

                        # У занятого объекта меняется только цена, и только
                        # в `pending_price`: площадь, этаж и планировку менять
                        # нельзя — по ним уже зафиксированы условия договора
                        if existing_property.status not in allowed_statuses_from_excel:
                            skipped_in_deal += 1
                            if set_pending_price(
                                existing_property, price_from_file, request.user,
                                note=f"Объект занят («{existing_property.get_status_display()}»), "
                                     f"цена применится при освобождении.",
                            ):
                                price_deferred += 1
                            errors_list.append(
                                f"Строка {index + 2}: объект {unit_number} занят "
                                f"(«{existing_property.get_status_display()}») — обновлена "
                                f"только цена, она применится при освобождении"
                            )
                            continue

                        for key, value in property_data.items():
                            if value is not None:
                                setattr(existing_property, key, value)
                        if (status_from_file in allowed_statuses_from_excel
                                and status_from_file != existing_property.status):
                            # Ставит и снимает резерв только тот, кто может изменять
                            # объект, — как кнопками в карточке объекта
                            if can_user_perform_action(request.user, 'EDIT', 'PROPERTY', obj=existing_property):
                                existing_property.status = status_from_file
                            else:
                                errors_list.append(
                                    f"Строка {index + 2}: нет права ставить и снимать резерв — "
                                    f"статус объекта {unit_number} не изменён"
                                )
                        existing_property.updated_by = request.user
                        existing_property.save()
                        set_pending_price(existing_property, price_from_file, request.user)
                        updated_count += 1
                    else:
                        if status_from_file not in allowed_statuses_from_excel:
                            status_from_file = Property.PropertyStatus.SELECTION
                        if (status_from_file == Property.PropertyStatus.RESERVE
                                and not can_user_perform_action(request.user, 'EDIT', 'PROPERTY')):
                            errors_list.append(
                                f"Строка {index + 2}: нет права ставить резерв — "
                                f"объект {unit_number} создан в статусе «Подбор»"
                            )
                            status_from_file = Property.PropertyStatus.SELECTION
                        property_data['status'] = status_from_file
                        property_data['price'] = price_from_file if price_from_file is not None else 0
                        Property.objects.create(
                            building=building,
                            unit_number=unit_number,
                            created_by=request.user,
                            **property_data
                        )
                        created_count += 1
                except Exception as row_error:
                    errors_list.append(f"Строка {index + 2}: {str(row_error)}")
            
            # Перенос ожидающих цен у свободных объектов — один запрос на дом,
            # а не по запросу на объект: в доме бывает около тысячи объектов
            price_applied = apply_pending_prices_bulk(
                Property.objects.filter(building=building), request.user,
                reason=f'загрузка прайса в дом «{building.name}»',
            )

            result_message = f'Успешно загружено. Создано: {created_count}, Обновлено: {updated_count}'
            if price_applied or price_deferred:
                result_message += (f'. Цены: применено {price_applied}, '
                                   f'отложено до освобождения {price_deferred}')
            if skipped_empty > 0 or skipped_no_unit > 0 or skipped_duplicates > 0 or skipped_in_deal > 0:
                result_message += (
                    f'. Пропущено: {skipped_empty} пустых, {skipped_no_unit} без номера, '
                    f'{skipped_duplicates} дубликатов, {skipped_in_deal} занятых '
                    f'(у них обновлена только цена)'
                )
            if duplicates_in_file:
                result_message += '. ВНИМАНИЕ: В файле найдены дубликаты номеров объектов!'
            if errors_list:
                result_message += f'. Ошибки в {len(errors_list)} строках'
            
            return Response({
                'status': result_message,
                'details': {
                    'total_rows': total_rows,
                    'columns': columns,
                    'created': created_count,
                    'updated': updated_count,
                    'skipped_empty': skipped_empty,
                    'skipped_no_unit': skipped_no_unit,
                    'skipped_duplicates': skipped_duplicates,
                    'skipped_in_deal': skipped_in_deal,
                    'price_applied': price_applied,
                    'price_deferred': price_deferred,
                    'duplicates_in_file': duplicates_in_file[:20] if duplicates_in_file else [],  # Первые 20 дубликатов
                    'errors': errors_list[:10] if errors_list else []  # Первые 10 ошибок
                }
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.exception('Загрузка объектов из Excel не удалась')
            return Response({'error': import_error_message(e)}, status=status.HTTP_400_BAD_REQUEST)


class LayoutFileRejected(ValueError):
    """Файл планировки отклонён; текст предназначен пользователю."""


class LayoutBulkUploadView(APIView):
    """
    Массовая загрузка изображений планировок.
    
    Формат имени файла: {layout_name}_{image_type}.{ext}
    Где image_type: main, extra, floor, usp
    
    Примеры:
    - 1-комн 35м_main.jpg -> планировка "1-комн 35м", поле main_layout_image
    - Студия_floor.png -> планировка "Студия", поле floor_plan_image
    
    Если планировка не существует, она будет создана автоматически.
    """
    parser_classes = [MultiPartParser]
    permission_classes = [IsAuthenticated, LayoutPermission]
    
    # Файл пишется на диск в обход валидации ImageField, тип проверяем сами
    ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'webp', 'gif'}

    IMAGE_TYPE_MAP = {
        'main': 'main_layout_image',
        'extra': 'extra_layout_image', 
        'floor': 'floor_plan_image',
        'usp': 'usp_image',
    }
    
    # Маппинг латиница <-> кириллица для первой буквы имени планировки
    LATIN_TO_CYRILLIC = {'A': 'А', 'B': 'Б', 'V': 'В', 'G': 'Г', 'D': 'Д',
                         'E': 'Е', 'K': 'К', 'M': 'М', 'N': 'Н', 'O': 'О',
                         'P': 'Р', 'S': 'С', 'T': 'Т'}
    CYRILLIC_TO_LATIN = {v: k for k, v in LATIN_TO_CYRILLIC.items()}
    
    def _find_or_create_layout(self, building, layout_name):
        """
        Умный поиск планировки: сначала точное совпадение, потом с учётом
        латиница/кириллица, и только если ничего нет — создаёт новую.
        """
        # 1. Точное совпадение
        layout = Layout.objects.filter(building=building, name=layout_name).first()
        if layout:
            return layout, False
        
        # 2. Пробуем альтернативное написание (латиница <-> кириллица)
        alt_name = layout_name
        for lat, cyr in self.LATIN_TO_CYRILLIC.items():
            if layout_name.startswith(lat + '-'):
                alt_name = cyr + layout_name[1:]
                break
            if layout_name.startswith(cyr + '-'):
                alt_name = lat + layout_name[len(cyr):]
                break
        
        if alt_name != layout_name:
            layout = Layout.objects.filter(building=building, name=alt_name).first()
            if layout:
                logger.info(f"[LayoutBulkUpload] Найдена планировка по альт. имени: '{layout_name}' -> '{alt_name}'")
                return layout, False
        
        # 3. Регистронезависимый поиск
        layout = Layout.objects.filter(building=building, name__iexact=layout_name).first()
        if layout:
            logger.info(f"[LayoutBulkUpload] Найдена планировка (case-insensitive): '{layout_name}' -> '{layout.name}'")
            return layout, False
        
        if alt_name != layout_name:
            layout = Layout.objects.filter(building=building, name__iexact=alt_name).first()
            if layout:
                logger.info(f"[LayoutBulkUpload] Найдена планировка (case-insensitive alt): '{layout_name}' -> '{layout.name}'")
                return layout, False
        
        # 4. Ничего не найдено — создаём новую
        layout = Layout.objects.create(building=building, name=layout_name)
        return layout, True
    
    def post(self, request, project_pk, building_pk):
        import traceback as tb
        from django.core.exceptions import TooManyFilesSent
        
        logger.info(f"[LayoutBulkUpload] Начало загрузки файлов для дома {building_pk}")
        
        try:
            files = request.FILES.getlist('files')
            logger.info(f"[LayoutBulkUpload] Получено файлов: {len(files)}")
            
            if not files:
                logger.warning("[LayoutBulkUpload] Файлы не найдены в запросе")
                return Response(
                    {'error': 'Файлы не найдены. Используйте поле "files" для загрузки.'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            try:
                building = Building.objects.get(pk=building_pk, project_id=project_pk)
                logger.info(f"[LayoutBulkUpload] Найден дом: {building.name}")
            except Building.DoesNotExist:
                logger.error(f"[LayoutBulkUpload] Дом с ID {building_pk} не найден")
                return Response(
                    {'error': 'Дом не найден'},
                    status=status.HTTP_404_NOT_FOUND
                )
            
            # Проверяем доступ по компании через стандартный scope helper
            user = request.user
            logger.info(f"[LayoutBulkUpload] Пользователь: {user.username}")
            
            accessible_buildings = _filter_by_company_scope(
                user, Building.objects.filter(pk=building_pk, project_id=project_pk), 'project__company', 'BUILDING'
            )
            if not accessible_buildings.exists():
                logger.error(f"[LayoutBulkUpload] Пользователь {user.username} не имеет доступ к дому {building_pk}")
                return Response(
                    {'error': 'Нет доступа к этому дому'},
                    status=status.HTTP_403_FORBIDDEN
                )
            logger.info(f"[LayoutBulkUpload] Доступ разрешён для пользователя {user.username}")
            
            results = {
                'success': [],
                'errors': [],
                'created_layouts': [],
            }
            
            for idx, file in enumerate(files):
                filename = file.name
                logger.info(f"[LayoutBulkUpload] Обработка файла {idx + 1}/{len(files)}: {filename} (размер: {file.size} байт)")
                
                try:
                    # Убираем расширение
                    name_without_ext = filename.rsplit('.', 1)[0] if '.' in filename else filename
                    file_ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
                    logger.debug(f"[LayoutBulkUpload] Имя без расширения: {name_without_ext}, расширение: {file_ext}")
                    
                    # Ищем разделитель типа изображения (последнее подчёркивание)
                    if '_' not in name_without_ext:
                        # Если нет подчёркивания — используем всё имя как название планировки, тип = main
                        layout_name = name_without_ext.strip()
                        image_type = 'main'
                        logger.debug("[LayoutBulkUpload] Нет подчёркивания, используется тип: main")
                    else:
                        # Разделяем на имя планировки и тип
                        last_underscore = name_without_ext.rfind('_')
                        potential_type = name_without_ext[last_underscore + 1:].lower().strip()
                        
                        # Проверяем, является ли последняя часть типом изображения
                        if potential_type in self.IMAGE_TYPE_MAP:
                            layout_name = name_without_ext[:last_underscore].strip()
                            image_type = potential_type
                            logger.debug(f"[LayoutBulkUpload] Найден тип: {image_type}")
                        else:
                            # Если последняя часть не тип — используем всё имя как название, тип = main
                            layout_name = name_without_ext.strip()
                            image_type = 'main'
                            logger.debug(f"[LayoutBulkUpload] Тип не распознан '{potential_type}', используется default: main")
                    
                    if not layout_name:
                        error_msg = 'Название планировки не может быть пустым'
                        logger.warning(f"[LayoutBulkUpload] {error_msg} для файла {filename}")
                        results['errors'].append({
                            'file': filename,
                            'error': error_msg
                        })
                        continue
                    
                    field_name = self.IMAGE_TYPE_MAP[image_type]
                    logger.info(f"[LayoutBulkUpload] Планировка: '{layout_name}', поле: {field_name}")
                    
                    # Умный поиск планировки (с учётом латиница/кириллица)
                    layout, created = self._find_or_create_layout(building, layout_name)
                    logger.info(f"[LayoutBulkUpload] {'Создана новая' if created else 'Найдена существующая'} планировка: {layout.name} (ID: {layout.id})")
                    
                    if created:
                        results['created_layouts'].append(layout_name)
                    
                    # Сохраняем файл напрямую на диск под MEDIA_ROOT, чтобы сохранить оригинальное имя
                    logger.debug(f"[LayoutBulkUpload] Сохраняем файл в поле {field_name} (прямой записью)")
                    try:
                        from django.conf import settings
                        from django.utils.text import get_valid_filename
                        import os

                        # Имя файла приходит из запроса, поэтому берём только базовое
                        # имя и прогоняем через санитайзер: иначе '../' в имени уводит
                        # запись за пределы MEDIA_ROOT.
                        safe_name = get_valid_filename(os.path.basename(filename))
                        if not safe_name or safe_name in ('.', '..'):
                            raise LayoutFileRejected(f'Недопустимое имя файла: {filename}')
                        if file_ext not in self.ALLOWED_EXTENSIONS:
                            raise LayoutFileRejected(
                                f'Недопустимый тип файла ".{file_ext}". '
                                f'Разрешены: {", ".join(sorted(self.ALLOWED_EXTENSIONS))}'
                            )

                        # Получаем upload_to из поля модели (например 'layouts/main/')
                        upload_to = layout._meta.get_field(field_name).upload_to or ''
                        # Раскладываем по домам: одноимённые планировки разных домов
                        # иначе перезаписывали бы файлы друг друга
                        rel_path = os.path.join(upload_to, str(building.pk), safe_name)
                        # Нормализация разделителей
                        rel_path = rel_path.replace(os.sep, '/')

                        media_root = os.path.realpath(settings.MEDIA_ROOT)
                        abs_path = os.path.realpath(os.path.join(media_root, rel_path))
                        # Страховка на случай, если санитайзер что-то пропустит
                        if os.path.commonpath([media_root, abs_path]) != media_root:
                            raise LayoutFileRejected('Недопустимое имя файла')
                        os.makedirs(os.path.dirname(abs_path), exist_ok=True)

                        # Пишем файл по частям
                        with open(abs_path, 'wb') as dst:
                            for chunk in file.chunks():
                                dst.write(chunk)

                        # Обновляем поле модели, указывая относительный путь
                        setattr(layout, field_name, rel_path)
                        layout.save()
                        logger.info(f"[LayoutBulkUpload] ✓ Файл {filename} успешно сохранён -> {rel_path}")
                    except Exception as write_err:
                        logger.error(f"[LayoutBulkUpload] Ошибка при сохранении файла напрямую: {write_err}\n{tb.format_exc()}")
                        raise
                    
                    results['success'].append({
                        'file': filename,
                        'layout': layout_name,
                        'field': field_name,
                        'created': created
                    })
                    
                except Exception as e:
                    logger.error(f"[LayoutBulkUpload] Ошибка при обработке файла {filename}: {e}\n{tb.format_exc()}")
                    # Свои отказы понятны и безопасны, остальное — только в журнал
                    error_msg = (str(e) if isinstance(e, LayoutFileRejected)
                                 else 'Не удалось обработать файл. Подробности — в журнале сервера.')
                    results['errors'].append({
                        'file': filename,
                        'error': error_msg
                    })
            
            logger.info(f"[LayoutBulkUpload] Завершена загрузка. Успешно: {len(results['success'])}, Ошибок: {len(results['errors'])}, Создано планировок: {len(results['created_layouts'])}")
            
            return Response({
                'message': f'Обработано файлов: {len(files)}',
                'uploaded': len(results['success']),
                'errors_count': len(results['errors']),
                'created_layouts': results['created_layouts'],
                'details': results
            }, status=status.HTTP_200_OK)
            
        except TooManyFilesSent:
            from django.conf import settings as django_settings

            limit = getattr(django_settings, 'DATA_UPLOAD_MAX_NUMBER_FILES', None)
            error_msg = (
                f"Слишком много файлов. Максимум: {limit} файлов в одном запросе. "
                f"Загружайте в несколько приёмов."
            )
            logger.error(f"[LayoutBulkUpload] {error_msg}")
            return Response({
                'error': error_msg,
                'detail': 'Разделите загрузку на несколько запросов'
            }, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
            
        except Exception as e:
            error_msg = 'Загрузка не удалась из-за ошибки на сервере.'
            logger.critical(f"[LayoutBulkUpload] Критическая ошибка: {e}\n{tb.format_exc()}")
            return Response({
                'error': error_msg,
                'detail': 'Проверьте логи сервера для подробной информации'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


# --- Views for Properties ---
class PropertyListView(ExcelExportMixin, generics.ListAPIView):
    """
    Объекты дома с отбором страницы дома.

    Страница дома получает объекты вместе с домом и отбирает их у себя;
    этот адрес нужен выгрузке (``?export=excel``, apps/realty/exports.py):
    файл повторяет таблицу с тем же типом, номером и статусом.
    """
    permission_classes = [IsAuthenticated, PropertyPermission]
    serializer_class = PropertyRowSerializer
    filterset_class = PropertyFilter
    export_table = PROPERTIES_EXPORT

    def get_queryset(self):
        queryset = (Property.objects
                    .filter(building_id=self.kwargs['building_pk'], building__project_id=self.kwargs['project_pk'])
                    .select_related('building__project')
                    .order_by('property_type', 'entrance', '-floor', 'unit_number'))
        return _filter_by_company_scope(self.request.user, queryset, 'building__project__company', 'PROPERTY')


class PropertyDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = PropertyDetailSerializer
    permission_classes = [IsAuthenticated, PropertyPermission]

    def perform_update(self, serializer):
        """
        Свободный объект не должен ждать новую цену.

        Снятие резерва — единственный переход в «Подбор» мимо
        `release_property`: статусы брони и сделки руками не меняются,
        а загрузка прайса переносит цены сама. Без этого объект, который
        снова можно бронировать, продавался бы по цене до подъёма.
        """
        previous = Property.objects.get(pk=serializer.instance.pk)
        instance = serializer.save()
        self._log_manual_changes(previous, instance)
        # Два условия, как в массовом переносе цен: статус не из занятых
        # и за объектом нет живой брони или сделки. Одного
        # `property_is_free` мало — он смотрит на брони и сделки, но не на
        # статус, и при расхождении между ними перенёс бы цену занятому
        if instance.status not in OCCUPIED_STATUSES and property_is_free(instance):
            apply_pending_price(instance, self.request.user,
                                reason='объект снова доступен для брони')

    def _log_manual_changes(self, previous, instance):
        """Резерв и комментарий меняют руками: без записи в истории не видно, кто это сделал."""
        if previous.status != instance.status:
            log_property(instance, self.request.user,
                         f'Статус изменён вручную: «{previous.get_status_display()}» → '
                         f'«{instance.get_status_display()}».')
        if (previous.description or '') != (instance.description or ''):
            log_property(instance, self.request.user,
                         f"Комментарий изменён: «{previous.description or 'пусто'}» → "
                         f"«{instance.description or 'пусто'}».")

    def get_queryset(self):
        queryset = Property.objects.filter(
            building_id=self.kwargs['building_pk'],
            building__project_id=self.kwargs['project_pk'],
        )
        return _filter_by_company_scope(self.request.user, queryset, 'building__project__company', 'PROPERTY')


class PropertyLogPagination(CursorPagination):
    """
    Лента истории объекта: порциями по 50, от новых к старым.

    Курсор — по `id` журнала (он растёт вместе со временем записи), поэтому
    записи, добавленные во время прокрутки, не сдвигают страницы и не
    дублируются.
    """
    page_size = 50
    ordering = '-id'


class PropertyLogListView(generics.ListAPIView):
    serializer_class = PropertyLogSerializer
    permission_classes = [IsAuthenticated, PropertyPermission]
    pagination_class = PropertyLogPagination

    def get_queryset(self):
        # Как в карточке объекта: объект берём из пути и проверяем по
        # проекту, зданию и компании
        properties = _filter_by_company_scope(
            self.request.user,
            Property.objects.filter(building_id=self.kwargs['building_pk'],
                                    building__project_id=self.kwargs['project_pk']),
            'building__project__company', 'PROPERTY',
        )
        # Объекта нет в этом проекте или он недоступен — 404, а не пустая лента
        if not properties.filter(pk=self.kwargs['pk']).exists():
            raise NotFound()
        return (PropertyLog.objects
                .filter(property_id=self.kwargs['pk'], property__in=properties)
                .select_related('user'))


# --- Views for Layouts ---
class LayoutListView(generics.ListCreateAPIView):
    serializer_class = LayoutSerializer
    permission_classes = [IsAuthenticated, LayoutPermission]

    def get_queryset(self):
        queryset = Layout.objects.filter(building_id=self.kwargs['building_pk'],
                                         building__project_id=self.kwargs['project_pk'])
        return _filter_by_company_scope(self.request.user, queryset, 'building__project__company', 'LAYOUT')

    def perform_create(self, serializer):
        # Scope-check: проверяем доступ к зданию
        building_qs = _filter_by_company_scope(
            self.request.user,
            Building.objects.filter(pk=self.kwargs['building_pk'], project_id=self.kwargs['project_pk']),
            'project__company',
            'BUILDING',
        )
        building = building_qs.first()
        if not building:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Здание не найдено или недоступно.')
        serializer.save(building=building)


class LayoutDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = LayoutSerializer
    permission_classes = [IsAuthenticated, LayoutPermission]

    def get_queryset(self):
        queryset = Layout.objects.filter(building_id=self.kwargs['building_pk'],
                                         building__project_id=self.kwargs['project_pk'])
        return _filter_by_company_scope(self.request.user, queryset, 'building__project__company', 'LAYOUT')


# --- Views for Discounts ---
class DiscountListView(generics.ListCreateAPIView):
    serializer_class = DiscountListSerializer
    permission_classes = [IsAuthenticated, DiscountPermission]

    def get_queryset(self):
        # Скидка принадлежит компании. Раньше сюда добавлялись все скидки
        # без домов — из-за чего условия одной компании видела другая.
        queryset = Discount.objects.prefetch_related('buildings').all()
        return _filter_by_company_scope(self.request.user, queryset, 'company', 'DISCOUNT').distinct()

    def perform_create(self, serializer):
        company = None
        if hasattr(self.request.user, 'profile') and self.request.user.profile.company:
            company = self.request.user.profile.company
        if company is None and not self.request.user.is_superuser:
            profile = getattr(self.request.user, 'profile', None)
            if not (profile and profile.is_system_admin):
                from rest_framework.exceptions import ValidationError as DRFValidationError
                raise DRFValidationError(
                    {'company': 'У вашего профиля не указана компания — скидку создать нельзя.'}
                )

        instance = serializer.save(created_by=self.request.user, company=company)
        # Создаем лог при создании
        DiscountLog.objects.create(
            discount=instance,
            user=self.request.user,
            action="Скидка создана."
        )


class DiscountDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = DiscountDetailSerializer
    permission_classes = [IsAuthenticated, DiscountPermission]

    def get_queryset(self):
        queryset = Discount.objects.all()
        return _filter_by_company_scope(self.request.user, queryset, 'company', 'DISCOUNT').distinct()

    def perform_update(self, serializer):
        # --- Логика логирования при обновлении ---
        old_instance = self.get_object()
        old_data = self.get_serializer(old_instance).data

        instance = serializer.save(updated_by=self.request.user)
        new_data = self.get_serializer(instance).data

        changes = []
        # Сравниваем старые и новые данные. Названия полей берём из модели:
        # в журнале стояло «Поле 'percentage_value'», и прочитать, что именно
        # поменяли в скидке, было нельзя
        skip_keys = {'updated_at', 'logs', 'created_at', 'updated_by',
                     'buildings_info', 'payment_plans_info'}
        for key in old_data:
            if key not in skip_keys and old_data[key] != new_data[key]:
                changes.append(format_field_change(Discount, key, old_data[key], new_data[key]))

        if changes:
            action_text = "Скидка обновлена. " + "; ".join(changes)
            DiscountLog.objects.create(
                discount=instance,
                user=self.request.user,
                action=action_text
            )
# --- Views for Building Gallery ---

class BuildingImageCreateView(generics.CreateAPIView):
    """ View для загрузки нового изображения в галерею дома """
    serializer_class = BuildingImageSerializer
    permission_classes = [IsAuthenticated, BuildingPermission]
    parser_classes = [MultiPartParser]

    def perform_create(self, serializer):
        user = self.request.user
        project_pk = self.kwargs['project_pk']
        building_pk = self.kwargs['building_pk']
        
        queryset = Building.objects.filter(pk=building_pk, project_id=project_pk)
        queryset = _filter_by_company_scope(user, queryset, 'project__company', 'BUILDING')
        
        building = queryset.first()
        if not building:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Здание не найдено или недоступно.')
        serializer.save(building=building)


class BuildingImageDetailView(generics.DestroyAPIView):
    """ View для удаления изображения из галереи дома """
    serializer_class = BuildingImageSerializer
    permission_classes = [IsAuthenticated, BuildingPermission]

    def get_queryset(self):
        building_pk = self.kwargs['building_pk']
        queryset = BuildingImage.objects.filter(building_id=building_pk)
        return _filter_by_company_scope(self.request.user, queryset, 'building__project__company', 'BUILDING')

# --- ДОБАВЬТЕ ЭТОТ НОВЫЙ КЛАСС В КОНЕЦ ФАЙЛА ---
class BuildingListViewAll(generics.ListAPIView):
    """
    Возвращает плоский список всех домов для использования в выпадающих списках.
    """
    serializer_class = BuildingMiniSerializer
    permission_classes = [IsAuthenticated, BuildingPermission]
    pagination_class = None

    def get_queryset(self):
        queryset = Building.objects.select_related('project').all()
        return _filter_by_company_scope(self.request.user, queryset, 'project__company', 'BUILDING')


# === PUBLIC API (для партнёров) ===

API_KEY_PARAMETER = OpenApiParameter(
    name='X-API-Key',
    type=OpenApiTypes.STR,
    location=OpenApiParameter.HEADER,
    required=True,
    description='API-ключ партнёра. Получите у администратора системы.'
)


@extend_schema(
    tags=['Public API'],
    parameters=[API_KEY_PARAMETER],
    description='''
Получить список проектов с активными продажами.

**Требует API-ключ партнёра** в заголовке `X-API-Key`.

Возвращает только проекты, у которых есть здания со статусом "В продаже" (FOR_SALE).
''',
    responses={
        200: PublicProjectListSerializer(many=True),
        401: {'description': 'API-ключ отсутствует или недействителен'},
        403: {'description': 'Доступ запрещён (IP не в белом списке, ключ деактивирован и т.д.)'},
    }
)
class PublicProjectListView(generics.ListAPIView):
    """
    Публичный список проектов. Требует валидный API-ключ партнёра.
    Показывает только проекты компаний, привязанных к API-ключу.
    """
    serializer_class = PublicProjectListSerializer
    authentication_classes = []  # API-ключ проверяется в permission_classes
    permission_classes = [HasPartnerViewProjectsScope]
    # Частоту запросов партнёра ограничивает его собственный ключ
    # (requests_per_minute / requests_per_day). Общий анонимный лимит
    # здесь снят: иначе настройки ключа не действовали бы — партнёр
    # упирался в 100 запросов в час независимо от того, что ему выдали.
    throttle_classes = []

    def get_queryset(self):
        queryset = Project.objects.filter(
            buildings__status=Building.BuildingStatus.FOR_SALE
        ).distinct()
        # Фильтруем по компаниям партнёра
        # Фильтр применяется всегда: ключ без привязанных компаний не даёт
        # доступа ни к чьим данным, а не доступ ко всем сразу.
        partner_companies = getattr(self.request, 'partner_companies', [])
        queryset = queryset.filter(company__in=partner_companies)
        return queryset


@extend_schema(
    tags=['Public API'],
    parameters=[API_KEY_PARAMETER],
    description='''
Получить детальную информацию о проекте, включая здания и квартиры.

**Требует API-ключ партнёра** в заголовке `X-API-Key`.

Возвращает:
- Информацию о проекте (название, адрес, описание, USP)
- Список зданий со статусом "В продаже"
- Для каждого здания — список доступных квартир
- Галерею изображений проекта
''',
    responses={
        200: PublicProjectDetailSerializer,
        401: {'description': 'API-ключ отсутствует или недействителен'},
        403: {'description': 'Доступ запрещён'},
        404: {'description': 'Проект не найден'},
    }
)
class PublicProjectDetailView(generics.RetrieveAPIView):
    """
    Публичная детальная страница проекта. Требует валидный API-ключ партнёра.
    Показывает только проекты компаний, привязанных к API-ключу.
    """
    serializer_class = PublicProjectDetailSerializer
    authentication_classes = []  # API-ключ проверяется в permission_classes
    permission_classes = [HasPartnerViewProjectsScope]
    # Частоту запросов партнёра ограничивает его собственный ключ
    # (requests_per_minute / requests_per_day). Общий анонимный лимит
    # здесь снят: иначе настройки ключа не действовали бы — партнёр
    # упирался в 100 запросов в час независимо от того, что ему выдали.
    throttle_classes = []

    def get_queryset(self):
        queryset = Project.objects.all()
        # Фильтр применяется всегда: ключ без привязанных компаний не даёт
        # доступа ни к чьим данным, а не доступ ко всем сразу.
        partner_companies = getattr(self.request, 'partner_companies', [])
        queryset = queryset.filter(company__in=partner_companies)
        return queryset


@extend_schema(
    tags=['Public API'],
    parameters=[API_KEY_PARAMETER],
    description='''
Получить детальную информацию о здании (доме).

**Требует API-ключ партнёра** в заголовке `X-API-Key`.

Возвращает только здания со статусом "В продаже" (FOR_SALE).
Включает список доступных квартир с ценами и характеристиками.
''',
    responses={
        200: PublicBuildingDetailSerializer,
        401: {'description': 'API-ключ отсутствует или недействителен'},
        403: {'description': 'Доступ запрещён'},
        404: {'description': 'Здание не найдено или не в продаже'},
    }
)
class PublicBuildingDetailView(generics.RetrieveAPIView):
    """
    Публичная детальная страница дома. Требует валидный API-ключ партнёра.
    Показывает только здания компаний, привязанных к API-ключу.
    """
    serializer_class = PublicBuildingDetailSerializer
    authentication_classes = []  # API-ключ проверяется в permission_classes
    permission_classes = [HasPartnerViewBuildingsScope]
    # Частоту запросов партнёра ограничивает его собственный ключ
    # (requests_per_minute / requests_per_day). Общий анонимный лимит
    # здесь снят: иначе настройки ключа не действовали бы — партнёр
    # упирался в 100 запросов в час независимо от того, что ему выдали.
    throttle_classes = []

    def get_queryset(self):
        queryset = Building.objects.filter(status=Building.BuildingStatus.FOR_SALE)
        # Фильтр применяется всегда: ключ без привязанных компаний не даёт
        # доступа ни к чьим данным, а не доступ ко всем сразу.
        partner_companies = getattr(self.request, 'partner_companies', [])
        queryset = queryset.filter(project__company__in=partner_companies)
        return queryset


@extend_schema(
    tags=['Public API'],
    parameters=[API_KEY_PARAMETER],
    description='''
Получить список планировок для указанного здания.

**Требует API-ключ партнёра** в заголовке `X-API-Key` с разрешением VIEW_LAYOUTS.

Возвращает только планировки зданий со статусом "В продаже".
''',
    responses={
        200: LayoutSerializer(many=True),
        401: {'description': 'API-ключ отсутствует или недействителен'},
        403: {'description': 'Доступ запрещён'},
        404: {'description': 'Здание не найдено или не в продаже'},
    }
)
class PublicLayoutListView(generics.ListAPIView):
    """
    Публичный список планировок здания. Требует валидный API-ключ партнёра.
    """
    serializer_class = LayoutSerializer
    authentication_classes = []  # API-ключ проверяется в permission_classes
    permission_classes = [HasPartnerViewLayoutsScope]
    # Частоту запросов партнёра ограничивает его собственный ключ
    # (requests_per_minute / requests_per_day). Общий анонимный лимит
    # здесь снят: иначе настройки ключа не действовали бы — партнёр
    # упирался в 100 запросов в час независимо от того, что ему выдали.
    throttle_classes = []
    
    def get_queryset(self):
        building_id = self.kwargs.get('building_pk')
        queryset = Layout.objects.filter(
            building_id=building_id,
            building__status=Building.BuildingStatus.FOR_SALE
        )
        # Фильтруем по компаниям партнёра
        # Фильтр применяется всегда: ключ без привязанных компаний не даёт
        # доступа ни к чьим данным, а не доступ ко всем сразу.
        partner_companies = getattr(self.request, 'partner_companies', [])
        queryset = queryset.filter(building__project__company__in=partner_companies)
        return queryset


class PropertyAvailableDiscountsView(generics.ListAPIView):
    """Скидки, которые можно применить к объекту сегодня, — для калькулятора рассрочки."""
    serializer_class = DiscountListSerializer
    permission_classes = [IsAuthenticated, DiscountPermission]

    def get_queryset(self):
        from .discounts import available_discounts

        visible = _filter_by_company_scope(
            self.request.user, Property.objects.filter(pk=self.kwargs['property_pk']),
            'building__project__company', 'PROPERTY',
        ).select_related('building').first()
        if visible is None:
            return Discount.objects.none()
        return available_discounts(self.request.user, visible)
