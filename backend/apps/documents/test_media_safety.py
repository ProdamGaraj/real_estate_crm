"""
Загруженный файл не должен исполняться в браузере сотрудника.

Файл клиента с расширением .html открывался по подписанной ссылке как
страница сайта CRM, и его скрипт мог обменять cookie на токен доступа.
Закрыто с двух сторон: такие файлы не принимаются, а если уже лежат на
диске — отдаются только на скачивание.
"""

import io
import os
import shutil
import tempfile
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Client, ClientFile
from apps.deals.models import Booking, Deal
from apps.realty.models import Building, Project, Property
from permissions.models import Company, Permission, Role, UserProfile
from real_estate_project.media_access import build_media_url
from real_estate_project.uploads import INLINE_TYPES, UPLOAD_EXTENSIONS, upload_error

User = get_user_model()
MEDIA_ROOT = tempfile.mkdtemp(prefix='crm-media-safety-')
SCRIPT = b'<html><script>alert(1)</script></html>'
DANGEROUS = ('poc.html', 'poc.HTM', 'poc.xhtml', 'poc.svg', 'poc.xml', 'poc.js', 'poc.mht', 'poc.pdf.html')
ORDINARY = ('скан.pdf', 'паспорт.JPG', 'фото.png', 'акт.docx', 'график.xlsx', 'видео.mp4', 'фото.heic', 'архив.zip')


