"""
Представление звонков в API.

Список звонков — самая тяжёлая выдача раздела: колл-центр из восьми
человек делает несколько тысяч разговоров в месяц, и каждая строка тянет
за собой сотрудника, клиента, результат и запись. Поэтому список и
карточка разведены: в списке только то, что видно в таблице, остальное
догружается при открытии. Поля связанных объектов отдаются заранее
посчитанными строками, чтобы сериализатор не ходил в базу за каждой.
"""

from rest_framework import serializers

from apps.common import EmployeeNameField
from apps.crm.phones import normalize_phone
from permissions.reference_scope import is_admin
from real_estate_project.media_access import build_media_url

from .models import Call, CallRecording, CallResult, TrackingNumber


class CallResultSerializer(serializers.ModelSerializer):
    created_by_name = EmployeeNameField(source='created_by')

    class Meta:
        model = CallResult
        fields = [
            'id', 'company', 'code', 'name', 'is_success',
            'order', 'is_active', 'created_at', 'created_by', 'created_by_name',
        ]
        read_only_fields = ['company', 'created_at', 'created_by']


class TrackingNumberSerializer(serializers.ModelSerializer):
    user_name = EmployeeNameField(source='user')
    source_display = serializers.CharField(source='get_source_display', read_only=True)

    class Meta:
        model = TrackingNumber
        fields = [
            'id', 'company', 'number', 'label', 'source', 'source_display',
            'user', 'user_name', 'external_id', 'is_active', 'created_at',
        ]
        read_only_fields = ['company', 'created_at']

    def validate_number(self, value):
        normalized = normalize_phone(value)
        if not normalized or not any(ch.isdigit() for ch in normalized):
            raise serializers.ValidationError('Укажите номер телефона.')
        return normalized

    def validate_user(self, value):
        """Номер отдают своему сотруднику: иначе звонки ушли бы в чужую компанию."""
        user = getattr(self.context.get('request'), 'user', None)
        if value is None or user is None or is_admin(user):
            return value
        own = getattr(getattr(user, 'profile', None), 'company_id', None)
        if getattr(getattr(value, 'profile', None), 'company_id', None) != own:
            raise serializers.ValidationError('Сотрудник работает в другой компании.')
        return value


class CallRecordingSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = CallRecording
        fields = [
            'id', 'status', 'status_display', 'duration_sec',
            'size_bytes', 'content_type', 'downloaded_at',
        ]


class CallListSerializer(serializers.ModelSerializer):
    """Строка таблицы «Звонки»."""

    user_name = EmployeeNameField(source='user')
    direction_display = serializers.CharField(source='get_direction_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    result_name = serializers.CharField(source='result.name', read_only=True, default=None)
    client_name = serializers.CharField(source='client.full_name', read_only=True, default=None)
    # Плеер в таблице не нужен, нужен значок «запись есть». Сама ссылка
    # выдаётся только в карточке и только тем, кому можно слушать
    has_recording = serializers.SerializerMethodField()

    class Meta:
        model = Call
        fields = [
            'id', 'direction', 'direction_display', 'status', 'status_display',
            'source', 'client_phone', 'company_phone',
            'started_at', 'duration_sec', 'talk_sec',
            'user', 'user_name', 'client', 'client_name', 'application',
            'result', 'result_name', 'comment', 'has_recording',
        ]

    def get_has_recording(self, obj):
        recording = getattr(obj, 'recording', None)
        return bool(recording and recording.status == CallRecording.Status.READY)


class CallDetailSerializer(CallListSerializer):
    """Карточка звонка: то же плюс подробности и состояние записи."""

    recording = CallRecordingSerializer(read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True, default=None)

    class Meta(CallListSerializer.Meta):
        fields = CallListSerializer.Meta.fields + [
            'provider', 'external_id', 'tracking_number',
            'company', 'department', 'department_name',
            'answered_at', 'ended_at', 'recording',
            'created_at', 'updated_at',
        ]


class CallWriteSerializer(serializers.ModelSerializer):
    """
    Правка звонка из интерфейса.

    Менять можно только итог, комментарий и привязку к клиенту или
    заявке. Всё остальное — свидетельство того, что произошло: номер,
    время и длительность пришли от оператора связи, и переписывать их
    задним числом нельзя, иначе раздел перестанет быть доказательством
    в спорной ситуации.
    """

    class Meta:
        model = Call
        fields = ['result', 'comment', 'client', 'application']

    def validate_result(self, value):
        if value is None:
            return value
        request = self.context.get('request')
        profile = getattr(getattr(request, 'user', None), 'profile', None)
        company_id = getattr(profile, 'company_id', None)
        # Чужой справочник подставить нельзя: общесистемные записи
        # (без компании) доступны всем, остальные — только своей компании
        if value.company_id is not None and company_id is not None and value.company_id != company_id:
            raise serializers.ValidationError('Результат из справочника другой компании.')
        return value


class CallManualSerializer(serializers.ModelSerializer):
    """
    Звонок, заведённый руками.

    Нужен для разговоров, которые физически не попадают в выгрузку: с
    личного номера, из мессенджера, при встрече. Источник проставляется
    системой, подменить его нельзя — иначе ручная запись была бы
    неотличима от подтверждённой оператором.
    """

    class Meta:
        model = Call
        fields = [
            'direction', 'status', 'client_phone', 'company_phone',
            'started_at', 'duration_sec', 'talk_sec',
            'client', 'application', 'result', 'comment',
        ]

    def validate(self, attrs):
        talk = attrs.get('talk_sec') or 0
        duration = attrs.get('duration_sec') or 0
        if talk > duration:
            raise serializers.ValidationError({
                'talk_sec': 'Разговор не может быть длиннее звонка.'
            })
        return attrs


def recording_url(recording):
    """
    Ссылка на файл записи с подписанным токеном.

    Каталог ``calls/`` не входит в список публичных, поэтому прямая
    ссылка на файл возвращает 403: слушать можно только по ссылке с
    токеном ограниченного срока жизни, выданной этим API.
    """
    if not recording or recording.status != CallRecording.Status.READY or not recording.file:
        return None
    return build_media_url(recording.file)
