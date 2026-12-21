"""
Serializers для системы разрешений
"""
from rest_framework import serializers
from django.contrib.auth.models import User
from .models import Company, Department, Permission, Role, UserProfile, PermissionLog, PartnerAPIKey


def accessible_company_ids(request):
    """
    Компании, в которые запрашивающий вправе помещать пользователей.

    None означает «без ограничений» (суперпользователь или системный
    администратор). Для остальных — только собственная компания: иначе
    администратор одной компании заводит сотрудников в другой.
    """
    if request is None:
        return None
    user = getattr(request, 'user', None)
    if user is None or not user.is_authenticated:
        return set()
    if user.is_superuser:
        return None
    profile = getattr(user, 'profile', None)
    if profile is None:
        return set()
    if profile.is_system_admin:
        return None
    return set(profile.get_accessible_companies().values_list('id', flat=True))


class CompanySerializer(serializers.ModelSerializer):
    departments_count = serializers.SerializerMethodField()
    employees_count = serializers.SerializerMethodField()
    
    class Meta:
        model = Company
        fields = [
            'id', 'name', 'code', 'description', 'is_active',
            'departments_count', 'employees_count',
            'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']
    
    def get_departments_count(self, obj):
        if hasattr(obj, '_departments_count'):
            return obj._departments_count
        return obj.departments.filter(is_active=True).count()
    
    def get_employees_count(self, obj):
        if hasattr(obj, '_employees_count'):
            return obj._employees_count
        return obj.employees.filter(is_active=True).count()


class DepartmentSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source='company.name', read_only=True)
    parent_department_name = serializers.CharField(
        source='parent_department.name',
        read_only=True,
        allow_null=True
    )
    employees_count = serializers.SerializerMethodField()
    
    class Meta:
        model = Department
        fields = [
            'id', 'company', 'company_name', 'name', 'code', 'description',
            'parent_department', 'parent_department_name',
            'employees_count', 'is_active',
            'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']
    
    def validate(self, data):
        parent = data.get('parent_department')
        company = data.get('company', getattr(self.instance, 'company', None))
        if parent and company and parent.company_id != company.id:
            raise serializers.ValidationError(
                {'parent_department': 'Родительский отдел должен принадлежать той же компании'}
            )
        return data
    
    def get_employees_count(self, obj):
        if hasattr(obj, '_employees_count'):
            return obj._employees_count
        return obj.employees.filter(is_active=True).count()