@override_settings(
    MEDIA_ROOT=MEDIA_ROOT,
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
)
class MediaSafetyTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.company = Company.objects.create(name='Компания', code='SAFE')
        role = Role.objects.create(name='Сотрудник', code='SAFE_ROLE', scope='COMPANY')
        role.permissions.set(Permission.objects.filter(scope='COMPANY'))
        self.user = User.objects.create_user('safe-user', password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.company = self.company
        profile.save()
        profile.roles.set([role])
        self.user = User.objects.get(pk=self.user.pk)
        self.api = APIClient()
        self.api.force_authenticate(self.user)

        project = Project.objects.create(name='ЖК', address='-', company=self.company)
        building = Building.objects.create(project=project, name='1', floors_count=9)
        self.property = Property.objects.create(
            building=building, property_type='APARTMENT', unit_number='1', floor=1,
            area=Decimal('50'), price=Decimal('100000000'))
        self.person = Client.objects.create(
            full_name='Клиент', company=self.company, created_by=self.user)

    def make_deal(self, **extra):
        return Deal.objects.create(
            company=self.company, client=self.person, property=self.property,
            initial_price=Decimal('100000000'), initial_price_per_sqm=Decimal('2000000'),
            contract_number='Б-1', contract_date=timezone.now().date(), created_by=self.user, **extra)

    @staticmethod
    def upload(name, content=SCRIPT):
        return SimpleUploadedFile(name, content)

    # --- загрузка ---------------------------------------------------------

    def test_client_file_accepts_documents_only(self):
        url = f'/api/clients/{self.person.pk}/files/'
        for name in DANGEROUS + ('без-расширения',):
            with self.subTest(name=name):
                response = self.api.post(url, {'file': self.upload(name)}, format='multipart')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn('file', response.data)
        self.assertFalse(ClientFile.objects.exists())
        for name in ORDINARY:
            with self.subTest(name=name):
                response = self.api.post(url, {'file': self.upload(name, b'data')}, format='multipart')
                self.assertEqual(response.status_code, 201, response.data)

    def test_deal_scan_accepts_documents_only(self):
        deal = self.make_deal(status=Deal.DealStatus.CLOSED_WON)
        url = f'/api/deals/{deal.pk}/scans/signed/'
        response = self.api.post(url, {'file': self.upload('scan.html')}, format='multipart')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('.html', response.data['error'])
        response = self.api.post(url, {'file': self.upload('scan.pdf', b'%PDF')}, format='multipart')
        self.assertEqual(response.status_code, 200, response.data)

    def test_deal_form_accepts_documents_only(self):
        deal = self.make_deal()
        response = self.api.patch(f'/api/deals/{deal.pk}/', {
            'signed_document_scan': self.upload('scan.svg')}, format='multipart')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('signed_document_scan', response.data)

    def test_booking_scan_accepts_documents_only(self):
        booking = Booking.objects.create(
            company=self.company, client=self.person, property=self.property,
            created_by=self.user, duration_days=3, price=Decimal('100000000'))
        url = f'/api/bookings/{booking.pk}/scan/'
        self.assertEqual(
            self.api.post(url, {'file': self.upload('b.html')}, format='multipart').status_code, 400)
        self.assertEqual(
            self.api.post(url, {'file': self.upload('b.pdf', b'%PDF')}, format='multipart').status_code, 200)

    def test_termination_takes_a_file_and_not_a_path(self):
        # Путь чужого файла текстом: раньше он привязывался к сделке,
        # и API сам выдавал на него подписанную ссылку
        secret = ClientFile.objects.create(client=self.person, file=self.upload('passport.pdf', b'%PDF'))
        deal = self.make_deal(client_signature_date=timezone.now().date())
        url = f'/api/deals/{deal.pk}/cancel/'
        date = timezone.now().date().isoformat()
        for document in (secret.file.name, self.upload('act.html')):
            response = self.api.post(
                url, {'termination_document_scan': document, 'termination_date': date}, format='multipart')
            self.assertEqual(response.status_code, 400, response.data)
            deal.refresh_from_db()
            self.assertFalse(deal.termination_document_scan)
            self.assertNotEqual(deal.status, Deal.DealStatus.TERMINATED)

        response = self.api.post(url, {
            'termination_document_scan': self.upload('видео.mp4', b'video'), 'termination_date': date,
        }, format='multipart')
        self.assertEqual(response.status_code, 200, response.data)
        deal.refresh_from_db()
        self.assertEqual(deal.status, Deal.DealStatus.TERMINATED)
        self.assertTrue(deal.termination_document_scan.name.startswith('deals/termination_documents/'))

    # --- отдача -----------------------------------------------------------

    def served(self, name, folder='client_files'):
        """Кладёт файл на диск в обход проверок и забирает его по ссылке."""
        path = f'{folder}/{name}'
        os.makedirs(os.path.join(MEDIA_ROOT, folder), exist_ok=True)
        with open(os.path.join(MEDIA_ROOT, path), 'wb') as target:
            target.write(SCRIPT)
        url = build_media_url(ClientFile(file=path).file)
        response = self.client.get(url)
        if response.streaming:
            b''.join(response.streaming_content)
        self.assertEqual(response.status_code, 200, url)
        return response

    def test_dangerous_files_on_disk_are_only_downloaded(self):
        for accel in (True, False):
            # avatars/ — публичный каталог: там та же угроза и нет токена
            for folder in ('client_files', 'avatars'):
                for name in DANGEROUS:
                    with self.subTest(name=name, accel=accel, folder=folder), \
                            override_settings(MEDIA_USE_ACCEL_REDIRECT=accel):
                        response = self.served(name, folder)
                        self.assertEqual(response['Content-Type'], 'application/octet-stream')
                        self.assertTrue(response['Content-Disposition'].startswith('attachment'))
                        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')

    def test_documents_still_open_in_browser(self):
        for accel in (True, False):
            for name, content_type in (('скан.pdf', 'application/pdf'), ('фото.JPG', 'image/jpeg'),
                                       ('видео.mp4', 'video/mp4'), ('call.mp3', 'audio/mpeg')):
                with self.subTest(name=name, accel=accel), \
                        override_settings(MEDIA_USE_ACCEL_REDIRECT=accel):
                    response = self.served(name)
                    self.assertEqual(response['Content-Type'], content_type)
                    self.assertFalse(response['Content-Disposition'].startswith('attachment'))
                    response['Content-Disposition'].encode('ascii')

    def test_office_files_are_downloaded_under_their_name(self):
        response = self.served('akt.docx')
        self.assertEqual(response['Content-Disposition'], 'attachment; filename="akt.docx"')

    def test_lists_contain_nothing_executable(self):
        executable = {'html', 'htm', 'xhtml', 'shtml', 'svg', 'svgz', 'xml', 'xsl', 'js', 'mjs', 'mht', 'mhtml', 'swf'}
        self.assertFalse(executable & set(UPLOAD_EXTENSIONS))
        self.assertFalse([t for t in INLINE_TYPES.values() if 'html' in t or 'xml' in t or 'script' in t])

    def test_every_type_used_in_production_is_accepted(self):
        for extension in ('pdf', 'jpg', 'jpeg', 'png', 'docx', 'xlsx', 'mp4'):
            self.assertIsNone(upload_error(self.upload(f'f.{extension}')), extension)
