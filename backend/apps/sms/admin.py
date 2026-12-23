from django.contrib import admin

from .models import PaymentReminderSettings, SmsGateway, SmsMessage


@admin.register(SmsGateway)
class SmsGatewayAdmin(admin.ModelAdmin):
    list_display = ('company', 'provider', 'is_active', 'priority', 'last_sent_at', 'last_error')
    list_filter = ('provider', 'is_active')
    # Пароль и токен в админке не показываются: они зашифрованы и правятся из CRM
    exclude = ('password_encrypted', 'token_encrypted')
    readonly_fields = ('callback_url', 'last_check_at', 'last_check_info', 'last_sent_at', 'last_error')


@admin.register(SmsMessage)
class SmsMessageAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'company', 'phone', 'provider', 'status', 'purpose')
    list_filter = ('status', 'provider', 'purpose')
    search_fields = ('phone', 'provider_message_id')
    raw_id_fields = ('client', 'deal', 'gateway', 'created_by')


@admin.register(PaymentReminderSettings)
class PaymentReminderSettingsAdmin(admin.ModelAdmin):
    list_display = ('company', 'is_enabled', 'days_before', 'overdue_every_days', 'updated_at', 'updated_by')
    raw_id_fields = ('updated_by',)
