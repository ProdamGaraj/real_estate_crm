"""
Защита, которая легко теряется при правке настроек: лимиты входа, хранение
ключей партнёров, тексты ошибок, журнал просмотра персональных данных.
"""

import io
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command, get_commands
from django.test import TestCase, override_settings
from rest_framework.request import Request
from rest_framework.test import APIClient, APIRequestFactory

from apps.crm.models import Client, ClientAccessLog
from apps.realty.models import Building, Project
from real_estate_project.import_errors import import_error_message
from real_estate_project.uploads import upload_error

from .models import Company, PartnerAPIKey, Permission, Role, UserProfile
from .throttles import (
    LOCKOUT_MAX_ATTEMPTS, LoginRateThrottle, check_account_lockout, record_failed_login,
    reset_failed_logins,
)

User = get_user_model()
LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}


@override_settings(CACHES=LOCMEM)
class HardeningBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.own = Company.objects.create(name='Своя', code='HRD_OWN')
        cls.foreign = Company.objects.create(name='Чужая', code='HRD_FOREIGN')
        cls.role = Role.objects.create(name='Админ компании', code='HRD_ROLE', scope='COMPANY')
        cls.role.permissions.set(Permission.objects.filter(scope='COMPANY'))
        cls.boss = cls.make_user('hrd-boss', cls.own, [cls.role])
        cls.employee = cls.make_user('hrd-employee', cls.own, [])
        cls.root = User.objects.create_superuser('hrd-root', password='Kornevoi-parol-2026')

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    @staticmethod
    def make_user(username, company, roles):
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company
        profile.save()
        profile.roles.set(roles)
        return User.objects.get(pk=user.pk)

    def api(self, user=None):
        client = APIClient()
        client.force_authenticate(user or self.boss)
        return client


class LoginLimitTests(HardeningBase):
    def test_client_cannot_choose_its_own_address(self):
        # nginx дописывает настоящий адрес в конец; начало присылает клиент
        throttle = LoginRateThrottle()
        keys = {
            throttle.get_cache_key(Request(APIRequestFactory().post(
                '/api/token/', HTTP_X_FORWARDED_FOR=f'{fake}, 203.0.113.7')), None)
            for fake in ('1.1.1.1', '2.2.2.2', '3.3.3.3, 4.4.4.4')
        }
        self.assertEqual(len(keys), 1)

    def test_every_failure_is_counted(self):
        for _ in range(LOCKOUT_MAX_ATTEMPTS - 1):
            record_failed_login('Someone')
        self.assertFalse(check_account_lockout('someone')[0])
        record_failed_login('someone ')
        self.assertTrue(check_account_lockout('someone')[0])
        reset_failed_logins('someone')
        self.assertFalse(check_account_lockout('someone')[0])

    def test_counter_does_not_read_then_write(self):
        # get + set теряет одновременные попытки — счётчик обязан быть атомарным
        record_failed_login('racer')
        with mock.patch.object(type(cache._connections['default']), 'set',
                               side_effect=AssertionError('неатомарная запись')):
            record_failed_login('racer')

    def login(self, password, username='hrd-root'):
        return self.client.post('/admin/login/', {'username': username, 'password': password})

    def test_admin_form_is_rate_limited(self):
        with mock.patch.object(LoginRateThrottle, 'allow_request', return_value=False):
            response = self.login('Kornevoi-parol-2026')
        self.assertContains(response, 'Слишком много попыток')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_admin_form_locks_the_account(self):
        with mock.patch.object(LoginRateThrottle, 'allow_request', return_value=True):
            for _ in range(LOCKOUT_MAX_ATTEMPTS):
                self.login('wrong')
            response = self.login('Kornevoi-parol-2026')
        self.assertContains(response, 'временно заблокирована')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_admin_still_logs_in(self):
        self.assertEqual(self.login('Kornevoi-parol-2026').status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)


