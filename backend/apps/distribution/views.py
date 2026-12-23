"""
Настройки распределения («Настройки → Распределение») и кнопка «На смене».

Настройки ведут те же люди, что и статусы и источники заявок (право на
справочник статусов заявок). Кнопку смены видит и нажимает любой участник
очереди.
"""

from django.db import transaction
from django.db.models import Max, Prefetch
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from permissions.models import Company, Role
from permissions.permissions import ApplicationStatusPermission
from permissions.reference_scope import is_admin

from .models import DistributionGroup
from .serializers import GroupSerializer, SettingsSerializer, company_employees, people
from .services import is_on_shift, is_participant, set_shift, settings_for


def target_company(request):
    """Своя компания; системный администратор указывает любую параметром ``company``."""
    own = getattr(getattr(request.user, 'profile', None), 'company', None)
    if is_admin(request.user):
        value = request.query_params.get('company') or (request.data.get('company') if hasattr(request, 'data') else None)
        if value not in (None, ''):
            company = Company.objects.filter(pk=value).first()
            if company is None:
                raise ValidationError({'company': 'Компания не найдена.'})
            return company
    if own is None:
        raise ValidationError({'company': 'У профиля не указана компания.'})
    return own


class DistributionSettingsView(APIView):
    """GET/PATCH /api/distribution/settings/?company= — время на взятие и кому сообщать."""

    permission_classes = [IsAuthenticated, ApplicationStatusPermission]

    def get(self, request):
        return Response(SettingsSerializer(settings_for(target_company(request).pk)).data)

    def patch(self, request):
        serializer = SettingsSerializer(settings_for(target_company(request).pk), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class DistributionGroupViewSet(viewsets.ModelViewSet):
    """Группы компании в порядке проверки."""

    serializer_class = GroupSerializer
    permission_classes = [IsAuthenticated, ApplicationStatusPermission]
    pagination_class = None

    def get_queryset(self):
        queryset = DistributionGroup.objects.prefetch_related('lead_sources', 'projects', 'meta_sources')
        if self.action == 'list':
            return queryset.filter(company=target_company(self.request)).order_by('order', 'id')
        if is_admin(self.request.user):
            return queryset
        company_id = getattr(getattr(self.request.user, 'profile', None), 'company_id', None)
        return queryset.filter(company_id=company_id)

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if self.action == 'create':
            context['company'] = target_company(self.request)
        return context

    def perform_create(self, serializer):
        company = serializer.context['company']
        # Новая группа встаёт последней: группы выше по-прежнему проверяются первыми
        last = DistributionGroup.objects.filter(company=company).aggregate(top=Max('order'))['top']
        serializer.save(company=company, order=(last or 0) + 1)

    @action(detail=False, methods=['post'])
    def reorder(self, request):
        """Порядок проверки: ``ids`` — группы компании сверху вниз."""
        ids = request.data.get('ids')
        if not isinstance(ids, list):
            raise ValidationError({'ids': 'Ожидается список групп.'})
        company = target_company(request)
        groups = {group.pk: group for group in DistributionGroup.objects.filter(company=company)}
        if set(ids) != set(groups):
            raise ValidationError({'ids': 'Нужны все группы компании, каждая один раз.'})
        with transaction.atomic():
            for position, pk in enumerate(ids, start=1):
                DistributionGroup.objects.filter(pk=pk).update(order=position)
        return Response(GroupSerializer(self.get_queryset().filter(company=company), many=True).data)

    reorder.permission_action = 'EDIT'

    @action(detail=False, methods=['get'])
    def employees(self, request):
        """Сотрудники компании с ролями — чтобы добавлять в группу разом по роли."""
        users = list(company_employees(target_company(request).pk).prefetch_related(Prefetch(
            'profile__roles', queryset=Role.objects.filter(is_active=True).only('id', 'name').order_by('name'),
        )))
        rows = people(users)
        for row, user in zip(rows, users, strict=True):
            row['roles'] = [{'id': role.pk, 'name': role.name} for role in user.profile.roles.all()]
        return Response(rows)


class MyShiftView(APIView):
    """
    GET/POST /api/distribution/me/ — кнопка «На смене» в шапке.

    ``participant`` — есть ли сотрудник в группах очереди: кнопку видят только
    они. POST ``{"on_shift": true}`` — вышел на смену: сразу получает заявки,
    которые ждали.
    """

    permission_classes = [IsAuthenticated]

    def state(self, user):
        return {'participant': is_participant(user), 'on_shift': is_on_shift(user)}

    def get(self, request):
        return Response(self.state(request.user))

    def post(self, request):
        on = request.data.get('on_shift')
        if not isinstance(on, bool):
            raise ValidationError({'on_shift': 'Ожидается true или false.'})
        if on and not is_participant(request.user):
            return Response({'detail': 'Вы не входите ни в одну группу распределения заявок.'},
                            status=status.HTTP_400_BAD_REQUEST)
        set_shift(request.user, on)
        return Response(self.state(request.user))
