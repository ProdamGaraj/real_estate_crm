"""URL-маршруты раздела «Звонки»."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .pbx import PbxCallUploadView, PbxEventView, PbxHeartbeatView
from .views import CallResultViewSet, CallViewSet, TrackingNumberViewSet

router = DefaultRouter()
router.register(r'calls', CallViewSet, basename='call')
router.register(r'call-results', CallResultViewSet, basename='call-result')
router.register(r'tracking-numbers', TrackingNumberViewSet, basename='tracking-number')

urlpatterns = [
    # Приём от офисной АТС — до маршрутов роутера: иначе «pbx» разобрался
    # бы как идентификатор звонка в calls/{pk}/ и упёрся в вход по паролю
    path('calls/pbx/', PbxCallUploadView.as_view(), name='call-pbx-upload'),
    path('calls/pbx/events/', PbxEventView.as_view(), name='call-pbx-events'),
    path('calls/pbx/heartbeat/', PbxHeartbeatView.as_view(), name='call-pbx-heartbeat'),
    path('', include(router.urls)),
]
