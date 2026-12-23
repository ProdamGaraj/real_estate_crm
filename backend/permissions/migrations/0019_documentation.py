"""
Право «Документация»: кому в разделе «Учебник» видны документы по ГОСТ и
техническая документация. Учебники открыты всем и правом не закрываются.

Никакой роли право не выдаётся: его раздаёт администратор в редакторе ролей.
Заводится только просмотр — менять документы через CRM нельзя.
"""

from django.db import migrations, models

SCOPES = {
    'OWN': 'Только свои объекты', 'DEPARTMENT': 'Объекты своего отдела',
    'COMPANY': 'Объекты своей компании', 'SYSTEM': 'Все объекты системы',
}


def create(apps, schema_editor):
    Permission = apps.get_model('permissions', 'Permission')
    if not Permission.objects.exists():
        # Новая установка: права заведёт init_permissions
        return
    for scope, title in SCOPES.items():
        Permission.objects.get_or_create(
            code=f'VIEW_DOCUMENTATION_{scope}',
            defaults={'action': 'VIEW', 'resource': 'DOCUMENTATION', 'scope': scope,
                      'name': f'Просмотр Документация - {title}', 'is_active': True},
        )


class Migration(migrations.Migration):

    dependencies = [
        ('permissions', '0018_grant_extra_actions'),
    ]

    operations = [
        migrations.AlterField(
            model_name='permission',
            name='resource',
            field=models.CharField(choices=[('CLIENT', 'Клиенты'), ('APPLICATION', 'Заявки'), ('APPLICATION_STATUS', 'Статусы заявок'), ('MEETING', 'Встречи'), ('PROJECT', 'Проекты'), ('BUILDING', 'Дома'), ('BUILDING_TYPE', 'Типы домов'), ('PROPERTY', 'Объекты недвижимости'), ('LAYOUT', 'Планировки'), ('DISCOUNT', 'Скидки'), ('BOOKING', 'Брони'), ('DEAL', 'Сделки'), ('PAYMENT', 'Платежи'), ('PAYMENT_TYPE', 'Типы платежей'), ('BENEFICIARY_ACCOUNT', 'Счета получателей'), ('TEMPLATE', 'Шаблоны документов'), ('REPORT', 'Отчеты'), ('PLAN', 'Планы продаж'), ('TASK', 'Задачи'), ('TASK_LOG', 'Логи задач'), ('CALL', 'Звонки'), ('CALL_RECORDING', 'Записи разговоров'), ('USER', 'Пользователи'), ('ROLE', 'Роли'), ('PERMISSION', 'Разрешения'), ('COMPANY', 'Компании'), ('DEPARTMENT', 'Отделы'), ('PARTNER_API_KEY', 'API-ключи партнёров'), ('EXCHANGE_RATE', 'Курсы валют'), ('DASHBOARD', 'Дашборд'), ('SETTINGS', 'Настройки'), ('DOCUMENTATION', 'Документация')], max_length=50, verbose_name='Ресурс'),
        ),
        migrations.RunPython(create, migrations.RunPython.noop),
    ]
