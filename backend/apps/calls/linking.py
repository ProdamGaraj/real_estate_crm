"""
Чей это звонок и с каким клиентом он был.

Правила общие для всех источников записей: загрузчика «Моих Звонков»
(``pull_calls``) и приёма звонков с офисной АТС (``pbx.py``). Держать их
в одном месте важно: начни источники привязывать звонки по-разному, один
и тот же разговор доставался бы разным сотрудникам в зависимости от того,
откуда пришёл.
"""

from django.db.models import Q

from apps.crm.phones import phone_search_variants


def find_tracking_number(company_phone, device_id, companies=None):
    """
    Рабочий номер, с которого шёл разговор.

    Сначала по идентификатору линии у поставщика — он точнее: номер в
    выгрузке может быть записан иначе или вовсе отсутствовать. Затем по
    номеру.

    ``companies`` ограничивает поиск линиями этих компаний. Источник,
    привязанный к компании (ключ офисной АТС), не должен приписывать
    звонки сотруднику другой компании, даже если там заведена линия с тем
    же идентификатором. Линия без компании подходит, если её сотрудник
    работает в одной из этих компаний: администратор мог завести номер,
    не заполнив поле.
    """
    from .models import TrackingNumber

    numbers = TrackingNumber.objects.filter(is_active=True).select_related(
        'user', 'user__profile', 'company')
    if companies is not None:
        numbers = numbers.filter(
            Q(company__in=companies)
            | Q(company__isnull=True, user__profile__company__in=companies)
        )

    if device_id:
        found = numbers.filter(external_id=device_id).first()
        if found:
            return found
    if company_phone:
        return numbers.filter(number=company_phone).first()
    return None


def find_client(client_phone, company=None):
    """
    Клиент по номеру, если он один.

    Если номер нашёлся у нескольких карточек, не привязываем ни к какой:
    ошибочная привязка разговора к чужому клиенту хуже, чем её отсутствие —
    менеджер поправит пустое поле, а неверную связь никто не заметит.

    ``company`` сужает поиск клиентами одной компании: звонок с её АТС не
    должен открывать карточку клиента другой компании.
    """
    clients = find_clients(client_phone, company=company)
    return clients[0] if len(clients) == 1 else None


def find_clients(client_phone, company=None, limit=2):
    """Клиенты с этим номером, не больше ``limit``."""
    from apps.crm.models import Client, ClientPhoneNumber

    variants = phone_search_variants(client_phone)
    if not variants:
        return []

    condition = Q()
    for variant in variants:
        condition |= Q(phone_number__contains=variant)

    phones = ClientPhoneNumber.objects.filter(condition)
    if company is not None:
        phones = phones.filter(client__company=company)

    client_ids = list(phones.order_by('client_id').values_list('client_id', flat=True).distinct()[:limit])
    return list(Client.objects.filter(pk__in=client_ids).order_by('pk'))