class PermissionSerializer(serializers.ModelSerializer):
    action_display = serializers.CharField(source='get_action_display', read_only=True)
    resource_display = serializers.CharField(source='get_resource_display', read_only=True)
    scope_display = serializers.CharField(source='get_scope_display', read_only=True)
    
    class Meta:
        model = Permission
        fields = [
            'id', 'code', 'name', 'description',
            'action', 'action_display',
            'resource', 'resource_display',
            'scope', 'scope_display',
            'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ['code', 'name', 'created_at', 'updated_at']


class RoleListSerializer(serializers.ModelSerializer):
    scope_display = serializers.CharField(source='get_scope_display', read_only=True)
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    permissions = PermissionSerializer(many=True, read_only=True)
    permissions_count = serializers.SerializerMethodField()
    users_count = serializers.SerializerMethodField()
    # Компании, в которых действует роль. Пустой список = роль общесистемная.
    # Клиенту это нужно, чтобы считать права так же, как считает сервер.
    company_ids = serializers.PrimaryKeyRelatedField(
        source='companies', many=True, read_only=True
    )
    
    class Meta:
        model = Role
        fields = [
            'id', 'name', 'code', 'description',
            'scope', 'scope_display',
            'category', 'category_display',
            'permissions', 'permissions_count', 'users_count',
            'company_ids',
            'is_system', 'is_active',
            'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']
    
    def get_permissions_count(self, obj):
        # Используем prefetched cache если есть, иначе аннотацию
        if hasattr(obj, '_permissions_count'):
            return obj._permissions_count
        # Если permissions уже prefetchнуты, считаем в Python чтобы не делать extra query
        if 'permissions' in getattr(obj, '_prefetched_objects_cache', {}):
            return sum(1 for p in obj.permissions.all() if p.is_active)
        return obj.permissions.filter(is_active=True).count()
    
    def get_users_count(self, obj):
        if hasattr(obj, '_users_count'):
            return obj._users_count
        return obj.user_profiles.filter(is_active=True).count()


class RoleDetailSerializer(serializers.ModelSerializer):
    scope_display = serializers.CharField(source='get_scope_display', read_only=True)
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    permissions = PermissionSerializer(many=True, read_only=True)
    permission_ids = serializers.PrimaryKeyRelatedField(
        many=True,
        write_only=True,
        queryset=Permission.objects.all(),
        source='permissions'
    )
    companies = CompanySerializer(many=True, read_only=True)
    company_ids = serializers.PrimaryKeyRelatedField(
        many=True,
        write_only=True,
        queryset=Company.objects.all(),
        source='companies',
        required=False
    )
    created_by_name = serializers.CharField(
        source='created_by.get_full_name',
        read_only=True,
        allow_null=True
    )
    
    class Meta:
        model = Role
        fields = [
            'id', 'name', 'code', 'description',
            'scope', 'scope_display',
            'category', 'category_display',
            'permissions', 'permission_ids',
            'companies', 'company_ids',
            'is_system', 'is_active',
            'created_at', 'updated_at',
            'created_by', 'created_by_name'
        ]
        read_only_fields = ['created_at', 'updated_at', 'created_by', 'is_system']
    
    def validate(self, data):
        # Системные роли не могут быть изменены через API
        if self.instance and self.instance.is_system:
            raise serializers.ValidationError(
                "Системные роли не могут быть изменены"
            )
        
        # M-18: Валидация Permission.scope <= Role.scope
        # Роль с scope=DEPARTMENT не должна содержать разрешения с scope=SYSTEM
        SCOPE_HIERARCHY = ['SYSTEM', 'COMPANY', 'DEPARTMENT', 'OWN']
        role_scope = data.get('scope', getattr(self.instance, 'scope', None))
        permissions_list = data.get('permissions')  # source='permissions' from permission_ids
        
        if role_scope and permissions_list:
            role_scope_idx = SCOPE_HIERARCHY.index(role_scope) if role_scope in SCOPE_HIERARCHY else 0
            violations = []
            for perm in permissions_list:
                perm_scope_idx = SCOPE_HIERARCHY.index(perm.scope) if perm.scope in SCOPE_HIERARCHY else 0
                if perm_scope_idx < role_scope_idx:
                    violations.append(
                        f"{perm.code} (scope={perm.scope})"
                    )
            if violations:
                raise serializers.ValidationError({
                    'permission_ids': (
                        f"Роль с областью действия '{role_scope}' не может содержать "
                        f"разрешения с более широкой областью: {', '.join(violations)}"
                    )
                })
        
        return data


class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    
    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name', 'email', 'full_name']
    
    def get_full_name(self, obj):
        return obj.get_full_name() or obj.username


class UserProfileListSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    user_username = serializers.CharField(source='user.username', read_only=True)
    user_full_name = serializers.SerializerMethodField()
    company_name = serializers.CharField(source='company.name', read_only=True, allow_null=True)
    department_name = serializers.CharField(source='department.name', read_only=True, allow_null=True)
    roles = RoleListSerializer(many=True, read_only=True)
    roles_names = serializers.SerializerMethodField()
    
    class Meta:
        model = UserProfile
        fields = [
            'id', 'user', 'user_username', 'user_full_name',
            'company', 'company_name',
            'department', 'department_name',
            'roles', 'roles_names', 'position', 'phone',
            'is_system_admin', 'is_active',
            'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']
    
    def get_user_full_name(self, obj):
        """Возвращает ФИО пользователя"""
        if obj.user:
            full_name = obj.user.get_full_name()
            if full_name:
                return full_name
            return obj.user.username
        return None
    
    def get_roles_names(self, obj):
        return [role.name for role in obj.roles.filter(is_active=True)]


class UserProfileDetailSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    company = CompanySerializer(read_only=True)
    department = DepartmentSerializer(read_only=True)
    roles = RoleListSerializer(many=True, read_only=True)
    
    company_id = serializers.PrimaryKeyRelatedField(
        queryset=Company.objects.all(),
        source='company',
        write_only=True,
        required=False,
        allow_null=True
    )
    department_id = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(),
        source='department',
        write_only=True,
        required=False,
        allow_null=True
    )
    role_ids = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=Role.objects.all(),
        source='roles',
        write_only=True,
        required=False
    )
    
    all_permissions = serializers.SerializerMethodField()

    # Имя, фамилия и e-mail хранятся в учётной записи (User), а не в профиле.
    # Раньше поле user было только для чтения: форма правки их не отправляла,
    # а сервер молча игнорировал — изменить ФИО сотрудника было нельзя
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True, write_only=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, write_only=True)
    email = serializers.EmailField(required=False, allow_blank=True, write_only=True)

    USER_FIELDS = ('first_name', 'last_name', 'email')

    class Meta:
        model = UserProfile
        fields = [
            'id', 'user', 'first_name', 'last_name', 'email', 'company', 'company_id',
            'department', 'department_id',
            'roles', 'role_ids',
            'position', 'phone', 'avatar',
            'is_system_admin', 'is_active',
            'all_permissions',
            'created_at', 'updated_at'
        ]
        # is_system_admin меняется правкой — смену разрешает только системному
        # администратору UserProfileViewSet.perform_update (раньше флажок в форме
        # молча игнорировался). is_active — только через ban/unban: там же
        # блокируется учётная запись и пишется журнал
        read_only_fields = ['is_active', 'is_deleted', 'created_at', 'updated_at']
    
    def get_all_permissions(self, obj):
        permissions = obj.get_all_permissions()
        return PermissionSerializer(permissions, many=True).data

    def update(self, instance, validated_data):
        account = {field: validated_data.pop(field) for field in self.USER_FIELDS if field in validated_data}
        profile = super().update(instance, validated_data)
        if account:
            for field, value in account.items():
                setattr(profile.user, field, value.strip())
            profile.user.save(update_fields=list(account))
        return profile
    
    def validate_company_id(self, value):
        # Перенос профиля в компанию, к которой нет доступа, — эскалация
        allowed = accessible_company_ids(self.context.get('request'))
        if value is not None and allowed is not None and value.pk not in allowed:
            raise serializers.ValidationError(
                "Нельзя перевести пользователя в компанию, к которой у вас нет доступа"
            )
        return value

    def validate(self, data):
        # Проверяем что отдел принадлежит компании
        department = data.get('department')
        company = data.get('company', getattr(self.instance, 'company', None))
        
        if department and company:
            if department.company != company:
                raise serializers.ValidationError(
                    "Отдел должен принадлежать выбранной компании"
                )
        
        return data


