"""
Лента событий карточки заявки и клиента, заметки и быстрое добавление заявки.

Карточка заявки раньше раскладывала историю по вкладкам: журнал отдельно,
встречи отдельно, звонки — в другом разделе, задачи — тоже. Чтобы понять,
что с клиентом уже было, менеджер обходил четыре экрана. Лента собирает
всё в один список по времени: журнал, заметки, задачи, звонки с записями,
встречи и SMS.

Каждый вид событий отбирается своими правами: звонки — по правам на
звонки, задачи — по правам на задачи и так далее. Сотрудник без права
видеть звонки не увидит их и в ленте, даже если саму заявку ему открыть
можно.
"""

import re

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common import employee_name
from permissions.backends import can_user_perform_action, get_filtered_queryset
from permissions.reference_scope import company_for_new_record

from .leads import find_client_by_phone, register_lead
from .models import Application, ApplicationLog, Client, ClientLog, Meeting, Note
from .phones import normalize_phone

# Сколько событий отдаётся за раз. У карточки со многолетней историей их
# могут быть тысячи, а читают обычно последние
FEED_LIMIT = 200

CLOSED_TASK_STATUSES = ('COMPLETED', 'CANCELLED')


def _iso(value):
    return value.isoformat() if value is not None else None


def _can_view(user, resource):
    return can_user_perform_action(user, 'VIEW', resource)


def _log_events(logs):
    return [
        {
            'kind': 'log',
            'id': f'log-{log.pk}',
            'at': _iso(log.created_at),
            'user': employee_name(log.user),
            'action': log.action,
        }
        for log in logs
    ]


def _note_events(notes):
    return [
        {
            'kind': 'note',
            'id': f'note-{note.pk}',
            'at': _iso(note.created_at),
            'user': employee_name(note.created_by),
            'text': note.text,
            'note_id': note.pk,
            'application_id': note.application_id,
        }
        for note in notes
    ]


def _task_events(tasks):
    return [
        {
            'kind': 'task',
            'id': f'task-{task.pk}',
            'at': _iso(task.created_at),
            'user': employee_name(task.creator),
            'task_id': task.pk,
            'title': task.title,
            'description': task.description,
            'status': task.status,
            'deadline': _iso(task.deadline),
            'assignee': employee_name(task.assignee),
            'is_overdue': task.is_overdue,
            'application_id': task.application_id,
        }
        for task in tasks
    ]


def _call_events(calls):
    events = []
    for call in calls:
        recording = getattr(call, 'recording', None)
        events.append({
            'kind': 'call',
            'id': f'call-{call.pk}',
            'at': _iso(call.started_at),
            'user': employee_name(call.user),
            'call_id': call.pk,
            'direction': call.direction,
            'status': call.status,
            'talk_sec': call.talk_sec,
            'duration_sec': call.duration_sec,
            'client_phone': call.client_phone,
            'comment': call.comment,
            'recording': (
                {'id': recording.pk, 'status': recording.status, 'duration_sec': recording.duration_sec}
                if recording is not None else None
            ),
        })
    return events


def _meeting_events(meetings):
    return [
        {
            'kind': 'meeting',
            'id': f'meeting-{meeting.pk}',
            'at': _iso(meeting.created_at),
            'user': employee_name(meeting.creator),
            'meeting_id': meeting.pk,
            'status': meeting.status,
            'planned_date': _iso(meeting.planned_date),
            'executor': employee_name(meeting.executor),
            'comment': meeting.comment,
        }
        for meeting in meetings
    ]


def _sms_events(client_id):
    """SMS клиенту: отдельного права нет, их видит каждый, кому открыта карточка."""
    from apps.sms.models import SmsMessage

    messages = SmsMessage.objects.filter(client_id=client_id).select_related('created_by')[:FEED_LIMIT]
    return [
        {
            'kind': 'sms',
            'id': f'sms-{message.pk}',
            'at': _iso(message.created_at),
            'user': employee_name(message.created_by),
            'text': message.text,
            'phone': message.phone,
            'purpose': message.purpose,
            'status': message.status,
        }
        for message in messages
    ]


