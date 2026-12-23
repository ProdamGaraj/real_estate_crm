"""Маршруты раздела «Учебник»."""

from django.urls import path

from .views import DocumentFileView, HandbookView, TutorialPrintView, TutorialView

urlpatterns = [
    path('handbook/', HandbookView.as_view(), name='handbook'),
    path('handbook/tutorials/<slug:tutorial>/<slug:language>/', TutorialView.as_view(), name='handbook-tutorial'),
    path('handbook/tutorials/<slug:tutorial>/<slug:language>/file/', TutorialPrintView.as_view(),
         name='handbook-tutorial-file'),
    path('handbook/documents/<slug:document>.<slug:extension>', DocumentFileView.as_view(), name='handbook-document'),
]
