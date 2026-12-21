from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import SmsGatewayViewSet, SmsMessageViewSet, delivery_report

router = DefaultRouter()
router.register(r'sms-gateways', SmsGatewayViewSet, basename='sms-gateway')
router.register(r'sms-messages', SmsMessageViewSet, basename='sms-message')

urlpatterns = [
    # Отчёты о доставке от провайдера: без входа, по ключу подключения
    path('public/sms/<uuid:key>/', delivery_report, name='sms-delivery-report'),
    path('', include(router.urls)),
]
