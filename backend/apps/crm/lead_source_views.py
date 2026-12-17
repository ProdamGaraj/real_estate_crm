"""Справочник источников обращений и меток, по которым они узнаются."""

from django.db import transaction
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from permissions.permissions import ApplicationStatusPermission
from permissions.reference_scope import CompanyScopedReferenceMixin, is_admin

from .attribution import apply_tag, unknown_labels
from .models import LeadSource, LeadSourceTag
from .serializers import LeadSourceSerializer, LeadSourceTagSerializer


class ReferencePermissionMixin:
    """
    Список источников нужен каждому, кто заводит заявку, а ведут его те же
    люди, что и статусы заявок, — отдельного права для этого не заводим.
    """

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated()]
        return [IsAuthenticated(), ApplicationStatusPermission()]


class LeadSourceListCreateView(ReferencePermissionMixin, CompanyScopedReferenceMixin,
                               generics.ListCreateAPIView):
    queryset = LeadSource.objects.prefetch_related('tags')
    serializer_class = LeadSourceSerializer
    pagination_class = None

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.query_params.get('is_active') == 'true':
            queryset = queryset.filter(is_active=True)
        return queryset

    @transaction.atomic
    def perform_create(self, serializer):
        super().perform_create(serializer)
        for tag in serializer.instance.tags.all():
            apply_tag(tag)


class LeadSourceDetailView(ReferencePermissionMixin, CompanyScopedReferenceMixin,
                           generics.RetrieveUpdateDestroyAPIView):
    queryset = LeadSource.objects.prefetch_related('tags')
    serializer_class = LeadSourceSerializer

    def perform_destroy(self, instance):
        self._ensure_editable(instance)
        used = instance.applications.count()
        if used:
            raise ValidationError({
                'detail': f'Источник указан в заявках ({used}). Отключите его: он исчезнет '
                          'из выбора, а история заявок сохранится.'})
        super().perform_destroy(instance)


class LeadSourceTagCreateView(ReferencePermissionMixin, generics.CreateAPIView):
    """Привязывает метку к источнику и сразу разбирает с ней принятые заявки."""

    queryset = LeadSourceTag.objects.all()
    serializer_class = LeadSourceTagSerializer

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tag = serializer.save()
        return Response({**serializer.data, 'applied': apply_tag(tag)}, status=201)


class LeadSourceTagDeleteView(ReferencePermissionMixin, CompanyScopedReferenceMixin,
                              generics.DestroyAPIView):
    queryset = LeadSourceTag.objects.all()
    serializer_class = LeadSourceTagSerializer


class UnknownLabelsView(APIView):
    """Метки из заявок, которых нет в справочнике: их осталось привязать."""

    permission_classes = [IsAuthenticated, ApplicationStatusPermission]

    def get(self, request):
        if is_admin(request.user):
            return Response(unknown_labels(None))
        company = getattr(request.user.profile, 'company', None)
        return Response(unknown_labels(company) if company else [])

