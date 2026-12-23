"""
API раздела «Звонки».

Звонки в систему не создаются из интерфейса: их приносит загрузчик из
облака поставщика. Руками заводится только разговор, которого в выгрузке
быть не может — с личного номера или из мессенджера.

Из интерфейса правятся два поля: результат и комментарий. Номер, время и
длительность пришли от оператора связи, и давать их переписывать нельзя —
иначе в спорной ситуации раздел ничего не доказывает.

Запись разговора не отдаётся вместе со списком. Ссылку на файл выдаёт
отдельное действие, и только тому, у кого есть право слушать: право
видеть звонки и право слушать разговоры выдаются независимо.
"""

import re

from django.db.models import Count, Q, Sum
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.filters import OrderingFilter
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from permissions.backends import get_filtered_queryset
from permissions.reference_scope import CompanyScopedReferenceMixin

from apps.table_export import ExcelExportMixin
from apps.people_filter import PeopleOptionsMixin
from apps.crm.phones import normalize_phone

from .exports import CALLS_EXPORT
from .filters import CallFilter
from .live import current_call
from .models import Call, CallRecording, CallResult, TrackingNumber
from .overview import company_for_pbx, pbx_overview
from .permissions import (
    CallPermission,
    CallRecordingPermission,
    CallSettingsPermission,
)
from .serializers import (
    CallDetailSerializer,
    CallListSerializer,
    CallManualSerializer,
    CallResultSerializer,
    CallWriteSerializer,
    TrackingNumberSerializer,
    recording_url,
)


