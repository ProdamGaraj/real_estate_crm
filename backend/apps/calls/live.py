"""
Звонок, который идёт прямо сейчас.

Пока телефон сотрудника звонит, в CRM у него открывается окно: кто звонит
и ссылка на карточку. Сообщает об этом АТС (``pbx.PbxEventView``), окно
спрашивает состояние раз в несколько секунд (``CallViewSet.live``).

Хранится в кэше, а не в базе: через минуту после разговора эти данные
никому не нужны, а сам звонок с записью придёт обычным путём, через
``calls/pbx/``. Поэтому и потерянное событие не беда — в худшем случае
окно не откроется.
"""

from django.core.cache import cache
from django.utils import timezone

from .linking import find_clients
from .models import TrackingNumber

RINGING, ANSWERED, ENDED = 'ringing', 'answered', 'ended'

# Событие об окончании может не дойти. Окно тогда закроется само: гудки
# дольше двух минут не бывают, а разговор дольше двух часов — исключение
RINGING_TTL = 2 * 60
ANSWERED_TTL = 2 * 60 * 60


def _key(user_id):
    return f'crm:calls:live:{user_id}'


def register_event(event, call_id, client_phone, user_id, company_id):
    """Запоминает событие АТС для сотрудника."""
    key = _key(user_id)
    current = cache.get(key)
    if event == ENDED:
        # Закончился прошлый звонок, а сотруднику уже звонит следующий —
        # его окно закрывать нельзя
        if current and current['call_id'] == call_id:
            cache.delete(key)
        return
    if event == RINGING and current and current['state'] == ANSWERED:
        # Идёт разговор, а очередь звонит на вторую линию: карточка
        # собеседника важнее того, кто ждёт
        return
    cache.set(key, {
        'call_id': call_id,
        'state': event,
        'client_phone': client_phone,
        'company_id': company_id,
        'since': timezone.now().isoformat(),
    }, RINGING_TTL if event == RINGING else ANSWERED_TTL)


def current_call(user):
    """
    Что показать сотруднику: ``{'participant': …, 'call': …}``.

    ``participant`` — есть ли у него линия АТС. Без неё интерфейсу незачем
    спрашивать дальше.
    """
    participant = (
        TrackingNumber.objects
        .filter(user=user, is_active=True, source=TrackingNumber.Source.PBX)
        .exists()
    )
    live = cache.get(_key(user.pk)) if participant else None
    if not live:
        return {'participant': participant, 'call': None}
    # Клиента ищем при каждом запросе, а не при событии: завели карточку во
    # время разговора — окно сразу её покажет
    clients = find_clients(live['client_phone'], company=live['company_id'], limit=3)
    return {
        'participant': True,
        'call': {
            'call_id': live['call_id'],
            'state': live['state'],
            'client_phone': live['client_phone'],
            'since': live['since'],
            'clients': [{'id': client.pk, 'full_name': client.full_name} for client in clients],
        },
    }
