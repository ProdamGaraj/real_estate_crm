from django.contrib import admin

from .models import DashboardLayout, DashboardTemplate


@admin.register(DashboardTemplate)
class DashboardTemplateAdmin(admin.ModelAdmin):
    list_display = ('name', 'company', 'order', 'updated_at')
    filter_horizontal = ('roles',)


@admin.register(DashboardLayout)
class DashboardLayoutAdmin(admin.ModelAdmin):
    list_display = ('user', 'updated_at')
    raw_id_fields = ('user',)
