"""Маршруты обмена с 1С."""

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import AssignReceiptView, OneCConnectionViewSet, ReconciliationView

router = DefaultRouter()
router.register(r'onec/connections', OneCConnectionViewSet, basename='onec-connection')

urlpatterns = [
    path('onec/reconciliation/', ReconciliationView.as_view(), name='onec-reconciliation'),
    path('onec/receipts/<int:pk>/assign/', AssignReceiptView.as_view(), name='onec-receipt-assign'),
    path('', include(router.urls)),
]