class CallViewSet(PeopleOptionsMixin, ExcelExportMixin, viewsets.ModelViewSet):
    """
    Звонки колл-центра.

    ``GET  /api/calls/``                 список с фильтрами
    ``GET  /api/calls/{id}/``            карточка
    ``PATCH /api/calls/{id}/``           результат и комментарий
    ``GET  /api/calls/{id}/recording/``  ссылка на запись
    ``GET  /api/calls/stats/``           сводка за период
    ``GET  /api/calls/live/``            звонок, который идёт сейчас
    ``POST /api/calls/``                 звонок, заведённый вручную
    ``GET  /api/calls/?export=excel``    выгрузка с выбором столбцов и сводных листов
    """

    export_table = CALLS_EXPORT
    # ?people=options — кружки сотрудников (apps/people_filter.py)
    people_field = 'user'

    queryset = Call.objects.all()
    permission_classes = [IsAuthenticated, CallPermission, CallRecordingPermission]
    filter_backends = [DjangoFilterBackend, OrderingFilter]
    filterset_class = CallFilter
    ordering_fields = ['started_at', 'duration_sec', 'talk_sec']
    ordering = ['-started_at']

    def get_queryset(self):
        queryset = get_filtered_queryset(self.request.user, super().get_queryset(), 'CALL')
        # Без этого каждая строка списка тянет пять отдельных запросов:
        # сотрудник, клиент, результат, рабочий номер и запись. На тысяче
        # звонков раздел открывался бы минутами
        return queryset.select_related(
            'user', 'user__profile', 'client', 'result', 'tracking_number',
            'department', 'recording',
        )

    def get_serializer_class(self):
        if self.action in ('update', 'partial_update'):
            return CallWriteSerializer
        if self.action == 'create':
            return CallManualSerializer
        if self.action == 'retrieve':
            return CallDetailSerializer
        return CallListSerializer

    def perform_create(self, serializer):
        """
        Ручной звонок.

        Источник проставляется системой: ручная запись должна оставаться
        отличимой от подтверждённой оператором связи.
        """
        user = self.request.user
        profile = getattr(user, 'profile', None)
        serializer.save(
            source=Call.Source.MANUAL,
            provider='',
            external_id='',
            user=user,
            company=getattr(profile, 'company', None),
            department=getattr(profile, 'department', None),
        )

    def update(self, request, *args, **kwargs):
        """Ответ после правки — карточка целиком, а не три изменённых поля."""
        super().update(request, *args, **kwargs)
        instance = self.get_object()
        return Response(CallDetailSerializer(instance, context=self.get_serializer_context()).data)

    @action(detail=True, methods=['get'])
    def recording(self, request, pk=None):
        """
        Ссылка на файл записи.

        Ссылка подписана и живёт ограниченное время: прямой путь к файлу
        в каталоге ``calls/`` не работает. Поэтому отдаём не путь, а
        одноразовый по сути адрес, который клиент сразу передаёт плееру.
        """
        call = self.get_object()
        recording = getattr(call, 'recording', None)

        if recording is None:
            return Response(
                {'detail': 'Записи этого разговора нет.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        if recording.status == CallRecording.Status.EXPIRED:
            return Response(
                {'detail': 'Запись удалена на стороне поставщика и восстановлению не подлежит.',
                 'status': recording.status},
                status=status.HTTP_410_GONE,
            )

        url = recording_url(recording)
        if not url:
            return Response(
                {'detail': 'Запись ещё не загружена.', 'status': recording.status},
                status=status.HTTP_409_CONFLICT,
            )

        return Response({
            'url': url,
            'duration_sec': recording.duration_sec,
            'content_type': recording.content_type,
        })

    # Окно звонка спрашивает раз в несколько секунд весь рабочий день —
    # общий лимит запросов сотрудника оно расходовать не должно
    @action(detail=False, methods=['get'], throttle_classes=[], filter_backends=[])
    def live(self, request):
        """Звонок, который сейчас идёт у самого сотрудника (``live.py``)."""
        return Response(current_call(request.user))

    @action(detail=False, methods=['get'])
    def stats(self, request):
        """
        Сводка по текущей выборке.

        Считается по тем же фильтрам, что и список, одним запросом в базу:
        отдельные подсчёты по каждому показателю превращали открытие
        раздела в десяток запросов.
        """
        queryset = self.filter_queryset(self.get_queryset())
        answered = Q(status=Call.Status.ANSWERED)

        totals = queryset.aggregate(
            total=Count('id'),
            answered=Count('id', filter=answered),
            talk_sec=Sum('talk_sec'),
            incoming=Count('id', filter=Q(direction=Call.Direction.IN)),
            outgoing=Count('id', filter=Q(direction=Call.Direction.OUT)),
            with_recording=Count('id', filter=Q(recording__status=CallRecording.Status.READY)),
            without_result=Count('id', filter=Q(result__isnull=True)),
        )

        total = totals['total'] or 0
        answered_count = totals['answered'] or 0
        talk_sec = totals['talk_sec'] or 0

        return Response({
            **totals,
            'talk_sec': talk_sec,
            'missed': total - answered_count,
            # Средняя длительность считается по состоявшимся: недозвоны
            # с нулевой длительностью иначе занижают её вдвое
            'avg_talk_sec': round(talk_sec / answered_count) if answered_count else 0,
        })


class CallResultViewSet(CompanyScopedReferenceMixin, viewsets.ModelViewSet):
    """Справочник результатов звонка."""

    queryset = CallResult.objects.all().select_related('company', 'created_by')
    serializer_class = CallResultSerializer
    permission_classes = [IsAuthenticated, CallSettingsPermission]
    filter_backends = [DjangoFilterBackend, OrderingFilter]
    filterset_fields = ['is_active', 'is_success']
    ordering_fields = ['order', 'name']

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
        # Компанию проставляет CompanyScopedReferenceMixin

    def perform_destroy(self, instance):
        """
        Использованный результат не удаляем, а выключаем.

        Удаление обнулило бы итог у всех прошлых звонков, и отчёт за
        прошлый месяц изменился бы задним числом.
        """
        if instance.calls.exists():
            instance.is_active = False
            instance.save(update_fields=['is_active'])
            return
        instance.delete()


class TrackingNumberViewSet(CompanyScopedReferenceMixin, viewsets.ModelViewSet):
    """
    Рабочие номера компании и их владельцы.

    Через эту таблицу загрузчик понимает, чей звонок он разбирает.
    Переназначение номера — кадровое действие, поэтому правка доступна
    только тем, у кого есть права на настройки.
    """

    queryset = TrackingNumber.objects.all().select_related('company', 'user', 'user__profile')
    serializer_class = TrackingNumberSerializer
    permission_classes = [IsAuthenticated, CallSettingsPermission]
    filter_backends = [DjangoFilterBackend, OrderingFilter]
    filterset_fields = ['is_active', 'source', 'user']
    ordering_fields = ['number']

    def perform_destroy(self, instance):
        """
        Номер с историей звонков выключается, а не удаляется.

        Иначе прошлые разговоры потеряют привязку к линии, и станет
        невозможно объяснить, с какого аппарата звонили.
        """
        if instance.calls.exists():
            instance.is_active = False
            instance.save(update_fields=['is_active'])
            return
        instance.delete()

    @action(detail=False, methods=['get'], filter_backends=[])
    def pbx(self, request):
        """
        Подключена ли АТС и какие у неё внутренние номера.

        ``?company=`` — для системного администратора; остальные видят свою.
        """
        company = company_for_pbx(request)
        return Response(
            pbx_overview(company) if company
            else {'connections': [], 'extensions': [], 'employees': []})

    @action(detail=False, methods=['post'])
    def assign(self, request):
        """
        ``{"extension": "101", "user": 5}`` — закрепить внутренний номер.

        Пустой ``user`` снимает номер с сотрудника. Прошлые звонки остаются
        за тем, кто разговаривал. Новые — за новым владельцем.
        """
        company = company_for_pbx(request)
        if company is None:
            raise ValidationError({'company': 'Укажите компанию.'})
        extension = str(request.data.get('extension') or '').strip()
        if not re.fullmatch(r'\d{2,10}', extension):
            raise ValidationError({'extension': 'Внутренний номер — от 2 до 10 цифр.'})

        number = (
            TrackingNumber.objects
            .filter(company=company)
            .filter(Q(external_id=extension) | Q(number=normalize_phone(extension)))
            .order_by('-is_active', 'pk').first()
        ) or TrackingNumber(company=company, number=extension)
        serializer = TrackingNumberSerializer(
            number, data={'user': request.data.get('user')}, partial=True,
            context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data['user']
        if user is not None and getattr(getattr(user, 'profile', None), 'company_id', None) != company.pk:
            raise ValidationError({'user': 'Сотрудник работает в другой компании.'})

        number.user = user
        number.external_id = extension
        number.source = TrackingNumber.Source.PBX
        number.is_active = True
        number.save()
        return Response(TrackingNumberSerializer(number, context=self.get_serializer_context()).data)
