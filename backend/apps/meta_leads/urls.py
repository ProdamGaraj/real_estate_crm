"""Маршруты подключения рекламы Meta."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import MetaLeadSourceViewSet, meta_webhook

router = DefaultRouter()
router.register(r'meta-lead-sources', MetaLeadSourceViewSet, basename='meta-lead-source')

urlpatterns = [
    # Внутри /api/public/: этот путь в nginx уже открыт для внешних систем
    path('public/meta/<uuid:key>/', meta_webhook, name='meta-lead-webhook'),
    path('', include(router.urls)),
]