def _visible_tasks(user, queryset):
    if not _can_view(user, 'TASK'):
        return []
    return get_filtered_queryset(user, queryset, 'TASK').select_related('creator', 'assignee')[:FEED_LIMIT]


def _visible_calls(user, queryset):
    from apps.calls.models import Call  # noqa: F401 — модуль звонков подключается не везде

    if not _can_view(user, 'CALL'):
        return []
    return get_filtered_queryset(user, queryset, 'CALL').select_related('user', 'recording')[:FEED_LIMIT]


def _visible_meetings(user, queryset):
    if not _can_view(user, 'MEETING'):
        return []
    queryset = queryset.filter(is_deleted=False).select_related('creator', 'executor')
    return get_filtered_queryset(user, queryset, 'MEETING')[:FEED_LIMIT]


def _sorted(events):
    events.sort(key=lambda event: event['at'] or '', reverse=True)
    return {
        'results': events[:FEED_LIMIT],
        'truncated': len(events) > FEED_LIMIT,
    }


def application_feed(user, application):
    from apps.calls.models import Call
    from apps.tasks.models import Task

    events = []
    events += _log_events(
        ApplicationLog.objects.filter(application=application).select_related('user')[:FEED_LIMIT]
    )
    events += _note_events(
        Note.objects.filter(application=application).select_related('created_by')[:FEED_LIMIT]
    )
    events += _task_events(_visible_tasks(user, Task.objects.filter(application=application)))
    # Звонки — с клиентом заявки: звонок к заявке привязывают не всегда,
    # а говорил менеджер с тем же человеком
    events += _call_events(_visible_calls(user, Call.objects.filter(client_id=application.client_id)))
    events += _meeting_events(_visible_meetings(user, Meeting.objects.filter(application=application)))
    events += _sms_events(application.client_id)
    return _sorted(events)


def client_feed(user, client):
    from django.db.models import Q

    from apps.calls.models import Call
    from apps.tasks.models import Task

    events = []
    events += _log_events(ClientLog.objects.filter(client=client).select_related('user')[:FEED_LIMIT])
    events += _note_events(Note.objects.filter(client=client).select_related('created_by')[:FEED_LIMIT])
    events += _task_events(_visible_tasks(
        user, Task.objects.filter(Q(client=client) | Q(application__client=client)).distinct()
    ))
    events += _call_events(_visible_calls(user, Call.objects.filter(client=client)))
    events += _meeting_events(_visible_meetings(user, Meeting.objects.filter(client=client)))
    events += _sms_events(client.pk)
    return _sorted(events)


# --- Представления -----------------------------------------------------------


class _CardMixin:
    """Карточка, которую пользователь видит, иначе 404."""

    model = None
    resource = None

    def get_card(self, request, pk, include_deleted=False):
        queryset = self.model.objects.all()
        if self.model is Application:
            # Удалённую заявку можно открыть и восстановить — её ленту тоже
            # видно, а писать в неё нельзя
            if not include_deleted:
                queryset = queryset.filter(is_deleted=False)
            queryset = queryset.select_related('client')
        return get_object_or_404(get_filtered_queryset(request.user, queryset, self.resource), pk=pk)


class ApplicationFeedView(_CardMixin, APIView):
    """GET /api/applications/<id>/feed/ — лента заявки."""

    permission_classes = [IsAuthenticated]
    model = Application
    resource = 'APPLICATION'

    def get(self, request, pk):
        return Response(application_feed(request.user, self.get_card(request, pk, include_deleted=True)))


class ClientFeedView(_CardMixin, APIView):
    """GET /api/clients/<id>/feed/ — лента клиента."""

    permission_classes = [IsAuthenticated]
    model = Client
    resource = 'CLIENT'

    def get(self, request, pk):
        return Response(client_feed(request.user, self.get_card(request, pk)))


class NoteInputSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=5000, trim_whitespace=True)


class _NoteCreateMixin(_CardMixin):
    """
    Заметку оставляет тот, кто может менять карточку.

    Видеть карточку недостаточно: заметка остаётся в её истории, и право
    «только просмотр» превратилось бы в право писать в чужие заявки.
    """

    def post(self, request, pk):
        card = self.get_card(request, pk)
        if not can_user_perform_action(request.user, 'EDIT', self.resource, obj=card):
            raise PermissionDenied('Нет права изменять эту карточку.')
        payload = NoteInputSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        if isinstance(card, Application):
            note = Note.objects.create(
                company=card.company or card.client.company,
                client=card.client,
                application=card,
                text=payload.validated_data['text'],
                created_by=request.user,
            )
        else:
            note = Note.objects.create(
                company=card.company,
                client=card,
                text=payload.validated_data['text'],
                created_by=request.user,
            )
        return Response(_note_events([note])[0], status=status.HTTP_201_CREATED)


class ApplicationNoteView(_NoteCreateMixin, APIView):
    """POST /api/applications/<id>/notes/ — заметка в ленту заявки."""

    permission_classes = [IsAuthenticated]
    model = Application
    resource = 'APPLICATION'


class ClientNoteView(_NoteCreateMixin, APIView):
    """POST /api/clients/<id>/notes/ — заметка в ленту клиента."""

    permission_classes = [IsAuthenticated]
    model = Client
    resource = 'CLIENT'


class QuickApplicationSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=255, trim_whitespace=True)
    phone_number = serializers.CharField(max_length=32)
    source = serializers.ChoiceField(
        choices=Application.ApplicationSource.choices,
        default=Application.ApplicationSource.CALL,
    )

    def validate_phone_number(self, value):
        # Местный номер — девять цифр; короче — это опечатка, а не телефон
        if len(re.sub(r'\D', '', value or '')) < 9:
            raise serializers.ValidationError('Неверный номер телефона.')
        return normalize_phone(value)


class QuickApplicationView(APIView):
    """
    POST /api/applications/quick/ — «Быстрое добавление» на доске заявок.

    Имя и телефон: клиент находится по телефону или заводится, заявка
    создаётся в колонке «Новая». Правила те же, что у заявок с сайта и из
    рекламы (см. leads.register_lead): на одного человека одна карточка,
    повтор в пределах суток дополняет прежнюю заявку, а не плодит новую.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not can_user_perform_action(request.user, 'ADD', 'APPLICATION'):
            raise PermissionDenied('Нет права создавать заявки.')
        payload = QuickApplicationSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        company = company_for_new_record(request)
        if company is None:
            raise ValidationError({'detail': 'Не удалось определить компанию.'})
        existing = find_client_by_phone(company, data['phone_number'])
        if existing is None and not can_user_perform_action(request.user, 'ADD', 'CLIENT'):
            raise PermissionDenied('Клиента с таким телефоном нет, а права заводить клиентов нет.')
        if existing is not None and not get_filtered_queryset(
                request.user, Client.objects.filter(pk=existing.pk), 'CLIENT').exists():
            # Клиент есть, но чужой: показать его заявку пользователю нельзя,
            # а молча дописать в неё — значит потерять обращение
            raise ValidationError({
                'phone_number': 'Клиент с этим номером уже есть и ведётся другим менеджером.'
            })

        with transaction.atomic():
            result = register_lead(
                company=company,
                phone_number=data['phone_number'],
                source=data['source'],
                via='вручную с доски заявок',
                full_name=data['full_name'],
                choose_author=lambda _client: request.user,
                actor=request.user,
            )
        application = result.application
        return Response(
            {
                'id': application.pk,
                'client_id': result.client.pk,
                'client_created': result.client_created,
                'duplicate': result.duplicate,
            },
            status=status.HTTP_200_OK if result.duplicate else status.HTTP_201_CREATED,
        )
