"""
Роли по таблице доступа заказчика (setup_access_matrix) и раздача новых прав
при обновлении (миграция permissions.0018).
"""

import importlib
import io

from django.apps import apps
from django.core.management import call_command
from django.test import TestCase

from permissions.models import Permission, Role


def run(*args):
    out = io.StringIO()
    call_command('setup_access_matrix', *args, stdout=out, stderr=out)
    return out.getvalue()


class AccessMatrixTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        # Как в базе заказчика: менеджер видит все заявки компании
        self.head = self.role('RUKOVODITEL', 'Руководитель', ['APPLICATION', 'CLIENT', 'DEAL', 'PAYMENT', 'TASK'],
                              ['VIEW', 'ADD', 'EDIT', 'DELETE'], ['COMPANY', 'OWN'])
        # MANAGER из шаблонов init_permissions — под своей ролью заказчика
        Role.objects.filter(code='MANAGER').delete()
        self.manager = self.role('MANAGER', 'Менеджер', ['APPLICATION', 'CLIENT', 'DEAL', 'PAYMENT', 'TASK'],
                                 ['VIEW', 'ADD', 'EDIT', 'CANCEL', 'EXPORT'], ['COMPANY', 'OWN'])
        self.collector = self.role('COLLECTOR', 'Коллектор', ['APPLICATION', 'DEAL', 'PAYMENT'], ['VIEW'],
                                   ['COMPANY'])

    def role(self, code, name, resources, actions, scopes):
        role = Role.objects.create(code=code, name=name)
        role.permissions.set(Permission.objects.filter(
            resource__in=resources, action__in=actions, scope__in=scopes))
        return role

    def codes(self, role):
        return set(role.permissions.values_list('code', flat=True))

    def test_dry_run_changes_nothing(self):
        before = self.codes(self.manager)
        output = run()
        self.assertIn('- VIEW_APPLICATION_COMPANY', output)
        self.assertIn('такой роли нет', output)
        self.assertEqual(self.codes(self.manager), before)

    def test_apply(self):
        run('--apply')
        manager = self.codes(self.manager)
        self.assertIn('VIEW_APPLICATION_OWN', manager)
        self.assertNotIn('VIEW_APPLICATION_COMPANY', manager)
        self.assertIn('SEARCH_APPLICATION_COMPANY', manager)
        self.assertIn('ASSIGN_APPLICATION_OWN', manager)
        self.assertNotIn('ASSIGN_APPLICATION_COMPANY', manager)
        self.assertFalse([code for code in manager if code.startswith(('EXPORT_', 'CANCEL_', 'DELETE_APPLICATION'))])
        # Договоры видит как прежде, задачи таблица не упоминает
        self.assertIn('VIEW_DEAL_COMPANY', manager)
        self.assertIn('EDIT_TASK_OWN', manager)

        head = self.codes(self.head)
        self.assertLessEqual({'EXPORT_APPLICATION_COMPANY', 'CANCEL_DEAL_COMPANY', 'ASSIGN_APPLICATION_COMPANY',
                              'DELETE_APPLICATION_COMPANY'}, head)
        collector = self.codes(self.collector)
        self.assertLessEqual({'VIEW_APPLICATION_OWN', 'ADD_APPLICATION_COMPANY', 'VIEW_DEAL_COMPANY'}, collector)
        self.assertNotIn('ASSIGN_APPLICATION_OWN', collector)
        self.assertIn('Роли уже соответствуют', run())

    def test_create_missing(self):
        run('--apply', '--create-missing')
        rop, accountant = Role.objects.get(code='ROP'), Role.objects.get(code='ACCOUNTANT')
        # РОП — руководитель без удаления заявок
        self.assertEqual(self.codes(self.head) - self.codes(rop),
                         {'DELETE_APPLICATION_COMPANY', 'DELETE_APPLICATION_OWN'})
        codes = self.codes(accountant)
        self.assertLessEqual({'VIEW_PAYMENT_COMPANY', 'EDIT_PAYMENT_COMPANY', 'VIEW_DEAL_COMPANY',
                              'EXPORT_PAYMENT_COMPANY', 'VIEW_PROPERTY_COMPANY'}, codes)
        self.assertFalse([code for code in codes if '_APPLICATION_' in code])
        self.assertIn('Роли уже соответствуют', run('--create-missing'))

    def test_template_roles_are_not_touched(self):
        before = self.codes(Role.objects.get(code='COMPANY_ADMIN'))
        run('--apply')
        self.assertEqual(before, self.codes(Role.objects.get(code='COMPANY_ADMIN')))


class GrantMigrationTests(TestCase):
    def grant(self):
        importlib.import_module('permissions.migrations.0018_grant_extra_actions').grant(apps, None)

    def test_nobody_loses_what_they_could_do(self):
        call_command('init_permissions', stdout=io.StringIO())
        role = Role.objects.create(code='OLD', name='Старая роль')
        role.permissions.set(Permission.objects.filter(code__in=[
            'VIEW_DEAL_COMPANY', 'EDIT_DEAL_OWN', 'VIEW_CLIENT_OWN', 'EDIT_APPLICATION_COMPANY']))
        self.grant()
        added = set(role.permissions.filter(action__in=['EXPORT', 'ASSIGN', 'CANCEL', 'SEARCH'])
                    .values_list('code', flat=True))
        self.assertEqual(added, {'EXPORT_DEAL_COMPANY', 'CANCEL_DEAL_OWN', 'ASSIGN_APPLICATION_COMPANY'})

    def test_empty_database_is_left_alone(self):
        Permission.objects.all().delete()
        self.grant()
        self.assertFalse(Permission.objects.exists())
