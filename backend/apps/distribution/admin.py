from django.contrib import admin

from .models import DistributionGroup, DistributionSettings, QueueEntry, Shift


@admin.register(DistributionGroup)
class DistributionGroupAdmin(admin.ModelAdmin):
    list_display = ('name', 'company', 'order', 'is_active')
    list_filter = ('company', 'is_active')
    filter_horizontal = ('participants',)


@admin.register(DistributionSettings)
class DistributionSettingsAdmin(admin.ModelAdmin):
    list_display = ('company', 'take_minutes')


@admin.register(QueueEntry)
class QueueEntryAdmin(admin.ModelAdmin):
    list_display = ('application', 'group', 'state', 'assignee', 'deadline')
    list_filter = ('state',)
    raw_id_fields = ('application', 'task')


@admin.register(Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ('user', 'date', 'started_at')
