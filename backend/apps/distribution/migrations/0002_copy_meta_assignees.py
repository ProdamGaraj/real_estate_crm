"""
Списки менеджеров у подключений Meta → одна группа компании «Все заявки».

До очереди лиды Meta раздавались по списку у каждой страницы, а заявки с сайта
не раздавались вовсе. Теперь очередь одна на компанию: участниками группы
становятся все, кто был хотя бы в одном списке. Условий у группы нет — ей
достаются и лиды Meta, и заявки с сайта. Сузить её или разбить на группы
можно в «Настройки → Распределение».
"""

from django.db import migrations


def copy_assignees(apps, schema_editor):
    MetaLeadSource = apps.get_model('meta_leads', 'MetaLeadSource')
    DistributionGroup = apps.get_model('distribution', 'DistributionGroup')

    by_company = {}
    for source in MetaLeadSource.objects.all():
        users = list(source.assignees.values_list('pk', flat=True))
        if users:
            by_company.setdefault(source.company_id, set()).update(users)
    for company_id, users in by_company.items():
        if DistributionGroup.objects.filter(company_id=company_id).exists():
            continue
        group = DistributionGroup.objects.create(company_id=company_id, name='Все заявки', order=1)
        group.participants.set(sorted(users))


class Migration(migrations.Migration):

    dependencies = [
        ('distribution', '0001_initial'),
        ('meta_leads', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(copy_assignees, migrations.RunPython.noop),
    ]
