"""Восстановление пароля по почте — единственное письмо, которое шлёт CRM."""

import re
from datetime import datetime, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import UserProfile

User = get_user_model()
URL = '/api/permissions/auth/password-reset/'


@override_settings(
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
    FRONTEND_URL='https://crm.example', DEFAULT_FROM_EMAIL='robot@example.com',
)
class PasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        limit = mock.patch('permissions.throttles.LoginRateThrottle.allow_request', return_value=True)
        limit.start()
        self.addCleanup(limit.stop)
        self.api = APIClient()
        self.user = self.make_user('ivanov', 'ivanov@example.com')

    @staticmethod
    def make_user(username, email):
        user = User.objects.create_user(username, email=email, password='Staryi-parol-2026')
        UserProfile.objects.get_or_create(user=user)
        return user

    def ask(self, email):
        response = self.api.post(URL, {'email': email}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def link(self, message):
        return re.search(r'https://crm\.example/reset-password/([^/\s]+)/(\S+)', message.body).groups()

    def confirm(self, uid, token, password='Novyi-parol-2026'):
        return self.api.post(f'{URL}confirm/', {'uid': uid, 'token': token, 'new_password': password},
                             format='json').status_code

    def test_letter_changes_the_password_once(self):
        self.ask('ivanov@example.com')
        self.assertEqual(mail.outbox[0].to, ['ivanov@example.com'])
        self.assertIn('ivanov', mail.outbox[0].body)
        link = self.link(mail.outbox[0])
        self.assertEqual(self.confirm(*link), 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Novyi-parol-2026'))
        self.assertEqual(self.confirm(*link, 'Drugoi-parol-2026'), 400)

    def test_letter_case_and_spaces_do_not_matter(self):
        self.ask(' Ivanov@Example.COM ')
        self.assertEqual(len(mail.outbox), 1)
        # Письмо уходит на адрес из карточки, а не на введённый
        self.assertEqual(mail.outbox[0].to, ['ivanov@example.com'])

    def test_shared_address_gets_a_letter_per_account(self):
        self.make_user('petrov', 'IVANOV@example.com')
        self.ask('ivanov@example.com')
        self.assertEqual(len(mail.outbox), 2)
        self.assertIn('petrov', mail.outbox[1].body)

    def test_unknown_and_dismissed_people_get_nothing(self):
        known = self.ask('ivanov@example.com')
        mail.outbox.clear()
        UserProfile.objects.filter(user=self.user).update(is_active=False)
        self.make_user('no-mail', '')
        for email in ('ivanov@example.com', 'nobody@example.com'):
            self.assertEqual(self.ask(email), known)
        self.assertEqual(self.api.post(URL, {'email': '  '}, format='json').status_code, 400)
        self.assertFalse(mail.outbox)

    def test_link_lives_as_long_as_promised(self):
        self.ask('ivanov@example.com')
        self.assertIn('в часах: 24', mail.outbox[0].body)
        link = self.link(mail.outbox[0])
        generator = 'django.contrib.auth.tokens.PasswordResetTokenGenerator._now'
        with mock.patch(generator, return_value=datetime.now() + timedelta(hours=25)):
            self.assertEqual(self.confirm(*link), 400)
        with mock.patch(generator, return_value=datetime.now() + timedelta(hours=23)):
            self.assertEqual(self.confirm(*link), 200)

    def test_mail_server_failure_is_logged_and_hidden(self):
        with mock.patch('permissions.auth_views.send_mail', side_effect=OSError('smtp down')), \
                self.assertLogs('permissions.auth_views', 'ERROR'):
            self.assertNotIn('smtp', str(self.ask('ivanov@example.com')))
