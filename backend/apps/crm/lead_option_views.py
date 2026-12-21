"""Варианты полей-меню заявки и передача заявок между менеджерами."""

from rest_framework import generics
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common import employee_name
from permissions.backends import can_user_perform_action, get_filtered_queryset
from permissions.reference_scope import CompanyScopedReferenceMixin

from .lead_source_views import ReferencePermissionMixin
from .models import Application, LeadOption
from .serializers import LeadOptionSerializer
from .transfer import assignees, transfer_many


class LeadOptionListCreateView(ReferencePermissionMixin, CompanyScopedReferenceMixin, generics.ListCreateAPIView):
    """
    ``GET /api/lead-options/`` — варианты всех полей, вместе с отключёнными:
    они ещё стоят в старых заявках, и карточке нужно их название.
    """
    queryset = LeadOption.objects.all()
    serializer_class = LeadOptionSerializer
    pagination_class = None


class LeadOptionDetailView(ReferencePermissionMixin, CompanyScopedReferenceMixin,
                           generics.RetrieveUpdateDestroyAPIView):
    queryset = LeadOption.objects.all()
    serializer_class = LeadOptionSerializer

    def perform_destroy(self, instance):
        self._ensure_editable(instance)
        used = Application.objects.filter(**{instance.field: instance}).count()
        if used:
            raise ValidationError({
                'detail': f'Вариант указан в заявках ({used}). Отключите его: он исчезнет '
                          'из выбора, а в заявках останется.'})
        super().perform_destroy(instance)


class AssigneesView(APIView):
    """
    ``GET /api/applications/assignees/`` — кому можно передать заявку.

    Отдельно от списка пользователей: право на раздел «Пользователи»
    менеджеру не нужно, чтобы отдать заявку коллеге. ``?application=`` —
    сотрудники компании этой заявки (системному администратору своя
    компания ничего не говорит).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not can_user_perform_action(request.user, 'ASSIGN', 'APPLICATION'):
            raise PermissionDenied('Нет права передавать заявки.')
        company_id = getattr(getattr(request.user, 'profile', None), 'company_id', None)
        application_id = request.query_params.get('application', '')
        if application_id.isdigit():
            visible = get_filtered_queryset(request.user, Application.objects.all(), 'APPLICATION')
            company_id = visible.filter(pk=application_id).values_list('company_id', flat=True).first() or company_id
        return Response([
            {'id': user.pk, 'name': employee_name(user)} for user in assignees(company_id)
        ])


class ApplicationTransferView(APIView):
    """
    ``POST /api/applications/transfer/ {"ids": [1, 2], "user": 5}``

    Передаёт заявки менеджеру вместе с их открытыми задачами и встречами.
    Заявки, на которые нет права, пропускаются и возвращаются в ``denied``.
    """
    permission_classes = [IsAuthenticated]
    MAX_IDS = 1000

    def post(self, request):
        if not can_user_perform_action(request.user, 'ASSIGN', 'APPLICATION'):
            raise PermissionDenied('Нет права передавать заявки.')
        ids, user_id = request.data.get('ids'), request.data.get('user')
        if not isinstance(ids, list) or not ids or not all(isinstance(pk, int) for pk in ids):
            raise ValidationError({'ids': 'Укажите заявки.'})
        if len(ids) > self.MAX_IDS:
            raise ValidationError({'ids': f'Не больше {self.MAX_IDS} заявок за раз.'})
        if not isinstance(user_id, int):
            raise ValidationError({'user': 'Укажите сотрудника.'})

        visible = get_filtered_queryset(
            request.user, Application.objects.filter(is_deleted=False, pk__in=ids), 'APPLICATION')
        moved, denied = transfer_many(
            Application.objects.filter(pk__in=visible.order_by().values('pk')), user_id, user=request.user)
        if not moved and denied:
            raise ValidationError({'detail': 'Передать эти заявки выбранному сотруднику нельзя.'})
        return Response({'moved': moved, 'denied': denied})
