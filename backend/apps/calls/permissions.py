"""
Права доступа к звонкам.

Разделены два полномочия, и это главное решение раздела:

* ``CALL`` — видеть, что звонок был: кто, кому, когда, сколько говорили,
  чем закончилось. Нужно всему отделу продаж и руководителю для отчётности.
* ``CALL_RECORDING`` — слушать и скачивать сам разговор. Затрагивает тайну
  связи и персональные данные обеих сторон, поэтому выдаётся отдельно и,
  как правило, узкому кругу.

Без такого разделения пришлось бы выбирать между «руководитель не видит
статистику» и «любой менеджер слушает чужие разговоры».

Справочники раздела (результаты звонков, рабочие номера) живут под
ресурсом ``SETTINGS``: это настройка системы, а не работа со звонками.
Менеджер, который работает со звонками, не должен иметь возможности
переназначить рабочий номер на себя.
"""

from rest_framework import permissions

from permissions.backends import can_user_perform_action


def _is_system_admin(user):
    profile = getattr(user, 'profile', None)
    return bool(profile and profile.is_system_admin)


class CallPermission(permissions.BasePermission):
    """Доступ к списку и карточке звонка."""

    # Звонки приходят из загрузчика, а не из интерфейса. Руками заводится
    # только разговор с личного номера, и это тоже ADD
    ACTION_MAP = {
        'list': 'VIEW',
        'retrieve': 'VIEW',
        'stats': 'VIEW',
        'by_client': 'VIEW',
        'live': 'VIEW',
        'recording': 'VIEW',
        'create': 'ADD',
        'update': 'EDIT',
        'partial_update': 'EDIT',
        'destroy': 'DELETE',
    }

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        action = self.ACTION_MAP.get(view.action)
        if action is None:
            return False
        return can_user_perform_action(request.user, action, 'CALL')

    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        if _is_system_admin(request.user):
            return True
        action = self.ACTION_MAP.get(view.action)
        if action is None:
            return False
        return can_user_perform_action(request.user, action, 'CALL', obj=obj)


class CallRecordingPermission(permissions.BasePermission):
    """
    Доступ к самому файлу разговора.

    Проверяется дополнительно к ``CallPermission``: чтобы получить ссылку
    на запись, нужно и видеть звонок, и иметь право слушать.
    """

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        if view.action == 'recording':
            return can_user_perform_action(request.user, 'VIEW', 'CALL_RECORDING')
        return True

    def has_object_permission(self, request, view, obj):
        if view.action != 'recording':
            return True
        if not request.user or not request.user.is_authenticated:
            return False
        if _is_system_admin(request.user):
            return True
        return can_user_perform_action(request.user, 'VIEW', 'CALL_RECORDING', obj=obj)


class CallSettingsPermission(permissions.BasePermission):
    """
    Справочники раздела: результаты звонков и рабочие номера.

    Это настройка, а не работа со звонками, поэтому ресурс — ``SETTINGS``.
    """

    ACTION_MAP = {
        'list': 'VIEW',
        'retrieve': 'VIEW',
        'create': 'ADD',
        'update': 'EDIT',
        'partial_update': 'EDIT',
        'destroy': 'DELETE',
        'assign': 'EDIT',
    }

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        # Состояние АТС — только тем, кто ведёт настройки: список номеров
        # нужен каждому менеджеру, а подключение — нет
        if view.action == 'pbx':
            return can_user_perform_action(request.user, 'VIEW', 'SETTINGS')
        action = self.ACTION_MAP.get(view.action)
        if action is None:
            return False
        # Список результатов нужен каждому, кто закрывает звонок: без него
        # в карточке пустой выпадающий список и отметить итог нечем
        if action == 'VIEW' and can_user_perform_action(request.user, 'VIEW', 'CALL'):
            return True
        return can_user_perform_action(request.user, action, 'SETTINGS')

    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        if _is_system_admin(request.user):
            return True
        action = self.ACTION_MAP.get(view.action)
        if action is None:
            return False
        if action == 'VIEW':
            return True
        # Общесистемную запись (без компании) правит только администратор:
        # иначе компания переименует чужой справочник всем сразу
        if getattr(obj, 'company_id', None) is None:
            return False
        return can_user_perform_action(request.user, action, 'SETTINGS', obj=obj)
