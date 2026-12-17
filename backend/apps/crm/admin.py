from django.contrib import admin
from .models import (
    Client, Application, ApplicationStatus, PreciseSource, 
    RejectionReason, Meeting, ClientPhoneNumber, ClientFile, LeadSource, LeadSourceTag, ClientAccessLog
)


@admin.register(ApplicationStatus)
class ApplicationStatusAdmin(admin.ModelAdmin):
    list_display = ['id', 'code', 'name', 'color', 'order', 'is_active', 'is_final']
    list_editable = ['order', 'is_active']
    search_fields = ['code', 'name']
    ordering = ['order']


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ['id', 'full_name', 'email', 'status', 'created_at']
    search_fields = ['full_name', 'email']


@admin.register(ClientAccessLog)
class ClientAccessLogAdmin(admin.ModelAdmin):
    """Журнал только читают: правка лишила бы его смысла."""
    list_display = ['created_at', 'user', 'client', 'section', 'ip_address']
    list_filter = ['section', 'created_at', 'user']
    search_fields = ['client__full_name', 'user__username', 'user__last_name', 'ip_address']
    list_select_related = ['user', 'client']
    date_hierarchy = 'created_at'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ['id', 'client', 'status', 'source', 'created_at', 'created_by']
    list_filter = ['status', 'source']
    search_fields = ['client__full_name']


class LeadSourceTagInline(admin.TabularInline):
    model = LeadSourceTag
    extra = 0


@admin.register(LeadSource)
class LeadSourceAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'source_type', 'company', 'is_active', 'order']
    list_filter = ['source_type', 'is_active', 'company']
    search_fields = ['name', 'tags__value']
    inlines = [LeadSourceTagInline]


@admin.register(RejectionReason)
class RejectionReasonAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'reason_type', 'is_active']
    list_filter = ['reason_type', 'is_active']


@admin.register(Meeting)
class MeetingAdmin(admin.ModelAdmin):
    list_display = ['id', 'client', 'status', 'planned_date', 'executor']
    list_filter = ['status']