class RolePermissionScopeTests(HardeningBase):
    """Область роли — подпись, доступ дают разрешения внутри неё."""

    def assign(self, role):
        return self.api().patch(
            f'/api/permissions/user-profiles/{self.employee.profile.id}/',
            {'role_ids': [role.id]}, format='json')

    def trojan(self):
        role = Role.objects.create(name='С сюрпризом', code='HRD_TROJAN', scope='COMPANY')
        role.permissions.set(Permission.objects.filter(code='VIEW_CLIENT_SYSTEM'))
        return role

    def test_role_with_system_permission_is_not_assigned(self):
        response = self.assign(self.trojan())
        self.assertEqual(response.status_code, 403, response.data)
        self.assertIn('VIEW_CLIENT_SYSTEM', str(response.data))
        self.assertFalse(self.employee.profile.roles.exists())

    def test_own_permission_may_be_passed_on(self):
        # У типового администратора компании есть несколько системных прав
        role = self.trojan()
        self.role.permissions.add(Permission.objects.get(code='VIEW_CLIENT_SYSTEM'))
        self.assertEqual(self.assign(role).status_code, 200)

    def test_company_role_is_assigned(self):
        self.assertEqual(self.assign(self.role).status_code, 200)

    def test_permission_wider_than_role_is_not_added(self):
        role = Role.objects.create(name='Отдел', code='HRD_DEPT', scope='DEPARTMENT')
        url = f'/api/permissions/roles/{role.id}/assign_permissions/'
        for code, expected in (('VIEW_CLIENT_COMPANY', 400), ('VIEW_CLIENT_DEPARTMENT', 200)):
            response = self.api(self.root).post(url, {
                'role_id': role.id, 'permission_ids': [Permission.objects.get(code=code).id], 'action': 'add',
            }, format='json')
            self.assertEqual(response.status_code, expected, response.data)


