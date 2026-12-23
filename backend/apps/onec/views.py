import pandas as pd
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common import excel_ready
from apps.deals.models import Deal
from apps.finances.models import Receipt
from permissions.backends import can_user_perform_action, get_filtered_queryset, get_user_max_scope
from permissions.permissions import PartnerAPIKeyPermission, PaymentPermission
from permissions.reference_scope import is_admin

from .client import OneCError, client_for
from .models import OneCConnection
from .serializers import OneCConnectionSerializer
from .services import assign_receipt, reconciliation

TYPE_NAMES = {
    'UNMATCHED': 'Оплата без сделки',
    'AMOUNT': 'Суммы не совпадают',
    'CURRENCY': 'Другая валюта',
    'ORGANIZATION': 'Организация не совпадает',
    'TRANSFER': 'Перенос не сходится',
    'REJECTED': '1С не приняла договор',
    'NOT_READY': 'Договор не готов к передаче',
}


class OneCConnectionViewSet(viewsets.ModelViewSet):
    """Подключение 1С. Права — как у ключей партнёров: это такой же доступ внешней системы."""

    serializer_class = OneCConnectionSerializer
    permission_classes = [IsAuthenticated, PartnerAPIKeyPermission]
    pagination_class = None

    def get_queryset(self):
        return get_filtered_queryset(
            self.request.user, OneCConnection.objects.select_related('company').order_by('company__name'),
            'PARTNER_API_KEY')

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, methods=['post'])
    def check(self, request, pk=None):
        """Проверить адрес, логин и пароль."""
        try:
            client_for(self.get_object()).ping()
        except OneCError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'ok': True})

    check.permission_action = 'EDIT'


def _company_id(request):
    """
    Компания сверки. Сверка показывает договоры всей компании, поэтому
    сотруднику, который видит только свои платежи, она недоступна.
    """
    if get_user_max_scope(request.user, 'PAYMENT') not in ('SYSTEM', 'COMPANY'):
        raise PermissionDenied('Сверка доступна тем, кто видит платежи всей компании.')
    own = getattr(getattr(request.user, 'profile', None), 'company_id', None)
    requested = request.query_params.get('company', '')
    if requested and is_admin(request.user):
        if not requested.isdecimal():
            raise ValidationError({'company': 'Ожидается число.'})
        return int(requested)
    if own is None and is_admin(request.user):
        return OneCConnection.objects.values_list('company_id', flat=True).first()
    return own


class ReconciliationView(APIView):
    """GET /api/onec/reconciliation/?export=excel — расхождения CRM и 1С."""

    permission_classes = [IsAuthenticated, PaymentPermission]

    def get(self, request):
        company_id = _company_id(request)
        connection = OneCConnection.objects.filter(company_id=company_id).first()
        if connection is None:
            return Response({'connected': False, 'results': []})
        rows = reconciliation(connection)
        if request.query_params.get('export') == 'excel':
            return self._excel(rows)
        return Response({
            'connected': True, 'is_active': connection.is_active,
            'payments_master': connection.payments_master,
            'last_sync_at': connection.last_sync_at, 'last_error': connection.last_error,
            'results': rows,
        })

    @staticmethod
    def _excel(rows):
        frame = pd.DataFrame([{
            'Что не так': TYPE_NAMES[row['type']], 'Договор': row['contract_number'], 'Клиент': row['client'],
            'Дата оплаты': row['date'],
            'В CRM': float(row['crm_amount']) if row['crm_amount'] else None,
            'В 1С': float(row['onec_amount']) if row['onec_amount'] else None,
            'Валюта': row['currency'], 'Пояснение': row['note'],
        } for row in rows], columns=['Что не так', 'Договор', 'Клиент', 'Дата оплаты', 'В CRM', 'В 1С',
                                     'Валюта', 'Пояснение'])
        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = (
            f'attachment; filename=sverka_1c_{timezone.localdate().isoformat()}.xlsx')
        excel_ready(frame).to_excel(response, index=False)
        return response


class AssignReceiptView(APIView):
    """POST /api/onec/receipts/<id>/assign/ {deal} — указать сделку для оплаты."""

    # Права проверяются в методе: это правка платежей, а не создание
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        receipt = get_object_or_404(
            Receipt.objects.select_related('deal'), pk=pk, company_id=_company_id(request), is_cancelled=False)
        deal_id = request.data.get('deal')
        if isinstance(deal_id, bool) or not str(deal_id).isdecimal():
            raise ValidationError({'deal': 'Укажите сделку.'})
        deal = get_object_or_404(Deal, pk=int(deal_id), company_id=receipt.company_id)
        if not can_user_perform_action(request.user, 'EDIT', 'PAYMENT', obj=deal):
            raise PermissionDenied('Нет права на правку платежей этой сделки.')
        if receipt.deal_id and not can_user_perform_action(request.user, 'EDIT', 'PAYMENT', obj=receipt.deal):
            raise PermissionDenied('Нет права на правку платежей прежней сделки.')
        result = assign_receipt(receipt, deal, request.user)
        return Response({'applied': not result.skipped, 'note': result.skipped})
