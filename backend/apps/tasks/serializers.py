"""
Сериализаторы для системы управления задачами
"""
from rest_framework import serializers
from django.contrib.auth.models import User
from django.utils import timezone
from apps.crm.models import Application, Client, Meeting
from apps.deals.models import Booking, Deal
from apps.finances.models import Payment
from permissions.backends import get_filtered_queryset
from .models import Task, TaskComment, TaskLog


def task_links(task):
    """
    Всё, к чему привязана задача, — одним списком для интерфейса: вид, номер,
    подпись и адрес карточки. Связи загружены заранее (select_related в
    TaskViewSet), поэтому список стоит ноль запросов.
    """
    links = []
    if task.application_id:
        links.append({'kind': 'application', 'id': task.application_id, 'label': f'№{task.application_id}',
                      'url': f'/applications/{task.application_id}'})
    if task.deal_id:
        deal = task.deal
        links.append({'kind': 'deal', 'id': task.deal_id,
                      'label': (deal.contract_number if deal and deal.contract_number else f'№{task.deal_id}'),
                      'url': f'/deals/{task.deal_id}'})
    if task.booking_id:
        links.append({'kind': 'booking', 'id': task.booking_id, 'label': f'№{task.booking_id}',
                      'url': f'/bookings/{task.booking_id}'})
    if task.meeting_id:
        meeting = task.meeting
        # Только дата: метка должна помещаться в строку списка задач
        label = timezone.localtime(meeting.planned_date).strftime('%d.%m.%Y') if meeting else f'№{task.meeting_id}'
        links.append({'kind': 'meeting', 'id': task.meeting_id, 'label': label, 'url': '/meetings'})
    if task.payment_id:
        payment = task.payment
        label = (f'{payment.amount:,.0f} {payment.currency} · {payment.due_date:%d.%m.%Y}'.replace(',', ' ')
                 if payment else f'№{task.payment_id}')
        links.append({'kind': 'payment', 'id': task.payment_id, 'label': label,
                      'url': f'/finances/{task.payment_id}'})
    if task.client_id:
        links.append({'kind': 'client', 'id': task.client_id,
                      'label': task.client.full_name if task.client else f'№{task.client_id}',
                      'url': f'/clients/{task.client_id}'})
    return links



class UserBriefSerializer(serializers.ModelSerializer):
    """Краткая информация о пользователе"""
    full_name = serializers.SerializerMethodField()
    
    class Meta:
        model = User
        fields = ['id', 'username', 'full_name', 'email']
    
    def get_full_name(self, obj):
        return obj.get_full_name() or obj.username


class TaskCommentSerializer(serializers.ModelSerializer):
    """Сериализатор для комментариев к задаче"""
    user = UserBriefSerializer(read_only=True)
    
    class Meta:
        model = TaskComment
        fields = [
            'id', 'task', 'user', 'text',
            'attachment', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'user', 'created_at', 'updated_at']
    
    def create(self, validated_data):
        # Автоматически устанавливаем текущего пользователя
        validated_data['user'] = self.context['request'].user
        return super().create(validated_data)

    def to_representation(self, instance):
        from real_estate_project.media_access import build_media_url

        representation = super().to_representation(instance)
        if instance.attachment:
            representation['attachment'] = build_media_url(instance.attachment)
        return representation


class TaskLogSerializer(serializers.ModelSerializer):
    """Сериализатор для логов задачи"""
    user = UserBriefSerializer(read_only=True)
    
    class Meta:
        model = TaskLog
        fields = [
            'id', 'task', 'user', 'action',
            'old_value', 'new_value', 'created_at'
        ]
        read_only_fields = ['id', 'created_at']