class CurrentUserProfileSerializer(UserProfileDetailSerializer):
    """
    Профиль текущего пользователя — без плоского списка всех разрешений.

    `all_permissions` — это те же самые разрешения, что уже лежат внутри
    `roles[].permissions`, развёрнутые второй раз. Этот профиль запрашивается
    при входе и при каждом запуске приложения, и такая половина ответа
    (около 200 КБ из 416 КБ) не читается никем: клиентская часть считает
    права по `roles[].permissions` сама — см. `collectPermissions`
    в `utils/permissions.ts`. У карточки сотрудника в настройках
    (`UserProfileViewSet`) поле остаётся: там администратор смотрит
    именно действующие права.
    """

    class Meta(UserProfileDetailSerializer.Meta):
        fields = [f for f in UserProfileDetailSerializer.Meta.fields
                  if f != 'all_permissions']


class PermissionLogSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(
        source='user.get_full_name',
        read_only=True,
        allow_null=True
    )
    
    class Meta:
        model = PermissionLog
        fields = [
            'id', 'user', 'user_name', 'action',
            'entity_type', 'entity_id', 'details',
            'ip_address', 'created_at'
        ]
        read_only_fields = fields


class UserPermissionCheckSerializer(serializers.Serializer):
    """
    Serializer для проверки разрешений пользователя
    """
    action = serializers.ChoiceField(choices=Permission.Action.choices)
    resource = serializers.ChoiceField(choices=Permission.Resource.choices)
    scope = serializers.ChoiceField(
        choices=Permission.Scope.choices,
        required=False
    )
    object_id = serializers.IntegerField(required=False, allow_null=True)


