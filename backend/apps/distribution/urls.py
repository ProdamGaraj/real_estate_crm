"""Маршруты распределения заявок."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import DistributionGroupViewSet, DistributionSettingsView, MyShiftView

router = DefaultRouter()
router.register(r'distribution/groups', DistributionGroupViewSet, basename='distribution-group')

urlpatterns = [
    path('distribution/settings/', DistributionSettingsView.as_view(), name='distribution-settings'),
    path('distribution/me/', MyShiftView.as_view(), name='distribution-me'),
    path('', include(router.urls)),
]
