from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import serializers

from apps.common import employee_name
from permissions.models import Company
from permissions.reference_scope import is_admin

from .models import MetaLead, MetaLeadSource

User = get_user_model()


def company_employees(company_id):
    """Действующие сотрудники компании — из них выбирают получателей лидов."""
    return User.objects.filter(
        is_active=True, profile__is_active=True, profile__is_deleted=False,
        profile__company_id=company_id,
    ).order_by('first_name', 'last_name', 'username')


class MetaLeadSourceSerializer(serializers.ModelSerializer):
    """
    Подключение страницы.

    Секрет приложения и токен принимаются, но никогда не отдаются: их
    знание позволяет читать лиды и подделывать уведомления. При правке
    пустое значение означает «оставить прежнее».
    """

    company = serializers.PrimaryKeyRelatedField(queryset=Company.objects.all(), required=False)
    company_name = serializers.CharField(source='company.name', read_only=True)
    app_secret = serializers.CharField(write_only=True, required=False, allow_blank=True)
    access_token = serializers.CharField(write_only=True, required=False, allow_blank=True)
    assignees = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), many=True, required=False)
    assignees_data = serializers.SerializerMethodField()
    callback_url = serializers.SerializerMethodField()
    pending_leads = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = MetaLeadSource
        fields = [
            'id', 'name', 'company', 'company_name', 'page_id', 'page_name',
            'app_secret', 'access_token', 'assignees', 'assignees_data', 'is_active',
            'callback_url', 'verify_token', 'verified_at', 'subscribed_at',
            'last_event_at', 'last_lead_at', 'last_error', 'pending_leads', 'created_at',
        ]
        read_only_fields = [
            'page_name', 'verify_token', 'verified_at', 'subscribed_at',
            'last_event_at', 'last_lead_at', 'last_error', 'created_at',
        ]

    def get_assignees_data(self, obj):
        return [{'id': user.id, 'name': employee_name(user)} for user in obj.assignees.all()]

    def get_callback_url(self, obj):
        path = reverse('meta-lead-webhook', args=[obj.webhook_key])
        request = self.context.get('request')
        return request.build_absolute_uri(path) if request else path

    def validate_page_id(self, value):
        value = value.strip()
        if not (value.isascii() and value.isdigit()):
            raise serializers.ValidationError('ID страницы состоит только из цифр.')
        return value

    def validate(self, attrs):
        for name in ('app_secret', 'access_token'):
            value = (attrs.pop(name, '') or '').strip()
            if value and not value.isascii():
                raise serializers.ValidationError({name: 'Недопустимые символы: скопируйте значение заново.'})
            if value:
                attrs[name] = value
            elif self.instance is None:
                raise serializers.ValidationError({name: 'Обязательное поле.'})

        company = self._company(attrs)
        if 'assignees' in attrs:
            allowed = set(company_employees(company.pk).values_list('id', flat=True))
            if any(user.pk not in allowed for user in attrs['assignees']):
                raise serializers.ValidationError(
                    {'assignees': 'Можно выбрать только действующих сотрудников этой компании.'})
        return attrs

    def _company(self, attrs):
        """
        Компания подключения.

        Администратор компании подключает страницу только к своей, что бы ни
        пришло в запросе. После создания компания не меняется: за ней уже
        закреплены принятые лиды.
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
        assignees = validated_data.pop('assignees', [])
        source = MetaLeadSource(**validated_data)
        source.save()
        source.assignees.set(assignees)
        return source

    def update(self, instance, validated_data):
        if any(name in validated_data for name in ('app_secret', 'access_token')) or (
            validated_data.get('page_id', instance.page_id) != instance.page_id
        ):
            # Прежнее подключение относилось к старым ключам
            instance.page_token_encrypted = ''
            instance.subscribed_at = None
        return super().update(instance, validated_data)


class MetaLeadSerializer(serializers.ModelSerializer):
    assignee = serializers.SerializerMethodField()

    class Meta:
        model = MetaLead
        fields = ['id', 'leadgen_id', 'status', 'attempts', 'error', 'application',
                  'assignee', 'received_at', 'processed_at']

    def get_assignee(self, obj):
        return employee_name(obj.application.created_by) if obj.application else None
