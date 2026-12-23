"""
Раздел «Учебник».

Проверяется главное: учебники открыты всем, документы — только по праву, и
прочитать через раздел посторонний файл нельзя. Файлы берутся настоящие, из
каталога docs: заодно видно, что ни один документ каталога не потерялся.
"""

import io
import re
from pathlib import Path
from unittest import skipUnless
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from permissions.models import Company, Permission, Role, UserProfile

from . import catalog

User = get_user_model()
LOCAL_CACHE = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
DOCS = Path(settings.HANDBOOK_DIR)
REPOSITORY = DOCS.parent


@skipUnless(DOCS.is_dir(), 'каталог docs не подключён')
@override_settings(CACHES=LOCAL_CACHE)
class HandbookAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.company = Company.objects.create(name='Андижан', code='HB_A')
        cls.manager = cls.make_user('manager', Role.objects.get(code='MANAGER'))
        cls.reader_role = Role.objects.create(name='Читатель', code='HB_READER', scope='COMPANY')
        cls.reader_role.permissions.set(Permission.objects.filter(code='VIEW_DOCUMENTATION_COMPANY'))
        cls.reader = cls.make_user('reader', cls.reader_role)

    @classmethod
    def make_user(cls, username, role):
        user = User.objects.create_user(username, password='x')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = cls.company
        profile.is_active = True
        profile.save()
        profile.roles.set([role])
        return user

    @staticmethod
    def client_for(user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def file_url(self, user=None, document='gost-01', extension='pdf'):
        data = self.client_for(user or self.reader).get('/api/handbook/').data
        files = next(item for item in data['documents'] if item['id'] == document)['files']
        return '/api/' + next(item for item in files if item['type'] == extension)['url']

    def test_tutorials_are_open_to_everyone_signed_in(self):
        client = self.client_for(self.manager)
        data = client.get('/api/handbook/').data
        self.assertEqual([item['id'] for item in data['tutorials']], list(catalog.TUTORIALS))
        for item in data['tutorials']:
            self.assertEqual(set(item['languages']), {'ru', 'uz'})
            for language in item['languages']:
                url = f"/api/handbook/tutorials/{item['id']}/{language}/"
                self.assertIn('<section class="ch"', client.get(url).data['html'])
                self.assertEqual(client.get(f'{url}file/').status_code, 200)

    def test_anonymous_gets_nothing(self):
        for url in ('/api/handbook/', '/api/handbook/tutorials/manager/ru/',
                    '/api/handbook/tutorials/manager/ru/file/'):
            self.assertEqual(APIClient().get(url).status_code, 401, url)

    def test_documents_need_permission(self):
        data = self.client_for(self.manager).get('/api/handbook/').data
        self.assertFalse(data['can_view_documents'])
        self.assertEqual(data['documents'], [])

        data = self.client_for(self.reader).get('/api/handbook/').data
        self.assertTrue(data['can_view_documents'])
        self.assertEqual([item['id'] for item in data['documents']], list(catalog.DOCUMENTS))
        for item in data['documents']:
            self.assertEqual([file['type'] for file in item['files']], list(catalog.DOCUMENTS[item['id']].files))

    def test_file_opens_by_link_without_login_header(self):
        response = APIClient().get(self.file_url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response['Content-Disposition'].startswith('inline'))
        self.assertTrue(b''.join(response.streaming_content).startswith(b'%PDF'))

        response = APIClient().get(f'{self.file_url()}&download=1')
        self.assertTrue(response['Content-Disposition'].startswith('attachment'))

    def test_link_does_not_fit_another_document(self):
        query = urlsplit(self.file_url()).query
        for path in ('gost-02.pdf', 'gost-01.docx'):
            self.assertEqual(APIClient().get(f'/api/handbook/documents/{path}?{query}').status_code, 403)
        self.assertEqual(APIClient().get('/api/handbook/documents/gost-01.pdf').status_code, 403)
        self.assertEqual(APIClient().get('/api/handbook/documents/gost-01.pdf?token=x:y:z').status_code, 403)

    def test_link_stops_working_when_permission_is_taken_away(self):
        url = self.file_url()
        self.reader.profile.roles.clear()
        self.assertEqual(APIClient().get(url).status_code, 403)

    def test_unknown_names_are_not_found(self):
        client = self.client_for(self.reader)
        for url in ('/api/handbook/tutorials/audit/ru/', '/api/handbook/tutorials/manager/en/',
                    '/api/handbook/tutorials/..%2F..%2Fbackend/ru/'):
            self.assertEqual(client.get(url).status_code, 404, url)

    def test_scope_makes_no_difference(self):
        """В форме роли у раздела одна галочка: право действует на любом уровне."""
        for scope in ('OWN', 'DEPARTMENT', 'COMPANY', 'SYSTEM'):
            role = Role.objects.create(name=scope, code=f'HB_{scope}', scope='COMPANY')
            role.permissions.set(Permission.objects.filter(code=f'VIEW_DOCUMENTATION_{scope}'))
            self.assertEqual(role.permissions.count(), 1, scope)
            user = self.make_user(f'reader-{scope}', role)
            self.assertTrue(self.client_for(user).get('/api/handbook/').data['can_view_documents'], scope)

    def test_only_view_is_offered(self):
        actions = set(Permission.objects.filter(resource='DOCUMENTATION').values_list('action', flat=True))
        self.assertEqual(actions, {'VIEW'})


@skipUnless(DOCS.is_dir(), 'каталог docs не подключён')
class HandbookFilesTests(SimpleTestCase):
    def test_chapters_match_in_both_languages(self):
        """Кнопка «?» ведёт в ту же главу, на каком бы языке ни читали."""
        for item in catalog.tutorial_list():
            ru, uz = ([(chapter['id'], chapter['routes']) for chapter in item['languages'][language]]
                      for language in ('ru', 'uz'))
            self.assertEqual(ru, uz, item['id'])
            source = catalog.tutorial_source(item['id'], 'ru').read_text(encoding='utf-8')
            self.assertEqual(len(ru), len(re.findall('<section class="ch"', source)), item['id'])

    def test_technical_documents_are_fresh_copies(self):
        """Поправили исходник — пересоберите документацию: bash docs/_src/build.sh."""
        sources = {'pbx.md': 'pbx/README.md', 'calls.md': 'backend/apps/calls/README.md',
                   'nginx.md': 'nginx/README.md', 'gost.md': 'docs/gost/README.md'}
        for copy, source in sources.items():
            if not (REPOSITORY / source).is_file():
                self.skipTest('исходники недоступны')
            self.assertEqual((DOCS / 'tech' / copy).read_text(encoding='utf-8'),
                             (REPOSITORY / source).read_text(encoding='utf-8'), copy)
