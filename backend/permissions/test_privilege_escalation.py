"""
Администратор компании не может выдать больше прав, чем имеет сам.

Проверки читали сырой `request.data`, а записывал сериализатор. В multipart
`request.data.get('role_ids')` — строка «19», и `id__in='19'` проверял роли 1
и 9 вместо девятнадцатой. Поэтому каждая проверка здесь гоняется на всех
способах передать данные, а не только на JSON.
"""

import io

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import Company, PartnerAPIKey, Permission, Role, UserProfile

User = get_user_model()

PROFILES = '/api/permissions/user-profiles/'
ROLES = '/api/permissions/roles/'
KEYS = '/api/permissions/partner-api-keys/'
LOCMEM = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}


class EscalationBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.own = Company.objects.create(name='Своя', code='ESC_OWN')
        cls.foreign = Company.objects.create(name='Чужая', code='ESC_FOREIGN')

        # Роли 1…9 заняты типовыми: номер «сильной» роли должен быть
        # двузначным, иначе разбор строки по цифрам случайно попадёт в неё
        while Role.objects.order_by('-id').first().id < 19:
            number = Role.objects.count()
            Role.objects.create(name=f'Запас {number}', code=f'ESC_FILLER_{number}')
        cls.power = Role.objects.create(name='Полный доступ', code='ESC_POWER', scope='SYSTEM')
        cls.plain = Role.objects.create(name='Обычная', code='ESC_PLAIN', scope='OWN')

        cls.admin_role = Role.objects.create(name='Админ компании', code='ESC_ADMIN', scope='COMPANY')
        cls.admin_role.permissions.set(Permission.objects.filter(
            resource__in=['USER', 'ROLE', 'PARTNER_API_KEY'], scope='COMPANY'))
        cls.boss = cls.make_user('esc-boss', cls.own, [cls.admin_role])
        cls.employee = cls.make_user('esc-employee', cls.own, [])
        cls.root = cls.make_user('esc-root', cls.own, [], system_admin=True)

    @staticmethod
    def make_user(username, company, roles, system_admin=False):
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company
        profile.is_system_admin = system_admin
        profile.save()
        profile.roles.set(roles)
        return User.objects.get(pk=user.pk)

    def api(self, user=None):
        client = APIClient()
        client.force_authenticate(user or self.boss)
        return client


@override_settings(CACHES=LOCMEM)
class RoleAssignmentTests(EscalationBase):
    FORMATS = ('json', 'multipart')

    def test_system_role_is_refused_in_every_content_type(self):
        url = f'{PROFILES}{self.employee.profile.id}/'
        for fmt in self.FORMATS:
            with self.subTest(fmt=fmt):
                response = self.api().patch(url, {'role_ids': [self.power.id]}, format=fmt)
                self.assertEqual(response.status_code, 403, response.data)
                self.assertFalse(self.employee.profile.roles.exists())

    def test_system_role_is_refused_in_urlencoded_form(self):
        response = self.api().patch(
            f'{PROFILES}{self.employee.profile.id}/', f'role_ids={self.power.id}',
            content_type='application/x-www-form-urlencoded')
        self.assertEqual(response.status_code, 403, response.data)
        self.assertFalse(self.employee.profile.roles.exists())

    def test_allowed_role_is_still_assigned(self):
        url = f'{PROFILES}{self.employee.profile.id}/'
        for fmt in self.FORMATS:
            with self.subTest(fmt=fmt):
                self.employee.profile.roles.clear()
                response = self.api().patch(url, {'role_ids': [self.plain.id]}, format=fmt)
                self.assertEqual(response.status_code, 200, response.data)
                self.assertEqual(list(self.employee.profile.roles.all()), [self.plain])

    def test_new_user_does_not_get_system_role(self):
        for fmt in self.FORMATS:
            with self.subTest(fmt=fmt):
                response = self.api().post(f'{PROFILES}create_user/', {
                    'username': f'esc-new-{fmt}', 'password': 'Slozhnyi-parol-2026',
                    'company_id': self.own.id, 'role_ids': [self.power.id],
                }, format=fmt)
                self.assertEqual(response.status_code, 403, response.data)
                self.assertFalse(User.objects.filter(username=f'esc-new-{fmt}').exists())


@override_settings(CACHES=LOCMEM)
class SystemAdminFlagTests(EscalationBase):
    """«yes», «on», «t» сериализатор понимает как «да» — и проверка обязана тоже."""

    TRUTHY = (True, 'true', 'True', '1', 1, 'yes', 'on', 't', 'y')

    def test_flag_cannot_be_granted_with_any_spelling(self):
        url = f'{PROFILES}{self.boss.profile.id}/'
        for value in self.TRUTHY:
            for fmt in ('json', 'multipart'):
                with self.subTest(value=value, fmt=fmt):
                    response = self.api().patch(url, {'is_system_admin': value}, format=fmt)
                    self.assertEqual(response.status_code, 403, response.data)
                    self.assertFalse(UserProfile.objects.get(user=self.boss).is_system_admin)

    def test_new_system_admin_cannot_be_created(self):
        for value in self.TRUTHY:
            with self.subTest(value=value):
                response = self.api().post(f'{PROFILES}create_user/', {
                    'username': 'esc-sys', 'password': 'Slozhnyi-parol-2026',
                    'company_id': self.own.id, 'is_system_admin': value,
                }, format='json')
                self.assertEqual(response.status_code, 403, response.data)
                self.assertFalse(User.objects.filter(username='esc-sys').exists())

    def test_unchanged_flag_does_not_block_editing(self):
        response = self.api().patch(
            f'{PROFILES}{self.employee.profile.id}/',
            {'phone': '+998901112233', 'is_system_admin': 'false'}, format='multipart')
        self.assertEqual(response.status_code, 200, response.data)


