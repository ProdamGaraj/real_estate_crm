"""
Заводит новые права и раздаёт их так, чтобы после обновления никто не потерял
того, что умел.

* Отменить и расторгнуть договор мог каждый, кто может его править, — право
  «Отмена и расторжение» получают те же роли с той же областью.
* Передать заявку раньше было нельзя вовсе; право получают роли, которые
  заявки правят.
* Выгрузку в Excel получают роли, которые видят раздел по всей компании.
* Поиск по чужим заявкам расширяет видимость, поэтому не выдаётся никому:
  его включает администратор.

Точная настройка под таблицу заказчика — командой ``setup_access_matrix``.
"""

from django.db import migrations

SCOPES = {
    'OWN': 'Только свои объекты', 'DEPARTMENT': 'Объекты своего отдела',
    'COMPANY': 'Объекты своей компании', 'SYSTEM': 'Все объекты системы',
}
ACTIONS = {
    'EXPORT': 'Экспорт', 'ASSIGN': 'Назначение',
    'SEARCH': 'Поиск по чужим записям', 'CANCEL': 'Отмена и расторжение',
}
RESOURCES = {
    'APPLICATION': ('Заявки', ('EXPORT', 'ASSIGN', 'SEARCH')),
    'CLIENT': ('Клиенты', ('EXPORT',)),
    'MEETING': ('Встречи', ('EXPORT',)),
    'CALL': ('Звонки', ('EXPORT',)),
    'TASK': ('Задачи', ('EXPORT',)),
    'PROPERTY': ('Объекты недвижимости', ('EXPORT',)),
    'BOOKING': ('Брони', ('EXPORT',)),
    'DEAL': ('Сделки', ('EXPORT', 'CANCEL')),
    'PAYMENT': ('Платежи', ('EXPORT',)),
}
# Новое право → от какого прежнего оно наследуется и при каких областях
SOURCES = {
    'EXPORT': ('VIEW', ('COMPANY', 'SYSTEM')),
    'ASSIGN': ('EDIT', tuple(SCOPES)),
    'CANCEL': ('EDIT', tuple(SCOPES)),
}


def grant(apps, schema_editor):
    Permission = apps.get_model('permissions', 'Permission')
    if not Permission.objects.exists():
        # Новая установка: права и роли заведёт init_permissions
        return
    Role = apps.get_model('permissions', 'Role')
    for resource, (title, actions) in RESOURCES.items():
        for action in actions:
            source, scopes = SOURCES.get(action, (None, ()))
            for scope, scope_title in SCOPES.items():
                permission, _ = Permission.objects.get_or_create(
                    code=f'{action}_{resource}_{scope}',
                    defaults={'action': action, 'resource': resource, 'scope': scope,
                              'name': f'{ACTIONS[action]} {title} - {scope_title}', 'is_active': True},
                )
                if source and scope in scopes:
                    permission.roles.add(*Role.objects.filter(
                        permissions__resource=resource, permissions__action=source, permissions__scope=scope))


class Migration(migrations.Migration):

    dependencies = [
        ('permissions', '0017_extra_actions'),
    ]

    operations = [
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
