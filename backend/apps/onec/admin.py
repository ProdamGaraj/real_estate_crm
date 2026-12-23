"""Обмен с 1С — только для разбора неполадок."""

from django.contrib import admin

from .models import OneCConnection, OneCDeal


class ReadOnlyAdmin(admin.ModelAdmin):
    """Правится через «Настройки»: там проверяются права и границы компании."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(OneCConnection)
class OneCConnectionAdmin(ReadOnlyAdmin):
    list_display = ('company', 'base_url', 'is_active', 'payments_master', 'last_sync_at')


@admin.register(OneCDeal)
class OneCDealAdmin(ReadOnlyAdmin):
    list_display = ('deal', 'sent_at', 'attempts', 'next_attempt_at', 'error')
