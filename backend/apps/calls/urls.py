"""URL-маршруты раздела «Звонки»."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import CallResultViewSet, CallViewSet, TrackingNumberViewSet

router = DefaultRouter()
router.register(r'calls', CallViewSet, basename='call')
router.register(r'call-results', CallResultViewSet, basename='call-result')
router.register(r'tracking-numbers', TrackingNumberViewSet, basename='tracking-number')

urlpatterns = [
    path('', include(router.urls)),
]