class BulkPermissionAssignSerializer(serializers.Serializer):
    """
    Serializer для массового назначения разрешений роли
    """
    role_id = serializers.IntegerField()
    permission_ids = serializers.ListField(
        child=serializers.IntegerField(),
        allow_empty=False
    )
    action = serializers.ChoiceField(choices=['add', 'remove', 'set'])
    
    def validate_role_id(self, value):
        try:
            role = Role.objects.get(id=value)
            if role.is_system:
                raise serializers.ValidationError(
                    "Нельзя изменять разрешения системных ролей"
                )
            return value
        except Role.DoesNotExist:
            raise serializers.ValidationError("Роль не найдена") from None
    
    def validate_permission_ids(self, value):
        existing_ids = Permission.objects.filter(
            id__in=value,
            is_active=True
        ).values_list('id', flat=True)
        
        invalid_ids = set(value) - set(existing_ids)
        if invalid_ids:
            raise serializers.ValidationError(
                f"Разрешения с ID {invalid_ids} не найдены или неактивны"
            )
        
        return value

    def validate(self, data):
        """M-18: Валидация scope разрешений относительно scope роли"""
        action = data.get('action')
        if action in ('add', 'set'):
            SCOPE_HIERARCHY = ['SYSTEM', 'COMPANY', 'DEPARTMENT', 'OWN']
            try:
                role = Role.objects.get(id=data['role_id'])
            except Role.DoesNotExist:
                return data  # уже обработано в validate_role_id
            
            role_scope_idx = SCOPE_HIERARCHY.index(role.scope) if role.scope in SCOPE_HIERARCHY else 0
            permissions = Permission.objects.filter(
                id__in=data['permission_ids'],
                is_active=True
            )
            violations = []
            for perm in permissions:
                perm_scope_idx = SCOPE_HIERARCHY.index(perm.scope) if perm.scope in SCOPE_HIERARCHY else 0
                if perm_scope_idx < role_scope_idx:
                    violations.append(f"{perm.code} (scope={perm.scope})")
            
            if violations:
                raise serializers.ValidationError({
                    'permission_ids': (
                        f"Роль '{role.name}' с областью действия '{role.scope}' "
                        f"не может содержать разрешения с более широкой областью: "
                        f"{', '.join(violations)}"
                    )
                })
        
        return data