class PartnerKeyStorageTests(HardeningBase):
    URL = '/api/permissions/partner-api-keys/'

    def create(self):
        response = self.api().post(self.URL, {
            'name': 'Сайт', 'companies': [self.own.id], 'allowed_scopes': ['VIEW_PROJECTS'],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data['key'], PartnerAPIKey.objects.get(pk=response.data['id'])

    def test_database_does_not_contain_the_key(self):
        plaintext, key = self.create()
        stored = ' '.join(str(getattr(key, f.attname)) for f in key._meta.concrete_fields)
        self.assertNotIn(plaintext, stored)
        self.assertEqual(key.key_encrypted, '')
        self.assertEqual(key.key_masked, plaintext[:8] + '***')
        self.assertEqual(key.issued_key, '')
        self.assertEqual(PartnerAPIKey.find_by_key(plaintext), key)

    def test_migration_keeps_issued_keys_working(self):
        from importlib import import_module

        from django.apps import apps

        from .crypto import encrypt_api_key

        plaintext, key = self.create()
        PartnerAPIKey.objects.filter(pk=key.pk).update(
            key_prefix='', key_encrypted=encrypt_api_key(plaintext))
        broken = PartnerAPIKey.objects.create(name='Другой секрет')
        PartnerAPIKey.objects.filter(pk=broken.pk).update(key_prefix='', key_encrypted='мусор')

        import_module('permissions.migrations.0016_partner_key_prefix').keep_prefix_only(apps, None)

        key.refresh_from_db()
        broken.refresh_from_db()
        self.assertEqual((key.key_prefix, key.key_encrypted), (plaintext[:8], ''))
        self.assertEqual((broken.key_prefix, broken.key_encrypted), ('', ''))
        self.assertEqual(PartnerAPIKey.find_by_key(plaintext), key)


class ForeignProjectTests(HardeningBase):
    def create(self, user, company):
        return self.api(user).post(
            '/api/projects/', {'name': 'ЖК', 'address': '-', 'company': company.id}, format='json')

    def test_project_is_created_only_in_own_company(self):
        response = self.create(self.boss, self.foreign)
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(Project.objects.exists())
        self.assertEqual(self.create(self.boss, self.own).status_code, 201)
        self.assertEqual(self.create(self.root, self.foreign).status_code, 201)


class ErrorTextTests(HardeningBase):
    SECRET = 'relation "permissions_userprofile" at /app/secret'

    def test_exception_text_never_reaches_the_user(self):
        for error in (KeyError(self.SECRET), ValueError(self.SECRET), RuntimeError(self.SECRET)):
            self.assertNotIn('secret', import_error_message(error))

    def test_broken_excel_is_explained(self):
        project = Project.objects.create(name='ЖК', address='-', company=self.own)
        building = Building.objects.create(project=project, name='1', floors_count=9)
        url = f'/api/projects/{project.pk}/buildings/{building.pk}/upload-properties/'
        with mock.patch('apps.realty.views.pd.read_excel', side_effect=RuntimeError(self.SECRET)), \
                self.assertLogs('apps.realty.views', 'ERROR') as journal:
            response = self.api().post(url, {'file': SimpleUploadedFile('a.xlsx', b'x')}, format='multipart')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertNotIn('secret', str(response.data))
        # Администратору подробности доступны в журнале
        self.assertIn('secret', '\n'.join(journal.output))

    @override_settings(MAX_UPLOAD_SIZE=10)
    def test_too_large_file_is_refused(self):
        self.assertIn('больше', upload_error(SimpleUploadedFile('a.pdf', b'x' * 11)))
        self.assertIsNone(upload_error(SimpleUploadedFile('a.pdf', b'x' * 10)))


class ClientAccessLogTests(HardeningBase):
    def setUp(self):
        super().setUp()
        self.person = Client.objects.create(full_name='Клиент', company=self.own, created_by=self.boss)

    def test_opening_card_and_files_is_recorded_once(self):
        api = self.api()
        for _ in range(3):
            for url in (f'/api/clients/{self.person.pk}/', f'/api/clients/{self.person.pk}/files/'):
                self.assertEqual(api.get(url, HTTP_X_FORWARDED_FOR='1.1.1.1, 203.0.113.7').status_code, 200)
        rows = ClientAccessLog.objects.filter(client=self.person, user=self.boss)
        self.assertEqual(sorted(rows.values_list('section', flat=True)), ['CARD', 'FILES'])
        self.assertEqual(set(rows.values_list('ip_address', flat=True)), {'203.0.113.7'})

    def test_refused_card_is_not_recorded(self):
        stranger = self.make_user('hrd-stranger', self.foreign, [self.role])
        self.assertEqual(self.api(stranger).get(f'/api/clients/{self.person.pk}/').status_code, 404)
        self.assertFalse(ClientAccessLog.objects.exists())

    def test_journal_failure_does_not_block_the_card(self):
        from django.db import DatabaseError
        with mock.patch('apps.crm.access_log.ClientAccessLog.objects.create', side_effect=DatabaseError):
            self.assertEqual(self.api().get(f'/api/clients/{self.person.pk}/').status_code, 200)


class ProductionSurfaceTests(HardeningBase):
    def test_password_reset_command_is_gone(self):
        self.assertNotIn('reset_passwords', get_commands())

    def test_unencrypted_origin_is_not_trusted(self):
        from django.conf import settings
        self.assertFalse([o for o in settings.CORS_ALLOWED_ORIGINS if o.startswith('http://') and 'dvgroup' in o])

    def test_html_api_is_for_development_only(self):
        from django.conf import settings
        browsable = 'rest_framework.renderers.BrowsableAPIRenderer'
        source = (settings.BASE_DIR / 'real_estate_project' / 'settings.py').read_text(encoding='utf-8')
        self.assertIn(f"*(['{browsable}'] if DEBUG else [])", source)
