"""Подключения и входящие лиды Meta — только для разбора неполадок."""

from django.contrib import admin

from .models import MetaLead, MetaLeadSource


class ReadOnlyAdmin(admin.ModelAdmin):
    """Правится через «Настройки»: там проверяются права и границы компании."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(MetaLeadSource)
class MetaLeadSourceAdmin(ReadOnlyAdmin):
    list_display = ('name', 'company', 'page_id', 'page_name', 'is_active', 'last_lead_at')
    list_filter = ('is_active', 'company')
    exclude = ('verify_token',)


@admin.register(MetaLead)
class MetaLeadAdmin(ReadOnlyAdmin):
    list_display = ('leadgen_id', 'source', 'status', 'attempts', 'received_at', 'application')
    list_filter = ('status', 'source')
    search_fields = ('leadgen_id', 'form_id')