class TaskSerializer(serializers.ModelSerializer):
    """Основной сериализатор для задач"""
    creator = UserBriefSerializer(read_only=True)
    assignee = UserBriefSerializer(read_only=True)
    watchers = UserBriefSerializer(many=True, read_only=True)
    
    # Write-only поля для создания/обновления
    assignee_id = serializers.IntegerField(required=True, write_only=True)
    watcher_ids = serializers.ListField(
        child=serializers.IntegerField(),
        write_only=True,
        required=False,
        allow_empty=True
    )
    
    # Дополнительные поля
    is_overdue = serializers.ReadOnlyField()
    time_spent = serializers.ReadOnlyField()
    comments_count = serializers.SerializerMethodField()
    subtasks_count = serializers.SerializerMethodField()
    
    # Информация о компании и отделе
    company_name = serializers.CharField(source='company.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True, allow_null=True)

    # Карточка, к которой относится задача. Принимаются только заявки и
    # клиенты, которых пользователь видит сам: иначе по номеру можно было бы
    # привязать задачу к чужой карточке и увидеть её имя в ответе
    application = serializers.PrimaryKeyRelatedField(
        queryset=Application.objects.filter(is_deleted=False), required=False, allow_null=True)
    client = serializers.PrimaryKeyRelatedField(
        queryset=Client.objects.all(), required=False, allow_null=True)
    client_name = serializers.CharField(source='client.full_name', read_only=True, default=None)
    # Сделка, бронь, встреча, платёж — тоже только из видимых пользователю
    deal = serializers.PrimaryKeyRelatedField(queryset=Deal.objects.all(), required=False, allow_null=True)
    booking = serializers.PrimaryKeyRelatedField(queryset=Booking.objects.all(), required=False, allow_null=True)
    meeting = serializers.PrimaryKeyRelatedField(
        queryset=Meeting.objects.filter(is_deleted=False), required=False, allow_null=True)
    payment = serializers.PrimaryKeyRelatedField(queryset=Payment.objects.all(), required=False, allow_null=True)
    links = serializers.SerializerMethodField()

    def get_links(self, obj):
        return task_links(obj)
    
    class Meta:
        model = Task
        fields = [
            'id', 'title', 'description', 'status', 'priority',
            'creator', 'assignee', 'assignee_id',
            'watchers', 'watcher_ids',
            'created_at', 'started_at', 'deadline', 'completed_at', 'completed_with_delay', 'updated_at',
            'company', 'company_name', 'department', 'department_name',
            'estimated_hours', 'actual_hours', 'tags',
            'parent_task', 'is_overdue', 'time_spent',
            'comments_count', 'subtasks_count',
            'application', 'client', 'client_name', 'deal', 'booking', 'meeting', 'payment', 'links',
        ]
        read_only_fields = ['id', 'created_at', 'completed_at', 'completed_with_delay', 'updated_at', 'company', 'department']
        extra_kwargs = {
            'company': {'required': False},  # Будет установлено автоматически из профиля
            'department': {'required': False},
        }
    
    def get_comments_count(self, obj):
        """Количество комментариев"""
        return obj.comments.count()
    
    def get_subtasks_count(self, obj):
        """Количество подзадач"""
        return obj.subtasks.count()
    
    def validate_deadline(self, value):
        """
        Проверка дедлайна.

        У существующей задачи прежний срок можно оставить как есть: раньше
        просроченную задачу нельзя было отредактировать вовсе, потому что
        форма всегда присылала дедлайн вместе с остальными полями.
        """
        from datetime import datetime, date

        if self.instance and value == self.instance.deadline:
            return value
        # Если value это date, сравниваем с сегодняшней датой
        if isinstance(value, date) and not isinstance(value, datetime):
            if value < timezone.localdate():
                raise serializers.ValidationError("Дедлайн не может быть в прошлом")
        # Если value это datetime, сравниваем с текущим временем
        elif isinstance(value, datetime):
            if value < timezone.now():
                raise serializers.ValidationError("Дедлайн не может быть в прошлом")
        return value
    
    def validate_assignee_id(self, value):
        """Проверка существования исполнителя и scope-check компании"""
        assignee = User.objects.filter(id=value).select_related('profile').first()
        if assignee is None:
            raise serializers.ValidationError("Пользователь не найден")

        # Проверяем что исполнитель из той же компании.
        # Раньше исключение валидации перехватывалось общим except и проверка
        # не срабатывала никогда — задачи уходили в чужие компании.
        request_user = self.context['request'].user
        if request_user.is_superuser:
            return value
        request_profile = getattr(request_user, 'profile', None)
        if request_profile is None or request_profile.is_system_admin:
            return value

        assignee_profile = getattr(assignee, 'profile', None)
        if request_profile.company:
            if assignee_profile is None or assignee_profile.company_id != request_profile.company_id:
                raise serializers.ValidationError("Исполнитель не принадлежит вашей компании.")
        return value
    
    def validate_watcher_ids(self, value):
        """
        Наблюдатели — только из своей компании.

        Наблюдатель входит в фильтр видимости задач (`Q(watchers=user)`),
        поэтому сотрудник чужой компании, добавленный в наблюдатели, начинал
        видеть задачу целиком — с описанием и комментариями. Список ставился
        через `watchers.set()` вообще без проверок.
        """
        if not value:
            return value

        request_user = self.context['request'].user
        if request_user.is_superuser:
            return value
        request_profile = getattr(request_user, 'profile', None)
        if request_profile is None or request_profile.is_system_admin:
            return value
        if not request_profile.company:
            return value

        watchers = User.objects.filter(id__in=value).select_related('profile')
        found = {user.pk for user in watchers}
        missing = sorted(set(value) - found)
        if missing:
            raise serializers.ValidationError('Пользователи не найдены: %s.' % missing)

        foreign = sorted(
            user.pk for user in watchers
            if getattr(user, 'profile', None) is None
            or user.profile.company_id != request_profile.company_id
        )
        if foreign:
            raise serializers.ValidationError(
                'Наблюдатели %s не принадлежат вашей компании.' % foreign)
        return value

    def _ensure_visible(self, value, resource, message):
        if value is None:
            return value
        user = self.context['request'].user
        model = type(value)
        if not get_filtered_queryset(user, model.objects.filter(pk=value.pk), resource).exists():
            raise serializers.ValidationError(message)
        return value

    def validate_application(self, value):
        return self._ensure_visible(value, 'APPLICATION', 'Заявка не найдена или недоступна.')

    def validate_client(self, value):
        return self._ensure_visible(value, 'CLIENT', 'Клиент не найден или недоступен.')

    def validate_deal(self, value):
        return self._ensure_visible(value, 'DEAL', 'Сделка не найдена или недоступна.')

    def validate_booking(self, value):
        return self._ensure_visible(value, 'BOOKING', 'Бронь не найдена или недоступна.')

    def validate_meeting(self, value):
        return self._ensure_visible(value, 'MEETING', 'Встреча не найдена или недоступна.')

    def validate_payment(self, value):
        return self._ensure_visible(value, 'PAYMENT', 'Платёж не найден или недоступен.')

    def _link_client(self, data):
        """
        Задача по заявке, сделке, брони, встрече или платежу относится и к их
        клиенту.

        Клиента берём из привязанной карточки, если его не прислали. Если
        карточки разных клиентов или прислан другой клиент — это ошибка
        формы: задача оказалась бы в лентах двух разных людей.
        """
        linked = [data[name] for name in ('application', 'deal', 'booking', 'meeting', 'payment') if data.get(name)]
        if not linked:
            return
        owners = {item.client_id for item in linked}
        if len(owners) > 1:
            raise serializers.ValidationError({'client': 'Привязанные карточки относятся к разным клиентам.'})
        owner = owners.pop()
        client = data.get('client')
        if client is None:
            data['client'] = linked[0].client
        elif client.pk != owner:
            raise serializers.ValidationError({'client': 'Клиент не совпадает с клиентом привязанной карточки.'})

    def validate(self, data):
        """Общая валидация"""
        self._link_client(data)
        # Проверка подзадачи
        if 'parent_task' in data and data['parent_task']:
            parent = data['parent_task']
            if parent.parent_task:
                raise serializers.ValidationError({
                    'parent_task': 'Нельзя создавать подзадачу для подзадачи (максимум 2 уровня)'
                })
        
        # Валидация при обновлении
        if self.instance:
            user = self.context['request'].user
            task = self.instance
            
            # Блокируем редактирование завершенных задач (если нет FORCE_EDIT)
            if task.status == 'COMPLETED':
                from permissions.backends import can_user_perform_action
                has_force_edit = can_user_perform_action(user, 'FORCE_EDIT', 'TASK', obj=task)
                
                if not has_force_edit:
                    raise serializers.ValidationError(
                        "Редактирование завершенной задачи запрещено. Необходимо специальное разрешение."
                    )
            
            # Проверка редактирования задачи в работе
            if task.status == 'IN_PROGRESS':
                from permissions.backends import can_user_perform_action
                
                # Проверяем, есть ли у пользователя специальное разрешение на редактирование задачи в работе
                has_edit_in_progress = can_user_perform_action(user, 'EDIT_IN_PROGRESS', 'TASK', obj=task)
                
                # Если пользователь - исполнитель задачи
                is_assignee = task.assignee == user
                
                if not has_edit_in_progress:
                    # Исполнитель может только уменьшать deadline
                    if is_assignee:
                        # Проверяем какие поля пытаются изменить
                        forbidden_fields = set(data.keys()) - {'deadline', 'watcher_ids', 'tags'}
                        if forbidden_fields:
                            raise serializers.ValidationError(
                                "Вы можете изменять только дедлайн, теги и наблюдателей у задачи в работе"
                            )
                        
                        # Если изменяется deadline - проверяем что он только уменьшается
                        if 'deadline' in data:
                            new_deadline = data['deadline']
                            if new_deadline > task.deadline:
                                raise serializers.ValidationError({
                                    'deadline': 'Вы можете только уменьшать срок выполнения задачи'
                                })
                    else:
                        # Не исполнитель и нет специального разрешения
                        raise serializers.ValidationError(
                            "Редактирование задачи в работе запрещено. Необходимо специальное разрешение."
                        )
            
            # Проверка возврата отменённой задачи
            if task.status == 'CANCELLED':
                from permissions.backends import can_user_perform_action
                
                # Разрешаем редактировать отмененные задачи с FORCE_EDIT или только возврат с REOPEN
                has_force_edit = can_user_perform_action(user, 'FORCE_EDIT', 'TASK', obj=task)
                
                if not has_force_edit:
                    # Разрешаем только возврат в работу, остальное редактирование запрещено
                    if 'status' in data and data['status'] != 'CANCELLED':
                        has_reopen = can_user_perform_action(user, 'REOPEN', 'TASK', obj=task)
                        if not has_reopen:
                            raise serializers.ValidationError({
                                'status': 'У вас нет прав для возврата отменённой задачи в работу'
                            })
                    else:
                        # Попытка редактировать отмененную задачу без смены статуса
                        raise serializers.ValidationError(
                            "Редактирование отмененной задачи запрещено. Используйте функцию возврата в работу или получите специальное разрешение."
                        )
                
                # При возврате задачи проверяем сроки
                if 'started_at' in data and data['started_at']:
                    if data['started_at'] < timezone.now():
                        raise serializers.ValidationError({
                            'started_at': 'Время начала задачи не может быть в прошлом'
                        })
        
        return data
    
    def create(self, validated_data):
        """Создание задачи"""
        # Извлекаем ID полей для связей
        assignee_id = validated_data.pop('assignee_id')
        watcher_ids = validated_data.pop('watcher_ids', [])
        
        # Устанавливаем создателя как текущего пользователя
        user = self.context['request'].user
        validated_data['creator'] = user
        validated_data['assignee_id'] = assignee_id
        
        # Автоматически устанавливаем company и department из профиля создателя
        if hasattr(user, 'profile') and user.profile:
            if 'company' not in validated_data and user.profile.company:
                validated_data['company'] = user.profile.company
            if 'department' not in validated_data and user.profile.department:
                validated_data['department'] = user.profile.department
        
        # Проверяем что company установлена (обязательное поле)
        if 'company' not in validated_data or validated_data.get('company') is None:
            raise serializers.ValidationError({
                'company': 'Не удалось определить компанию. Убедитесь, что у вашего профиля указана компания.'
            })
        
        # Создаем задачу
        task = super().create(validated_data)
        
        # Добавляем наблюдателей
        if watcher_ids:
            task.watchers.set(watcher_ids)
        
        # Создаем лог
        TaskLog.objects.create(
            task=task,
            user=user,
            action="Задача создана",
            new_value={
                'title': task.title,
                'assignee': task.assignee.username,
                'deadline': task.deadline.isoformat()
            }
        )
        
        return task
    
    def update(self, instance, validated_data):
        """Обновление задачи"""
        user = self.context['request'].user
        
        # Извлекаем ID полей
        assignee_id = validated_data.pop('assignee_id', None)
        watcher_ids = validated_data.pop('watcher_ids', None)
        
        # Сохраняем старые значения для лога
        old_values = {
            'title': instance.title,
            'description': instance.description,
            'status': instance.status,
            'priority': instance.priority,
            'assignee_id': instance.assignee_id,
            'deadline': instance.deadline.isoformat() if instance.deadline else None,
            'started_at': instance.started_at.isoformat() if instance.started_at else None,
            'tags': instance.tags,
        }
        
        # Собираем изменения
        changes = {}
        
        # Обновляем assignee если передан
        if assignee_id and instance.assignee_id != assignee_id:
            changes['assignee_id'] = {'old': instance.assignee_id, 'new': assignee_id}
            instance.assignee_id = assignee_id
        
        # Обновляем основные поля
        for attr, value in validated_data.items():
            old_val = getattr(instance, attr)
            if old_val != value:
                if hasattr(old_val, 'isoformat'):
                    old_val = old_val.isoformat()
                if hasattr(value, 'isoformat'):
                    value_str = value.isoformat()
                else:
                    value_str = value
                changes[attr] = {'old': old_val, 'new': value_str}
            setattr(instance, attr, value)
        
        instance.save()
        
        # Обновляем наблюдателей
        if watcher_ids is not None:
            old_watcher_ids = list(instance.watchers.values_list('id', flat=True))
            instance.watchers.set(watcher_ids)
            if set(old_watcher_ids) != set(watcher_ids):
                changes['watchers'] = {'old': old_watcher_ids, 'new': watcher_ids}
        
        # Создаем лог если были изменения
        if changes:
            # Формируем описание изменений
            change_descriptions = []
            field_names = {
                'title': 'Название',
                'description': 'Описание',
                'status': 'Статус',
                'priority': 'Приоритет',
                'assignee_id': 'Исполнитель',
                'deadline': 'Дедлайн',
                'started_at': 'Время начала',
                'tags': 'Теги',
                'watchers': 'Наблюдатели',
                'application': 'Заявка',
                'client': 'Клиент',
            }
            
            for field in changes:
                field_name = field_names.get(field, field)
                change_descriptions.append(f"{field_name}")
            
            TaskLog.objects.create(
                task=instance,
                user=user,
                action=f"Задача изменена: {', '.join(change_descriptions[:3])}{'...' if len(change_descriptions) > 3 else ''}",
                old_value=old_values,
                new_value={
                    'title': instance.title,
                    'description': instance.description,
                    'status': instance.status,
                    'priority': instance.priority,
                    'assignee_id': instance.assignee_id,
                    'deadline': instance.deadline.isoformat() if instance.deadline else None,
                    'started_at': instance.started_at.isoformat() if instance.started_at else None,
                    'tags': instance.tags,
                }
            )
        
        return instance


class TaskListSerializer(serializers.ModelSerializer):
    """Упрощенный сериализатор для списков задач"""
    creator = UserBriefSerializer(read_only=True)
    assignee = UserBriefSerializer(read_only=True)
    is_overdue = serializers.ReadOnlyField()
    company_name = serializers.CharField(source='company.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True, allow_null=True)
    client_name = serializers.CharField(source='client.full_name', read_only=True, default=None)
    links = serializers.SerializerMethodField()

    def get_links(self, obj):
        return task_links(obj)
    
    class Meta:
        model = Task
        fields = [
            'id', 'title', 'status', 'priority',
            'creator', 'assignee',
            'created_at', 'deadline', 'is_overdue',
            'company_name', 'department_name', 'tags',
            'application', 'client', 'client_name', 'deal', 'booking', 'meeting', 'payment', 'links',
        ]
        read_only_fields = ['created_at']


class TaskKanbanSerializer(serializers.Serializer):
    """Сериализатор для канбан-доски"""
    status = serializers.CharField()
    tasks = TaskListSerializer(many=True)
    count = serializers.IntegerField()
