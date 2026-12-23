from rest_framework import serializers

from apps.common import employee_name
from permissions.models import Company
from permissions.reference_scope import is_admin

from .models import PaymentReminderSettings, SmsGateway, SmsMessage
from .reminders import unknown_tokens


class SmsGatewaySerializer(serializers.ModelSerializer):
    """
    Подключение к провайдеру.

    Пароль принимается, но никогда не отдаётся. При правке пустой пароль
    означает «оставить прежний».
    """

    company = serializers.PrimaryKeyRelatedField(queryset=Company.objects.all(), required=False)
    company_name = serializers.CharField(source='company.name', read_only=True)
    provider_label = serializers.CharField(source='get_provider_display', read_only=True)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = SmsGateway
        fields = [
            'id', 'company', 'company_name', 'provider', 'provider_label', 'is_active', 'priority',
            'login', 'password', 'sender', 'api_url', 'callback_url',
            'last_check_at', 'last_check_info', 'last_sent_at', 'last_error', 'created_at',
        ]
        read_only_fields = [
            'priority', 'callback_url', 'last_check_at', 'last_check_info',
            'last_sent_at', 'last_error', 'created_at',
        ]
        # Повтор провайдера в компании проверяется в validate: там понятное сообщение
        validators = []

    def validate_login(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Обязательное поле.')
        return value

    def validate_sender(self, value):
        return value.strip()

    def validate_api_url(self, value):
        value = value.strip()
        if value and not value.startswith('https://'):
            raise serializers.ValidationError('Адрес должен начинаться с https://')
        return value

    def validate(self, attrs):
        password = (attrs.pop('password', '') or '').strip()
        if password:
            attrs['password'] = password
        elif self.instance is None:
            raise serializers.ValidationError({'password': 'Обязательное поле.'})

        company = self._company(attrs)
        provider = attrs.get('provider', getattr(self.instance, 'provider', None))
        if self.instance is not None and provider != self.instance.provider:
            raise serializers.ValidationError({'provider': 'Провайдера не меняют: добавьте новое подключение.'})
        if provider == SmsGateway.Provider.PLAYMOBILE and not attrs.get(
                'sender', getattr(self.instance, 'sender', '')):
            raise serializers.ValidationError({'sender': 'Для SMS Xabar отправитель указан в договоре.'})
        duplicate = SmsGateway.objects.filter(company=company, provider=provider)
        if self.instance is not None:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise serializers.ValidationError({'provider': 'Этот провайдер у компании уже подключён.'})
        return attrs

    def _company(self, attrs):
        """
        Компания подключения.

        Администратор компании подключает только свою, что бы ни пришло в
        запросе. После создания компания не меняется: за ней журнал SMS.
        """
        requested = attrs.pop('company', None)
        if self.instance is not None:
            return self.instance.company
        user = self.context['request'].user
        company = requested if is_admin(user) else getattr(user.profile, 'company', None)
        if company is None:
            raise serializers.ValidationError({'company': 'Укажите компанию.'})
        attrs['company'] = company
        return company

    def create(self, validated_data):
        password = validated_data.pop('password')
        gateway = SmsGateway(**validated_data)
        gateway.password = password
        # Новое подключение встаёт в конец очереди: основной остаётся основным
        last = SmsGateway.objects.filter(company=gateway.company).order_by('-priority').first()
        gateway.priority = last.priority + 1 if last else 0
        gateway.save()
        return gateway

    def update(self, instance, validated_data):
        password = validated_data.pop('password', None)
        if password:
            instance.password = password
        if password or validated_data.get('login', instance.login) != instance.login:
            # Токен выдан под прежние данные входа
            instance.token = ''
            instance.token_obtained_at = None
        return super().update(instance, validated_data)


class SmsMessageSerializer(serializers.ModelSerializer):
    provider_label = serializers.CharField(source='get_provider_display', read_only=True)
    created_by_name = serializers.SerializerMethodField()
    client_name = serializers.CharField(source='client.full_name', read_only=True, default=None)
    contract_number = serializers.CharField(source='deal.contract_number', read_only=True, default=None)

    class Meta:
        model = SmsMessage
        fields = [
            'id', 'phone', 'text', 'purpose', 'status', 'provider', 'provider_label',
            'provider_status', 'error', 'client', 'client_name', 'deal', 'contract_number',
            'created_by_name', 'created_at',
            'sent_at', 'delivered_at',
        ]

    def get_created_by_name(self, obj):
        return employee_name(obj.created_by) if obj.created_by else None


class PaymentReminderSettingsSerializer(serializers.ModelSerializer):
    days_before = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=90), max_length=5, required=False)
    text_before = serializers.CharField(max_length=600, allow_blank=True, required=False)
    text_overdue = serializers.CharField(max_length=600, allow_blank=True, required=False)

    class Meta:
        model = PaymentReminderSettings
        fields = [
            'is_enabled', 'days_before', 'overdue_every_days', 'overdue_limit_days',
            'send_from', 'send_until', 'text_before', 'text_overdue', 'updated_at',
        ]
        read_only_fields = ['updated_at']

    def validate_days_before(self, value):
        return sorted(set(value), reverse=True)

    def _text(self, value):
        unknown = unknown_tokens(value)
        if unknown:
            names = ', '.join('{%s}' % name for name in unknown)
            raise serializers.ValidationError(f'Неизвестная подстановка: {names}.')
        return value.strip()

    validate_text_before = _text
    validate_text_overdue = _text

    def validate(self, attrs):
        def value(name):
            return attrs.get(name, getattr(self.instance, name))

        if value('send_from') >= value('send_until'):
            raise serializers.ValidationError({'send_until': 'Конец отправки должен быть позже начала.'})
        if value('is_enabled'):
            if not value('days_before') and not value('overdue_every_days'):
                raise serializers.ValidationError({'days_before': 'Укажите, когда напоминать.'})
            if value('days_before') and not value('text_before'):
                raise serializers.ValidationError({'text_before': 'Напишите текст напоминания до срока.'})
            if value('overdue_every_days') and not value('text_overdue'):
                raise serializers.ValidationError({'text_overdue': 'Напишите текст напоминания о просрочке.'})
        return attrs


class TestSmsSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=32)
    text = serializers.CharField(max_length=1000)


class TemplateSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=600)
