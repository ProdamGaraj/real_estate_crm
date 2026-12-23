# real_estate_crm/backend/apps/finances/urls.py

from django.urls import path
from .views import (
    PaymentTypeListView, BeneficiaryAccountListView, DealPaymentScheduleCreateView,
    PaymentTypeDetailView, BeneficiaryAccountDetailView, OrganizationDetailView, OrganizationListView,
    PaymentDetailView, PaymentMarkAsReturnedView,
    PaymentListView, PaymentTotalsView, FinanceSummaryView
)
from .calendar_views import CalendarPaymentsView, DebtListView, PaymentCalendarView
from .currency_views import (
    CurrencySettingsView, ExchangeRateDetailView, ExchangeRateListView, ExchangeRateRefreshView,
)

urlpatterns = [
    path('finances/payments/', PaymentListView.as_view(), name='payment-list'),
    # Итоги под отфильтрованным списком: те же фильтры, что и у списка
    path('finances/payments/totals/', PaymentTotalsView.as_view(), name='payment-totals'),
    path('finances/payment-types/', PaymentTypeListView.as_view(), name='payment-type-list'),
    path('finances/payment-types/<int:pk>/', PaymentTypeDetailView.as_view(), name='payment-type-detail'),
    path('finances/beneficiary-accounts/', BeneficiaryAccountListView.as_view(), name='beneficiary-account-list'),
    path('finances/beneficiary-accounts/<int:pk>/', BeneficiaryAccountDetailView.as_view(),
         name='beneficiary-account-detail'),
    path('finances/organizations/', OrganizationListView.as_view(), name='organization-list'),
    path('finances/organizations/<int:pk>/', OrganizationDetailView.as_view(), name='organization-detail'),
    path('finances/payments/<int:pk>/', PaymentDetailView.as_view(), name='payment-detail'),
    path('finances/payments/<int:pk>/mark-as-returned/', PaymentMarkAsReturnedView.as_view(), name='payment-mark-as-returned'),
    path('deals/<int:deal_pk>/payment-schedule/', DealPaymentScheduleCreateView.as_view(),
         name='deal-payment-schedule-create'),
    path('finances/summary/', FinanceSummaryView.as_view(), name='finance-summary'),
    # Вкладки бухгалтерии: календарь платежей по дням и должники
    path('finances/calendar/', PaymentCalendarView.as_view(), name='payment-calendar'),
    path('finances/calendar/payments/', CalendarPaymentsView.as_view(), name='payment-calendar-payments'),
    path('finances/debts/', DebtListView.as_view(), name='payment-debts'),
    path('finances/currency-settings/', CurrencySettingsView.as_view(), name='currency-settings'),
    path('finances/exchange-rates/', ExchangeRateListView.as_view(), name='exchange-rate-list'),
    path('finances/exchange-rates/refresh/', ExchangeRateRefreshView.as_view(), name='exchange-rate-refresh'),
    path('finances/exchange-rates/<int:pk>/', ExchangeRateDetailView.as_view(), name='exchange-rate-detail'),
]