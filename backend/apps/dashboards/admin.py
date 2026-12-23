from django.contrib import admin

from .models import ConversionSettings, DashboardLayout, DashboardTemplate


@admin.register(DashboardTemplate)
class DashboardTemplateAdmin(admin.ModelAdmin):
    list_display = ('name', 'company', 'order', 'updated_at')
    filter_horizontal = ('roles',)


@admin.register(ConversionSettings)
class ConversionSettingsAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'updated_by', 'updated_at')
    raw_id_fields = ('updated_by',)


@admin.register(DashboardLayout)
class DashboardLayoutAdmin(admin.ModelAdmin):
    list_display = ('user', 'updated_at')
    raw_id_fields = ('user',)