@override_settings(CACHES=LOCMEM)
class RoleCompositionTests(EscalationBase):
    def setUp(self):
        self.system_permission = Permission.objects.get(code='EDIT_USER_SYSTEM')
        self.company_permission = Permission.objects.get(code='EDIT_USER_COMPANY')
        self.role = Role.objects.create(name='Роль компании', code='ESC_ROLE', scope='COMPANY')
        self.role.companies.set([self.own])

    def payload(self, code, **extra):
        return {'name': code, 'code': code, 'scope': 'COMPANY',
                'permission_ids': [self.company_permission.id],
                'company_ids': [self.own.id], **extra}

    def test_role_with_wider_permissions_is_not_created(self):
        for fmt in ('json', 'multipart'):
            with self.subTest(fmt=fmt):
                response = self.api().post(ROLES, self.payload(
                    f'ESC_WIDE_{fmt}', scope='SYSTEM',
                    permission_ids=[self.system_permission.id]), format=fmt)
                self.assertEqual(response.status_code, 403, response.data)
                self.assertFalse(Role.objects.filter(code=f'ESC_WIDE_{fmt}').exists())

    def test_role_for_foreign_company_is_not_created(self):
        for fmt in ('json', 'multipart'):
            with self.subTest(fmt=fmt):
                response = self.api().post(ROLES, self.payload(
                    f'ESC_FOR_{fmt}', company_ids=[self.foreign.id]), format=fmt)
                self.assertEqual(response.status_code, 403, response.data)
                self.assertFalse(Role.objects.filter(code=f'ESC_FOR_{fmt}').exists())

    def test_own_role_is_created(self):
        for fmt in ('json', 'multipart'):
            with self.subTest(fmt=fmt):
                response = self.api().post(ROLES, self.payload(f'ESC_OK_{fmt}'), format=fmt)
                self.assertEqual(response.status_code, 201, response.data)
                role = Role.objects.get(code=f'ESC_OK_{fmt}')
                self.assertEqual(list(role.companies.all()), [self.own])

    def check_update(self, companies, expected):
        # Правку объекта роли решает ещё и RolePermission, поэтому автор — сам администратор
        Role.objects.filter(pk=self.role.pk).update(created_by=self.boss)
        before = set(self.role.companies.values_list('id', flat=True))
        response = self.api().patch(
            f'{ROLES}{self.role.id}/', {'company_ids': companies}, format='json')
        self.assertEqual(response.status_code, expected, response.data)
        after = set(self.role.companies.values_list('id', flat=True))
        self.assertEqual(after, set(companies) if expected == 200 else before)

    def test_role_cannot_be_moved_to_foreign_company(self):
        self.check_update([self.own.id, self.foreign.id], 403)

    def test_role_cannot_be_made_systemwide(self):
        self.check_update([], 403)

    def test_unchanged_companies_do_not_block_editing(self):
        self.check_update([self.own.id], 200)

    def test_systemwide_role_keeps_empty_list_on_edit(self):
        # Форма присылает company_ids всегда, в том числе пустым
        self.role.companies.clear()
        self.check_update([], 200)


@override_settings(CACHES=LOCMEM)
class PartnerKeyCompanyTests(EscalationBase):
    def payload(self, **extra):
        return {'name': 'Ключ', 'description': '', 'companies': [self.own.id],
                'allowed_scopes': ['VIEW_PROJECTS'], **extra}

    def make_key(self, *companies):
        key = PartnerAPIKey(name='Готовый', allowed_scopes=['VIEW_PROJECTS'])
        key.set_key('a' * 64)
        key.save()
        key.companies.set(companies)
        return key

    def test_key_for_foreign_company_is_not_issued(self):
        for companies in ([self.foreign.id], [self.own.id, self.foreign.id]):
            with self.subTest(companies=companies):
                response = self.api().post(KEYS, self.payload(companies=companies), format='json')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn('companies', response.data)
                self.assertNotIn('key', response.data)
        self.assertFalse(PartnerAPIKey.objects.exists())

    def test_key_without_companies_is_not_issued(self):
        without = self.payload()
        del without['companies']
        for data in (self.payload(companies=[]), without):
            response = self.api().post(KEYS, data, format='json')
            self.assertEqual(response.status_code, 400, response.data)
            self.assertIn('companies', response.data)

    def test_key_for_own_company_is_issued(self):
        response = self.api().post(KEYS, self.payload(), format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data['key'])

    def test_foreign_company_is_not_added_to_existing_key(self):
        key = self.make_key(self.own)
        response = self.api().patch(
            f'{KEYS}{key.id}/', {'companies': [self.own.id, self.foreign.id]}, format='json')
        self.assertIn(response.status_code, (400, 403), response.data)
        self.assertEqual(list(key.companies.all()), [self.own])

    def test_shared_key_is_not_reissued_by_company_admin(self):
        # Перевыпуск отдаёт ключ открытым текстом — вместе с данными чужой компании
        key = self.make_key(self.own, self.foreign)
        before = key.key_hash
        for request in (
            lambda api: api.post(f'{KEYS}{key.id}/regenerate/'),
            lambda api: api.post(f'{KEYS}{key.id}/toggle_active/'),
            lambda api: api.delete(f'{KEYS}{key.id}/'),
        ):
            self.assertEqual(request(self.api()).status_code, 403)
        key.refresh_from_db()
        self.assertTrue(key.is_active)
        self.assertEqual(key.key_hash, before)

    def test_system_admin_is_not_limited(self):
        response = self.api(self.root).post(
            KEYS, self.payload(companies=[self.own.id, self.foreign.id]), format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(
            self.api(self.root).post(f'{KEYS}{response.data["id"]}/regenerate/').status_code, 200)
