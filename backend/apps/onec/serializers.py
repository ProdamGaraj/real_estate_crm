from rest_framework import serializers

from permissions.models import Company
from permissions.reference_scope import is_admin

from .models import OneCConnection


class OneCConnectionSerializer(serializers.ModelSerializer):
    """Пароль принимается, но не отдаётся; пустой при правке — оставить прежний."""

    company = serializers.PrimaryKeyRelatedField(queryset=Company.objects.all(), required=False)
    company_name = serializers.CharField(source='company.name', read_only=True)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = OneCConnection
        fields = ['id', 'company', 'company_name', 'base_url', 'login', 'password', 'is_active',
                  'payments_master', 'send_terminated', 'last_sync_at', 'last_payments_at', 'last_error']
        read_only_fields = ['last_sync_at', 'last_payments_at', 'last_error']

    def validate_base_url(self, value):
        if not value.lower().startswith('https://') or '@' in value or '?' in value:
            raise serializers.ValidationError('Адрес начинается с https:// и не содержит логина и параметров.')
        return value

    def validate(self, attrs):
        password = attrs.pop('password', '')
        requested = attrs.pop('company', None)
        if self.instance is None:
            if not password:
                raise serializers.ValidationError({'password': 'Обязательное поле.'})
            user = self.context['request'].user
            company = requested if is_admin(user) and requested else getattr(user.profile, 'company', None)
            if company is None:
                raise serializers.ValidationError({'company': 'Укажите компанию.'})
            if OneCConnection.objects.filter(company=company).exists():
                raise serializers.ValidationError({'company': 'У этой компании уже есть подключение 1С.'})
            attrs['company'] = company
        elif not password and attrs.get('base_url', self.instance.base_url) != self.instance.base_url:
            # Иначе, сменив адрес, можно было бы получить сохранённый пароль
            raise serializers.ValidationError({'password': 'При смене адреса введите пароль заново.'})
        if password:
            attrs['password'] = password
        return attrs

    def create(self, validated_data):
        connection = OneCConnection(**validated_data)
        connection.save()
        return connection

    def update(self, instance, validated_data):
        if validated_data.get('base_url', instance.base_url) != instance.base_url:
            # Метка относилась к прежней базе
            instance.payments_cursor = ''
        return super().update(instance, validated_data)
