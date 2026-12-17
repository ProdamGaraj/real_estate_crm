import json
import logging

from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.common import employee_name
from permissions.backends import get_filtered_queryset
from permissions.permissions import PartnerAPIKeyPermission
from permissions.reference_scope import is_admin

from .graph import MetaGraphError
from .models import MetaLead, MetaLeadSource
from .serializers import MetaLeadSerializer, MetaLeadSourceSerializer, company_employees
from .services import (
    confirm_address, connect_page, process_now, signature_is_valid, store_notifications,
)

logger = logging.getLogger('apps.meta_leads')

RECENT_LEADS = 50


# Обычное представление, а не DRF: подпись считается по сырому телу запроса,
# а общий лимит анонимных запросов (100 в час) отбрасывал бы лиды в разгар рекламы
@csrf_exempt
@require_http_methods(['GET', 'POST'])
def meta_webhook(request, key):
    """Адрес, на который Meta присылает уведомления о лидах."""
    source = get_object_or_404(MetaLeadSource.objects.select_related('company'), webhook_key=key)
    if request.method == 'GET':
        return _confirm_address(request, source)

    try:
        valid = signature_is_valid(source, request.body, request.headers.get('X-Hub-Signature-256'))
    except ValueError:
        # Секрет не расшифровался: сменился SECRET_KEY сервера
        logger.error('Meta: не читается секрет подключения %s', source.pk)
        return HttpResponse(status=503)
    if not valid:
        logger.warning('Meta: неверная подпись уведомления, подключение %s', source.pk)
        return HttpResponseForbidden('Invalid signature', content_type='text/plain')

    try:
        payload = json.loads(request.body)
    except ValueError:
        return HttpResponse('Invalid JSON', status=400, content_type='text/plain')

    process_now(store_notifications(source, payload))
    return HttpResponse('EVENT_RECEIVED', content_type='text/plain')


def _confirm_address(request, source):
    """Meta проверяет, что адрес принадлежит тому, кто его указал."""
    token = request.GET.get('hub.verify_token', '')
    if request.GET.get('hub.mode') != 'subscribe' or not constant_time_compare(token, source.verify_token):
        return HttpResponseForbidden('Invalid verify token', content_type='text/plain')
    try:
        confirm_address(source)
    except ValueError:
        # Секрет не расшифровался: сменился SECRET_KEY сервера
        logger.error('Meta: не читается секрет подключения %s', source.pk)
        return HttpResponse(status=503)
    return HttpResponse(request.GET.get('hub.challenge', ''), content_type='text/plain')


class MetaLeadSourceViewSet(viewsets.ModelViewSet):
    """
    Подключения страниц Meta.

    Права те же, что у API-ключей партнёров: это такая же выдача доступа
    внешней системе, и ведут её те же люди.
    """

    serializer_class = MetaLeadSourceSerializer
    permission_classes = [IsAuthenticated, PartnerAPIKeyPermission]
    pagination_class = None

    def get_queryset(self):
        queryset = MetaLeadSource.objects.select_related('company').prefetch_related(
            'assignees',
        ).annotate(pending_leads=Count('leads', filter=Q(
            leads__status__in=(MetaLead.Status.PENDING, MetaLead.Status.FAILED))))
        return get_filtered_queryset(self.request.user, queryset, 'PARTNER_API_KEY')

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, methods=['post'])
    def connect(self, request, pk=None):
        """Проверить ключи и подписать страницу на уведомления."""
        source = self.get_object()
        try:
            connect_page(source)
        except (MetaGraphError, ValueError) as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(self.get_serializer(self.get_object()).data)

    # Подключение меняет существующую запись, а не заводит новую
    connect.permission_action = 'EDIT'

    @action(detail=True, methods=['get'])
    def leads(self, request, pk=None):
        """Последние лиды и что с ними стало."""
        rows = self.get_object().leads.select_related('application__created_by')[:RECENT_LEADS]
        return Response(MetaLeadSerializer(rows, many=True).data)

    @action(detail=False, methods=['get'])
    def employees(self, request):
        """Сотрудники, которым можно распределять лиды."""
        company_id = getattr(getattr(request.user, 'profile', None), 'company_id', None)
        if is_admin(request.user) and request.query_params.get('company', '').isdigit():
            company_id = int(request.query_params['company'])
        if company_id is None:
            return Response([])
        return Response([
            {'id': user.id, 'name': employee_name(user)} for user in company_employees(company_id)
        ])
