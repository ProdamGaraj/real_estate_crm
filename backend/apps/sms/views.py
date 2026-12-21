import json
import logging

from django.db import transaction
from django.http import HttpResponse, HttpResponseNotFound
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from permissions.permissions import SettingsPermission
from permissions.reference_scope import is_admin

from .models import SmsGateway, SmsMessage
from .providers import SmsProviderError
from .serializers import SmsGatewaySerializer, SmsMessageSerializer, TestSmsSerializer
from .services import apply_delivery_report, check_gateway, send_sms

logger = logging.getLogger(__name__)

# Журнал в настройках — для проверки, а не для отчётов: последних сотни хватает
RECENT_MESSAGES = 100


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


class SmsMessageViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Последние SMS компании и чем они закончились."""

    serializer_class = SmsMessageSerializer
    permission_classes = [IsAuthenticated, SettingsPermission]
    pagination_class = None

    def get_queryset(self):
        queryset = scope_to_company(
            self.request.user, SmsMessage.objects.select_related('created_by'),
        )
        company = self.request.query_params.get('company', '')
        if company.isdigit():
            queryset = queryset.filter(company_id=int(company))
        return queryset[:RECENT_MESSAGES]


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
