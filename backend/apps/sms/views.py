import json
import logging

from django.db import transaction
from django.http import HttpResponse, HttpResponseNotFound
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.distribution.views import target_company
from apps.table_export import ExcelExportMixin
from permissions.permissions import SettingsPermission
from permissions.reference_scope import is_admin

from .exports import SMS_EXPORT
from .filters import SmsMessageFilter
from .models import SmsGateway, SmsMessage
from .providers import SmsProviderError, provider_for
from .reminders import preview, sample, settings_for
from .serializers import (
    PaymentReminderSettingsSerializer, SmsGatewaySerializer, SmsMessageSerializer, TemplateSerializer,
    TestSmsSerializer,
)
from .services import active_gateways, apply_delivery_report, check_gateway, send_sms

logger = logging.getLogger(__name__)


def scope_to_company(user, queryset):
    """Системный администратор видит все компании, остальные — только свою."""
    if is_admin(user):
        return queryset
    company_id = getattr(getattr(user, 'profile', None), 'company_id', None)
    return queryset.filter(company_id=company_id) if company_id else queryset.none()


class SmsGatewayViewSet(viewsets.ModelViewSet):
    """
    Подключения к SMS-провайдерам.

    Это настройка компании, поэтому права — на ресурс «Настройки».
    """

    serializer_class = SmsGatewaySerializer
    permission_classes = [IsAuthenticated, SettingsPermission]
    pagination_class = None

    def get_queryset(self):
        queryset = SmsGateway.objects.select_related('company')
        return scope_to_company(self.request.user, queryset)

    def _remember_callback(self, gateway):
        """Адрес отчётов берём из запроса: под этим адресом CRM видят снаружи."""
        url = self.request.build_absolute_uri(reverse('sms-delivery-report', args=[gateway.callback_key]))
        if gateway.callback_url != url:
            gateway.callback_url = url
            gateway.save(update_fields=['callback_url'])

    def perform_create(self, serializer):
        self._remember_callback(serializer.save(created_by=self.request.user))

    def perform_update(self, serializer):
        self._remember_callback(serializer.save())

    @action(detail=True, methods=['post'])
    def check(self, request, pk=None):
        """Проверить вход у провайдера. SMS не отправляет."""
        gateway = self.get_object()
        try:
            check_gateway(gateway)
        except SmsProviderError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(gateway).data)

    check.permission_action = 'EDIT'

    @action(detail=True, methods=['post'])
    def test(self, request, pk=None):
        """Отправить пробное SMS только через это подключение."""
        gateway = self.get_object()
        data = TestSmsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        self._remember_callback(gateway)
        try:
            message = send_sms(
                gateway.company, data.validated_data['phone'], data.validated_data['text'],
                user=request.user, purpose=SmsMessage.Purpose.TEST, gateway=gateway,
            )
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(SmsMessageSerializer(message).data)

    test.permission_action = 'EDIT'

    @action(detail=True, methods=['post'])
    def primary(self, request, pk=None):
        """Сделать подключение основным; остальные становятся запасными в прежнем порядке."""
        gateway = self.get_object()
        with transaction.atomic():
            others = SmsGateway.objects.filter(company=gateway.company).exclude(pk=gateway.pk)
            for index, other in enumerate(others.order_by('priority', 'id'), start=1):
                if other.priority != index:
                    other.priority = index
                    other.save(update_fields=['priority'])
            gateway.priority = 0
            gateway.save(update_fields=['priority'])
        return Response(self.get_serializer(gateway).data)

    primary.permission_action = 'EDIT'

    @action(detail=True, methods=['get', 'post'])
    def templates(self, request, pk=None):
        """Тексты на модерации у провайдера; POST отдаёт новый (есть только у Eskiz)."""
        gateway = self.get_object()
        provider = provider_for(gateway)
        if not hasattr(provider, 'templates'):
            return Response({'detail': 'Этот провайдер не принимает тексты на модерацию через API.'},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            if request.method == 'POST':
                data = TemplateSerializer(data=request.data)
                data.is_valid(raise_exception=True)
                provider.submit_template(sample(data.validated_data['text'], gateway.company))
            return Response(provider.templates())
        except SmsProviderError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    # Список открывает кабинет провайдера, а не данные CRM: как и проверка входа
    templates.permission_action = 'EDIT'


class PaymentReminderSettingsView(APIView):
    """GET/PATCH /api/sms-reminders/?company= — правила напоминаний о платежах."""

    permission_classes = [IsAuthenticated, SettingsPermission]

    def _response(self, rules):
        return Response({
            **PaymentReminderSettingsSerializer(rules).data,
            # Без провайдера напоминания не уйдут — окно предупредит
            'has_gateway': active_gateways(rules.company).exists(),
        })

    def get(self, request):
        return self._response(settings_for(target_company(request).pk))

    def patch(self, request):
        rules = settings_for(target_company(request).pk)
        serializer = PaymentReminderSettingsSerializer(rules, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return self._response(serializer.save(updated_by=request.user))


class PaymentReminderPreviewView(APIView):
    """
    POST /api/sms-reminders/preview/?company= — что ушло бы сегодня.

    В теле — правила из окна настроек, ещё не сохранённые. Ничего не
    отправляет и не меняет, поэтому хватает права на просмотр.
    """

    permission_classes = [IsAuthenticated, SettingsPermission]
    action = 'post'

    def post(self, request):
        rules = settings_for(target_company(request).pk)
        serializer = PaymentReminderSettingsSerializer(rules, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for name, value in serializer.validated_data.items():
            setattr(rules, name, value)
        return Response(preview(rules))

    post.permission_action = 'VIEW'


class SmsMessageViewSet(ExcelExportMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    """Журнал SMS компании: что, кому ушло и чем закончилось."""

    export_table = SMS_EXPORT
    filter_backends = [DjangoFilterBackend]
    filterset_class = SmsMessageFilter

    serializer_class = SmsMessageSerializer
    permission_classes = [IsAuthenticated, SettingsPermission]

    def get_queryset(self):
        return scope_to_company(
            self.request.user, SmsMessage.objects.select_related('created_by', 'client', 'deal'),
        )


def _report_payload(request):
    """Отчёт может прийти формой, JSON или параметрами адреса."""
    if request.method == 'GET':
        return request.GET.dict()
    if request.content_type == 'application/json':
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}
    return request.POST.dict()


@csrf_exempt
@require_http_methods(['GET', 'POST'])
def delivery_report(request, key):
    """
    Отчёт провайдера о доставке.

    Входа здесь нет: провайдер знает только адрес. Ключ в адресе выдаётся
    каждому подключению свой и меняет состояние лишь его собственных SMS.
    """
    gateway = SmsGateway.objects.filter(callback_key=key).first()
    if gateway is None:
        return HttpResponseNotFound()
    try:
        apply_delivery_report(gateway, _report_payload(request))
    except Exception:
        # Ответ с ошибкой провайдер повторял бы без конца, а чинить разбор
        # всё равно нам: причина остаётся в журнале сервера
        logger.exception('Не удалось разобрать отчёт о доставке SMS для %s', gateway)
    return HttpResponse('OK')
