"""
Откуда пришло обращение: тип → источник → кампания.

* **тип** — ``Application.source``: интернет, соцсети, офис, звонок;
* **источник** — ``Application.lead_source``: Instagram, Google, OLX… —
  запись справочника ``LeadSource``;
* **кампания** — ``Application.precise_source``.

Источник определяется сам, по метке: ``utm_source`` из ссылки объявления
или площадка, которую сообщает Meta. Одну и ту же площадку рекламщики
пишут по-разному («instagram», «ig», «insta»), поэтому у источника
несколько меток. Незнакомая метка не теряется: она остаётся в заявке, а в
настройках её можно привязать к источнику — тогда источник получат и уже
принятые заявки.
"""

import re
from urllib.parse import parse_qs, urlsplit

from django.db.models import Count, F, Max, Q
from django.db.models.functions import Lower

from .models import Application, LeadSource, LeadSourceTag, PreciseSource

UTM_FIELDS = ('utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term')
MAX_LENGTH = 255

# «{{campaign.name}}», «{campaignid}», «__CAMPAIGN_NAME__» — рекламная система
# не подставила значение, и в метке остался сам шаблон
UNFILLED_MACRO = re.compile(r'^(\{+[^{}]*\}+|__\w+__)$')


def clean_label(value):
    """
    Метка из внешнего мира в пригодном для хранения виде.

    Значение приходит из ссылки, а её может составить кто угодно. Начало
    строки «=», «+», «-», «@» Excel принимает за формулу, а метки попадают
    в выгрузку сводки, — поэтому такое начало отбрасываем.
    """
    if not isinstance(value, (str, int, float)):
        return ''
    text = re.sub(r'\s+', ' ', re.sub(r'[\x00-\x1f\x7f]', ' ', str(value))).strip()
    if UNFILLED_MACRO.match(text):
        return ''
    return text.lstrip('=+-@ ')[:MAX_LENGTH].strip()


def extract_utm(data=None, page_url=''):
    """
    Пять UTM-меток из полей запроса и, если их там нет, из адреса страницы.

    Адрес принимаем, чтобы сайту не приходилось разбирать его самому:
    достаточно передать ``location.href``.
    """
    from_url = {}
    if page_url:
        try:
            from_url = parse_qs(urlsplit(page_url).query)
        except ValueError:
            pass
    data = data or {}
    return {
        name: clean_label(data.get(name)) or clean_label((from_url.get(name) or [''])[0])
        for name in UTM_FIELDS
    }


def match_lead_source(company, *labels):
    """
    Источник по первой узнанной метке, либо None.

    Метка своей компании важнее общесистемной: компания может привязать
    «ig» к собственному источнику.
    """
    for label in labels:
        value = LeadSourceTag.normalize(clean_label(label))
        if not value:
            continue
        tag = LeadSourceTag.objects.filter(
            Q(company=company) | Q(company__isnull=True),
            value=value, lead_source__is_active=True,
        ).select_related('lead_source').order_by(F('company_id').desc(nulls_last=True)).first()
        if tag:
            return tag.lead_source
    return None


def campaign_for(company, name):
    """Запись кампании по названию; пустое название — без кампании."""
    name = clean_label(name)[:200]
    if not name:
        return None
    return PreciseSource.objects.get_or_create(company=company, name=name)[0]


def _unresolved(company=None):
    """Заявки с меткой, источник которой не определён."""
    queryset = Application.objects.filter(
        lead_source__isnull=True, is_deleted=False,
    ).exclude(utm_source='')
    return queryset.filter(company=company) if company else queryset


def unknown_labels(company):
    """Метки компании, которых нет в справочнике, с числом заявок по каждой."""
    return list(
        _unresolved(company).order_by().annotate(value=Lower('utm_source'))
        .values('value').annotate(count=Count('id'), last_at=Max('created_at'))
        .order_by('-count', 'value')[:50]
    )


def apply_tag(tag):
    """
    Проставляет источник уже принятым заявкам с этой меткой.

    Меняются только заявки без источника: выбранный менеджером или
    определённый раньше остаётся. Общесистемная метка не трогает
    компании, у которых эта метка привязана по-своему.
    """
    queryset = _unresolved(tag.company).filter(utm_source__iexact=tag.value)
    if tag.company_id is None:
        queryset = queryset.exclude(company__in=LeadSourceTag.objects.filter(
            value=tag.value, company__isnull=False).values('company'))
    return queryset.update(lead_source=tag.lead_source, source=tag.lead_source.source_type)


def describe(lead_source, campaign):
    """Источник и кампания для журнала заявки: «Instagram, кампания «Осень»»."""
    parts = []
    if lead_source:
        parts.append(lead_source.name)
    if campaign:
        parts.append(f'кампания «{campaign.name}»')
    return ', '.join(parts)
