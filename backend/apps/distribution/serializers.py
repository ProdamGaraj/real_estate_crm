from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.common import employee_name
from apps.crm.models import LeadSource, LeadSourceType
from apps.meta_leads.models import MetaLeadSource
from apps.realty.models import Project

from .models import DistributionGroup, DistributionSettings, QueueEntry
from .services import active_users, on_shift_ids

User = get_user_model()


def company_employees(company_id):
    """Действующие сотрудники компании — из них набирают группы."""
    return active_users().filter(profile__company_id=company_id).order_by('first_name', 'last_name', 'username')


def people(users):
    """Сотрудники для экрана: имя и на смене ли сейчас."""
    users = list(users)
    on_shift = on_shift_ids(user.pk for user in users)
    return [{'id': user.pk, 'name': employee_name(user), 'on_shift': user.pk in on_shift} for user in users]


class SettingsSerializer(serializers.ModelSerializer):
    notify = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), many=True, required=False)
    notify_data = serializers.SerializerMethodField()

    class Meta:
        model = DistributionSettings
        fields = ['take_minutes', 'notify', 'notify_data']

    def get_notify_data(self, obj):
        return people(obj.notify.order_by('first_name', 'last_name'))

    def validate_notify(self, value):
        allowed = set(company_employees(self.instance.company_id).values_list('pk', flat=True))
        if any(user.pk not in allowed for user in value):
            raise serializers.ValidationError('Можно выбрать только действующих сотрудников этой компании.')
        return value


class GroupSerializer(serializers.ModelSerializer):
    participants = serializers.PrimaryKeyRelatedField(queryset=User.objects.all(), many=True, required=False)
    participants_data = serializers.SerializerMethodField()
    source_types = serializers.ListField(
        child=serializers.ChoiceField(choices=LeadSourceType.choices), required=False,
    )
    lead_sources = serializers.PrimaryKeyRelatedField(queryset=LeadSource.objects.all(), many=True, required=False)
    projects = serializers.PrimaryKeyRelatedField(queryset=Project.objects.all(), many=True, required=False)
    meta_sources = serializers.PrimaryKeyRelatedField(queryset=MetaLeadSource.objects.all(), many=True, required=False)
    has_conditions = serializers.SerializerMethodField()
    queue = serializers.SerializerMethodField()

    class Meta:
        model = DistributionGroup
        fields = [
            'id', 'company', 'name', 'order', 'is_active',
            'participants', 'participants_data',
            'source_types', 'lead_sources', 'campaign_keywords', 'projects', 'meta_sources',
            'has_conditions', 'queue',
        ]
        read_only_fields = ['company', 'order']

    def get_participants_data(self, obj):
        return people(obj.participants.filter(pk__in=active_users().values('pk')).order_by('id'))

    def get_has_conditions(self, obj):
        return obj.has_conditions()

    def get_queue(self, obj):
        """Сколько заявок группы сейчас ждут выхода на смену и сколько отданы, но не взяты."""
        states = list(QueueEntry.objects.filter(group=obj, state__in=(
            QueueEntry.State.WAITING, QueueEntry.State.ASSIGNED, QueueEntry.State.ESCALATED,
        )).values_list('state', flat=True))
        return {state.lower(): states.count(state) for state in ('WAITING', 'ASSIGNED', 'ESCALATED')}

    def validate_campaign_keywords(self, value):
        return ', '.join(word.strip() for word in value.split(',') if word.strip())

    def validate(self, attrs):
        company_id = self.context['company'].pk if self.instance is None else self.instance.company_id
        if 'participants' in attrs:
            allowed = set(company_employees(company_id).values_list('pk', flat=True))
            if any(user.pk not in allowed for user in attrs['participants']):
                raise serializers.ValidationError(
                    {'participants': 'Можно выбрать только действующих сотрудников этой компании.'})
        # Условия — только из справочников этой компании (или общих)
        for name, field in (('lead_sources', 'company_id'), ('projects', 'company_id'), ('meta_sources', 'company_id')):
            foreign = [row.pk for row in attrs.get(name, []) if getattr(row, field) not in (company_id, None)]
            if foreign:
                raise serializers.ValidationError({name: 'Есть значения другой компании.'})
        return attrs
