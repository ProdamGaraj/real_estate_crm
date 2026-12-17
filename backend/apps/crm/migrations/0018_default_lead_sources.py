"""
Общесистемные источники и метки, под которыми их обычно пишут рекламщики.

Без начального набора первая же ссылка с ``utm_source=instagram`` осталась
бы неразобранной. Записи видны всем компаниям; недостающее компания
добавляет сама.
"""

from django.db import migrations

SOURCES = [
    ('Instagram', 'SOCIAL_MEDIA', ['instagram', 'ig', 'insta']),
    ('Facebook', 'SOCIAL_MEDIA', ['facebook', 'fb']),
    ('Telegram', 'SOCIAL_MEDIA', ['telegram', 'tg']),
    ('TikTok', 'SOCIAL_MEDIA', ['tiktok', 'tik_tok']),
    ('YouTube', 'SOCIAL_MEDIA', ['youtube', 'yt']),
    ('Google', 'INTERNET', ['google', 'googleads', 'google_ads', 'adwords']),
    ('Яндекс', 'INTERNET', ['yandex', 'yandex_direct']),
    ('OLX', 'INTERNET', ['olx']),
]


def create(apps, schema_editor):
    LeadSource = apps.get_model('crm', 'LeadSource')
    LeadSourceTag = apps.get_model('crm', 'LeadSourceTag')
    for order, (name, source_type, tags) in enumerate(SOURCES, start=1):
        source, _ = LeadSource.objects.get_or_create(
            company=None, name=name, defaults={'source_type': source_type, 'order': order * 10})
        for value in tags:
            LeadSourceTag.objects.get_or_create(company=None, value=value, defaults={'lead_source': source})


class Migration(migrations.Migration):

    dependencies = [('crm', '0017_lead_sources')]

    # Откат ничего не удаляет: на источники уже могут ссылаться заявки, а
    # сами таблицы уберёт откат предыдущей миграции
    operations = [migrations.RunPython(create, migrations.RunPython.noop)]
