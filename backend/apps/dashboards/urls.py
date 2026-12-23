from django.urls import path

from .views import (
    CatalogView, ConversionItemsView, ConversionReportView, ConversionSettingsView, LayoutView, PresetBoardView,
    ReportCatalogView, ReportTableView, TemplateDetailView, TemplateListView, WidgetDataView,
)

urlpatterns = [
    path('dashboard/catalog/', CatalogView.as_view(), name='dashboard-catalog'),
    path('dashboard/layout/', LayoutView.as_view(), name='dashboard-layout'),
    path('dashboard/presets/<str:key>/', PresetBoardView.as_view(), name='dashboard-preset'),
    path('dashboard/widget/', WidgetDataView.as_view(), name='dashboard-widget'),
    path('dashboard/templates/', TemplateListView.as_view(), name='dashboard-templates'),
    path('dashboard/templates/<int:pk>/', TemplateDetailView.as_view(), name='dashboard-template'),
    # Отчёты на данных дашборда (раздел «Отчёты»)
    path('reports/catalog/', ReportCatalogView.as_view(), name='report-catalog'),
    path('reports/table/', ReportTableView.as_view(), name='report-table'),
    path('reports/conversion/', ConversionReportView.as_view(), name='report-conversion'),
    path('reports/conversion/items/', ConversionItemsView.as_view(), name='report-conversion-items'),
    path('reports/conversion/settings/', ConversionSettingsView.as_view(), name='report-conversion-settings'),
]
