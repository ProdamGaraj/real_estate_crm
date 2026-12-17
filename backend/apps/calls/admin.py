"""
Звонки в админке.

Нужна не для работы, а для разбора полётов: посмотреть, почему запись не
скачалась, и в каком состоянии остановился загрузчик. Сам звонок здесь
только для чтения — правится он через API, где есть проверка прав.
"""

from django.contrib import admin

from .models import Call, CallRecording, CallResult, CallSyncState, TrackingNumber


@admin.register(CallResult)
class CallResultAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'company', 'is_success', 'is_active', 'order')
    list_filter = ('is_active', 'is_success', 'company')
    search_fields = ('name', 'code')


@admin.register(TrackingNumber)
class TrackingNumberAdmin(admin.ModelAdmin):
    list_display = ('number', 'label', 'user', 'company', 'source', 'is_active')
    list_filter = ('is_active', 'source', 'company')
    search_fields = ('number', 'label', 'external_id')
    autocomplete_fields = ('user',)


class CallRecordingInline(admin.StackedInline):
    model = CallRecording
    extra = 0
    readonly_fields = ('size_bytes', 'downloaded_at', 'attempts', 'error')


@admin.register(Call)
class CallAdmin(admin.ModelAdmin):
    list_display = (
        'started_at', 'direction', 'status', 'client_phone',
        'user', 'talk_sec', 'result', 'source',
    )
    list_filter = ('direction', 'status', 'source', 'company')
    search_fields = ('client_phone', 'company_phone', 'external_id')
    date_hierarchy = 'started_at'
    inlines = [CallRecordingInline]
    # Содержимое звонка — свидетельство: правятся только итог и комментарий
    readonly_fields = (
        'provider', 'external_id', 'source', 'direction', 'status',
        'client_phone', 'company_phone', 'started_at', 'answered_at',
        'ended_at', 'duration_sec', 'talk_sec', 'created_at', 'updated_at',
    )

    def has_add_permission(self, request):
        return False


@admin.register(CallSyncState)
class CallSyncStateAdmin(admin.ModelAdmin):
    list_display = ('provider', 'account', 'last_external_id', 'last_run_at')
    readonly_fields = ('last_run_at',)
