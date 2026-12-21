"""
Приём обращения извне: клиент по телефону плюс заявка.

Обращения приходят из разных мест — с сайта партнёра по API-ключу, из
рекламы Meta, — а правила у них одни: на одного человека одна карточка,
повторная отправка формы не плодит заявки, уточнённое менеджером имя не
затирается. Правила живут здесь, чтобы источники не расходились.
"""

from collections import namedtuple
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .attribution import campaign_for, describe, extract_utm, match_lead_source
from .models import Application, ApplicationLog, Client, ClientLog, ClientPhoneNumber
from .phones import normalize_phone, phone_search_variants

# Повтор того же обращения в пределах этого срока дополняет прежнюю заявку
DUPLICATE_WINDOW = timedelta(hours=24)

LeadResult = namedtuple('LeadResult', 'client application client_created duplicate')


def find_client_by_phone(company, phone_number):
    """
    Клиент компании с этим телефоном в любом написании, либо None.

    Ищем только среди клиентов компании: глобальный поиск отдавал
    источнику карточку клиента другой компании и затирал в ней ФИО.
    """
    condition = Q()
    for variant in phone_search_variants(phone_number):
        condition |= Q(phone_number__icontains=variant)
    if not condition:
        return None

    phone = ClientPhoneNumber.objects.filter(
        condition, client__company=company,
    ).select_related('client').first()
    return phone.client if phone else None


@transaction.atomic
def register_lead(*, company, phone_number, source, via, full_name='', notes='',
                  utm=None, page_url='', platform='', campaign='', choose_author=None,
                  actor=None):
    """
    Заводит обращение: находит или создаёт клиента и заявку.

    ``via`` — откуда пришло обращение, в форме для журнала: «через
    партнёрский API (партнёр: …)», «из рекламы Meta (страница: …)».

    ``source`` — тип источника на случай, если по меткам он не определился.
    ``utm`` и ``page_url`` — метки объявления или адрес страницы с ними,
    ``platform`` — площадка со слов самой рекламной системы, ``campaign`` —
    название кампании оттуда же (важнее ``utm_campaign``).

    ``choose_author`` — функция, которая по клиенту (или None, если он
    новый) называет ответственного сотрудника. Вызывается, только когда
    заявка действительно создаётся: повтор остаётся у прежнего менеджера
    и не сдвигает очередь распределения.

    ``actor`` — сотрудник, который завёл обращение вручную (быстрое
    добавление на доске заявок): он записывается в журнал. У обращений
    с сайта и из рекламы автора нет, там журнал пишет «Система».
    """
    phone_number = normalize_phone(phone_number)
    client = find_client_by_phone(company, phone_number)

    utm = extract_utm(utm, page_url)
    lead_source = match_lead_source(company, utm['utm_source'], platform)
    campaign = campaign_for(company, campaign or utm['utm_campaign'])
    if lead_source:
        source = lead_source.source_type

    application = None
    if client is not None:
        application = Application.objects.filter(
            client=client,
            company=company,
            source=source,
            created_at__gte=timezone.now() - DUPLICATE_WINDOW,
            is_deleted=False,
        ).exclude(
            status__in=(
                Application.ApplicationStatusChoices.CLOSED_WON,
                Application.ApplicationStatusChoices.CLOSED_LOST,
            )
        ).order_by('-created_at').first()
    duplicate = application is not None

    author = None
    if not duplicate and choose_author is not None:
        author = choose_author(client)

    client_created = client is None
    if client_created:
        client = Client.objects.create(full_name=full_name, company=company, created_by=author)
        ClientPhoneNumber.objects.create(client=client, phone_number=phone_number)
        ClientLog.objects.create(client=client, user=actor, action=f'Клиент создан {via}.')
    elif full_name and not client.full_name:
        # Имя заполняем, только если его ещё нет: данные из формы не должны
        # затирать то, что менеджер уточнил вручную
        client.full_name = full_name
        client.save(update_fields=['full_name', 'updated_at'])

    if duplicate:
        if notes and notes not in (application.notes or ''):
            application.notes = '\n'.join(
                part for part in (application.notes, notes) if part
            ).strip()
            application.save(update_fields=['notes', 'updated_at'])
        # Источник остаётся за первым обращением, второе видно в журнале
        action = f'Повторное обращение {via}.'
    else:
        application = Application.objects.create(
            client=client, company=company, source=source, notes=notes,
            lead_source=lead_source, precise_source=campaign, created_by=author, **utm,
        )
        action = f'Заявка создана {via}.'
    origin = describe(lead_source, campaign)
    if origin:
        action += f' Источник: {origin}.'
    ApplicationLog.objects.create(application=application, user=actor, action=action)

    return LeadResult(client, application, client_created, duplicate)