class UserCreateSerializer(serializers.Serializer):
    """
    Serializer для создания нового пользователя с профилем
    """
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    email = serializers.EmailField(required=False, allow_blank=True)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    
    # Поля профиля
    company_id = serializers.IntegerField(required=False, allow_null=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    role_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_empty=True
    )
    position = serializers.CharField(max_length=255, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    is_system_admin = serializers.BooleanField(default=False)
    is_active = serializers.BooleanField(default=True)
    
    def validate_password(self, value):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError
        try:
            validate_password(value)
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.messages) from e
        return value
    
    def validate_username(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError(
                "Пользователь с таким именем уже существует"
            )
        return value
    
    def validate_email(self, value):
        if value and User.objects.filter(email=value).exists():
            raise serializers.ValidationError(
                "Пользователь с таким email уже существует"
            )
        return value
    
    def validate_company_id(self, value):
        if value:
            try:
                Company.objects.get(id=value, is_active=True)
            except Company.DoesNotExist:
                raise serializers.ValidationError("Компания не найдена") from None
            # Проверка доступа: без неё пользователя можно завести в чужой компании
            allowed = accessible_company_ids(self.context.get('request'))
            if allowed is not None and value not in allowed:
                raise serializers.ValidationError(
                    "Нельзя создать пользователя в компании, к которой у вас нет доступа"
                )
        return value
    
    def validate_department_id(self, value):
        if value:
            try:
                Department.objects.get(id=value, is_active=True)
            except Department.DoesNotExist:
                raise serializers.ValidationError("Отдел не найден") from None
        return value

    def validate(self, data):
        data = super().validate(data)
        company_id = data.get('company_id')
        department_id = data.get('department_id')
        if department_id:
            department = Department.objects.filter(id=department_id).first()
            # Отдел обязан относиться к той же компании — иначе профиль
            # оказывается в одной компании, а его отдел в другой
            if department and company_id and department.company_id != company_id:
                raise serializers.ValidationError(
                    {'department_id': 'Отдел должен принадлежать выбранной компании'}
                )
            if department and not company_id:
                raise serializers.ValidationError(
                    {'company_id': 'Укажите компанию, которой принадлежит отдел'}
                )
        return data
    
    def validate_role_ids(self, value):
        if value:
            existing_ids = Role.objects.filter(
                id__in=value,
                is_active=True
            ).values_list('id', flat=True)
            
            invalid_ids = set(value) - set(existing_ids)
            if invalid_ids:
                raise serializers.ValidationError(
                    f"Роли с ID {invalid_ids} не найдены или неактивны"
                )
        return value
    
    def create(self, validated_data):
        # Извлекаем данные для User
        username = validated_data['username']
        password = validated_data['password']
        email = validated_data.get('email', '')
        first_name = validated_data.get('first_name', '')
        last_name = validated_data.get('last_name', '')
        
        # Создаём пользователя (сигнал автоматически создаёт профиль)
        user = User.objects.create_user(
            username=username,
            password=password,
            email=email,
            first_name=first_name,
            last_name=last_name
        )
        
        # Обновляем профиль, созданный сигналом
        profile = user.profile
        profile.company_id = validated_data.get('company_id')
        profile.department_id = validated_data.get('department_id')
        profile.position = validated_data.get('position', '')
        profile.phone = validated_data.get('phone', '')
        profile.is_system_admin = validated_data.get('is_system_admin', False)
        profile.is_active = validated_data.get('is_active', True)
        profile.save()
        
        # Назначаем роли
        role_ids = validated_data.get('role_ids', [])
        if role_ids:
            roles = Role.objects.filter(id__in=role_ids)
            profile.roles.set(roles)
        
        return profile


class PartnerAPIKeySerializer(serializers.ModelSerializer):
    """Сериализатор для API-ключей партнёров (чтение — ключ замаскирован)"""
    companies_data = CompanySerializer(source='companies', many=True, read_only=True)
    is_expired = serializers.SerializerMethodField()
    available_scopes = serializers.SerializerMethodField()
    key_masked = serializers.SerializerMethodField(help_text="Замаскированный API-ключ (первые 8 символов)")
    
    class Meta:
        model = PartnerAPIKey
        fields = [
            'id', 'name', 'key_masked', 'description', 'companies', 'companies_data',
            'allowed_scopes', 'available_scopes',
            'is_active', 'expires_at', 'allowed_ips',
            'requests_per_minute', 'requests_per_day',
            'created_at', 'last_used_at', 'is_expired'
        ]
        read_only_fields = ['key_masked', 'created_at', 'last_used_at']
    
    def get_key_masked(self, obj):
        """Возвращает замаскированный ключ: первые 8 символов + ***"""
        return obj.key_masked
    
    def get_is_expired(self, obj):
        from django.utils import timezone
        if obj.expires_at and obj.expires_at < timezone.now():
            return True
        return False
    
    def get_available_scopes(self, obj):
        """Возвращает список всех доступных scopes с описаниями"""
        return [
            {'value': choice[0], 'label': choice[1]}
            for choice in PartnerAPIKey.AllowedScope.choices
        ]


class ChangePasswordSerializer(serializers.Serializer):
    """Сериализатор для смены пароля пользователя администратором"""
    new_password = serializers.CharField(min_length=8, write_only=True)
    confirm_password = serializers.CharField(min_length=8, write_only=True)
    
    def validate(self, data):
        if data['new_password'] != data['confirm_password']:
            raise serializers.ValidationError({
                'confirm_password': 'Пароли не совпадают'
            })
        return data


class OwnPasswordChangeSerializer(ChangePasswordSerializer):
    """
    Смена собственного пароля. Нужен текущий пароль: иначе любой, кто сел за
    оставленный открытым компьютер, сменил бы пароль и забрал учётную запись.
    Пользователь передаётся в context['user'].
    """
    current_password = serializers.CharField(write_only=True)

    def validate_current_password(self, value):
        if not self.context['user'].check_password(value):
            raise serializers.ValidationError('Текущий пароль указан неверно')
        return value


class PartnerKeyCompaniesMixin:
    """
    Ключ открывает данные только тех компаний, которые доступны его автору.

    Поле принимало любую компанию: сотрудник одной компании выписывал ключ
    на другую и читал через партнёрский API её проекты, объекты и цены.
    """

    def validate_companies(self, value):
        allowed = accessible_company_ids(self.context.get('request'))
        if allowed is None:
            return value
        if not value:
            raise serializers.ValidationError(
                'Укажите компании, к данным которых даётся доступ.')
        denied = {company.pk for company in value} - set(allowed)
        if denied:
            raise serializers.ValidationError(
                f'Компании {sorted(denied)} недоступны — нельзя открыть их данные партнёру.')
        return value


class PartnerAPIKeyCreateSerializer(PartnerKeyCompaniesMixin, serializers.ModelSerializer):
    """Сериализатор для создания API-ключа (ключ генерируется автоматически)"""
    key = serializers.SerializerMethodField(help_text="API-ключ открытым текстом (только в ответе на создание)")
    
    class Meta:
        model = PartnerAPIKey
        fields = [
            'id', 'name', 'key', 'description', 'companies', 'allowed_scopes',
            'is_active', 'expires_at', 'allowed_ips',
            'requests_per_minute', 'requests_per_day',
            'created_at'
        ]
        read_only_fields = ['key', 'created_at']
    
    def validate_allowed_scopes(self, value):
        """Проверяем, что все scopes входят в допустимые"""
        valid_scopes = {choice[0] for choice in PartnerAPIKey.AllowedScope.choices}
        invalid = [s for s in value if s not in valid_scopes]
        if invalid:
            raise serializers.ValidationError(
                f"Недопустимые scopes: {invalid}. "
                f"Допустимые: {sorted(valid_scopes)}"
            )
        return value
    
    def validate(self, data):
        # Поле необязательное: без него validate_companies не вызывается
        if 'companies' not in data:
            try:
                self.validate_companies([])
            except serializers.ValidationError as error:
                raise serializers.ValidationError({'companies': error.detail}) from error
        return data
    
    def get_key(self, obj):
        """Ключ открытым текстом: виден только в ответе на создание"""
        return obj.issued_key


class PartnerAPIKeyUpdateSerializer(PartnerKeyCompaniesMixin, serializers.ModelSerializer):
    """Сериализатор для редактирования API-ключа"""
    
    class Meta:
        model = PartnerAPIKey
        fields = [
            'id', 'name', 'description', 'companies', 'allowed_scopes',
            'is_active', 'expires_at', 'allowed_ips',
            'requests_per_minute', 'requests_per_day'
        ]
    
    def validate_allowed_scopes(self, value):
        """Проверяем, что все scopes входят в допустимые"""
        valid_scopes = {choice[0] for choice in PartnerAPIKey.AllowedScope.choices}
        invalid = [s for s in value if s not in valid_scopes]
        if invalid:
            raise serializers.ValidationError(
                f"Недопустимые scopes: {invalid}. "
                f"Допустимые: {sorted(valid_scopes)}"
            )
        return value
