"""
Состояние АТС для вкладки «Телефония» в настройках.

Отвечает на три вопроса, с которыми подключают АТС: дошла ли она до CRM,
работает ли линия оператора и у каких внутренних номеров ещё нет
сотрудника. Номера АТС присылает сама (``pbx.PbxHeartbeatView``).
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Max
from django.utils import timezone

from apps.common import employee_name
from permissions.models import Company, PartnerAPIKey
from permissions.reference_scope import is_admin

from .models import CallSyncState, TrackingNumber
from .pbx import PROVIDER, state_account

# АТС отмечается раз в пять минут. Два пропуска подряд — уже не случайность
FRESH = timedelta(minutes=11)


def company_for_pbx(request):
    """Своя компания; системный администратор указывает любую (``company``)."""
    own = getattr(getattr(request.user, 'profile', None), 'company', None)
    value = request.query_params.get('company') or request.data.get('company')
    if value and is_admin(request.user) and str(value).isdigit():
        return Company.objects.filter(pk=value).first()
    return own


def pbx_overview(company):
    now = timezone.now()
    keys = [
        key for key in PartnerAPIKey.objects.filter(companies=company).order_by('pk').distinct()
        # Звонки принимает первая компания ключа (pbx._PbxView.company)
        if key.has_scope('UPLOAD_CALLS')
        and key.companies.order_by('id').values_list('pk', flat=True).first() == company.pk
    ]
    states = {
        state.account: state
        for state in CallSyncState.objects.filter(
            provider=PROVIDER, account__in=[state_account(key) for key in keys])
    }

    connections, names = [], {}
    for key in keys:
        state = states.get(state_account(key))
        seen = state.last_run_at if state else None
        details = state.details if state else {}
        connections.append({
            'id': key.pk,
            'name': key.name,
            'is_active': key.is_valid(),
            'online': bool(seen and seen > now - FRESH),
            'last_seen': seen,
            'error': state.last_error if state else '',
            'lines': details.get('lines', []),
            'queued': details.get('queued', 0),
        })
        if key.is_valid():
            for item in details.get('extensions', []):
                names.setdefault(item['number'], item.get('name', ''))

    numbers = (
        TrackingNumber.objects
        .filter(company=company, source=TrackingNumber.Source.PBX, is_active=True)
        .exclude(external_id='')
        .annotate(last_call=Max('calls__started_at'))
        .select_related('user')
    )
    assigned = {number.external_id: number for number in numbers}
    extensions = []
    for extension in sorted(set(names) | set(assigned), key=lambda value: (len(value), value)):
        number = assigned.get(extension)
        extensions.append({
            'extension': extension,
            'name': names.get(extension, ''),
            # Номер закреплён в CRM, а на АТС его нет: опечатка или удалён
            'on_pbx': extension in names,
            'user': number.user_id if number else None,
            'last_call': number.last_call if number else None,
        })
    return {
        'connections': connections,
        'extensions': extensions,
        'employees': _employees(company, [number.user for number in assigned.values() if number.user]),
    }


def _employees(company, owners):
    """
    Кому можно отдать номер: работающие сотрудники компании.

    Плюс нынешние владельцы номеров, даже уволенные: иначе занятый номер
    выглядел бы свободным.
    """
    people = {
        user.pk: user
        for user in get_user_model().objects.filter(
            is_active=True, profile__company=company, profile__is_active=True, profile__is_deleted=False)
    }
    people.update({user.pk: user for user in owners})
    return sorted(
        ({'id': user.pk, 'name': employee_name(user)} for user in people.values()),
        key=lambda item: item['name'].lower())
