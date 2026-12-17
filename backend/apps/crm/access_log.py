"""
Журнал просмотра персональных данных клиента.

`ClientLog` хранит только изменения. Кто открывал карточку с паспортом и
ПИНФЛ, установить было нельзя, а при утечке это первый вопрос.
"""

import logging

from django.core.cache import cache
from django.db import DatabaseError

from .models import ClientAccessLog

logger = logging.getLogger(__name__)

# Карточка перезапрашивается при каждом действии в ней: повторы одного
# сотрудника в пределах этого времени — один просмотр
REPEAT_WINDOW = 600


def client_ip(request):
    """Адрес, дописанный ближайшим прокси: начало заголовка присылает клиент."""
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    if forwarded:
        return forwarded.split(',')[-1].strip()[:45]
    return (request.META.get('REMOTE_ADDR') or '')[:45]


def record_client_access(request, client_id, section):
    """Записать просмотр. Сбой журнала не мешает открыть карточку."""
    if not cache.add(f'crm:client_access:{request.user.pk}:{client_id}:{section}', 1, REPEAT_WINDOW):
        return
    try:
        ClientAccessLog.objects.create(
            client_id=client_id, user=request.user, section=section, ip_address=client_ip(request))
    except DatabaseError:
        logger.exception('Просмотр клиента %s не записан в журнал', client_id)
