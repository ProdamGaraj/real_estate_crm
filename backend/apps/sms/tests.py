"""
SMS: провайдеры, запасной провайдер, отчёты о доставке и права.

Настоящие Eskiz и Play Mobile не вызываются: ``http_request`` подменяется
поддельным сервером, который отвечает так, как отвечают провайдеры по
открытым клиентам.
"""

import io
import json
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.sms.models import SmsGateway, SmsMessage
from apps.sms.providers import EskizProvider, PlayMobileProvider
from apps.sms.services import send_sms, sms_parts, sms_phone
from permissions.models import Company, Permission, Role, UserProfile

User = get_user_model()
HTTP = 'apps.sms.providers.http_request'


def body(payload):
    return json.dumps(payload).encode('utf-8')


class FakeProviders:
    """Поддельные провайдеры: запоминают запросы и отвечают по сценарию."""

    def __init__(self, **overrides):
        self.calls = []
        self.overrides = overrides
        self.logins = 0

    def __call__(self, method, url, *, form=None, json_body=None, headers=None, timeout=None):
        self.calls.append({'method': method, 'url': url, 'form': form, 'json': json_body,
                           'headers': headers or {}})
        for marker, answer in self.overrides.items():
            if marker in url:
                return answer(self) if callable(answer) else answer
        if url.endswith('/auth/login'):
            self.logins += 1
            return 200, body({'message': 'token_generated', 'data': {'token': f'token-{self.logins}'}})
        if url.endswith('/user/get-limit'):
            return 200, body({'status': 'success', 'data': {'balance': 125000}})
        if url.endswith('/message/sms/send'):
            return 200, body({'id': 'e5f1c0de', 'message': 'Waiting for SMS provider', 'status': 'waiting'})
        if url.endswith('/broker-api/send'):
            return 200, b'Request is received'
        return 404, b''

    def to(self, marker):
        return [call for call in self.calls if marker in call['url']]


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class SmsTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.company = Company.objects.create(
            name='Альфа', code='SMS_A', deal_currency='UZS', supported_currencies=['UZS'])
        cls.other_company = Company.objects.create(
            name='Бета', code='SMS_B', deal_currency='UZS', supported_currencies=['UZS'])

    def gateway(self, provider=SmsGateway.Provider.ESKIZ, company=None, priority=0, **fields):
        gateway = SmsGateway(
            company=company or self.company, provider=provider, priority=priority,
            login=fields.pop('login', 'crm@example.uz'),
            sender=fields.pop('sender', '3700' if provider == SmsGateway.Provider.PLAYMOBILE else ''),
            **fields,
        )
        gateway.password = 'secret-pass'
        gateway.callback_url = 'https://crm.example.uz/api/public/sms/key/'
        gateway.save()
        return gateway

    def employee(self, username, company, scope='COMPANY'):
        role = Role.objects.create(name=username, code=username.upper())
        role.permissions.set(Permission.objects.filter(resource='SETTINGS', scope=scope))
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def api(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client


class PhoneAndPartsTests(TestCase):
    def test_uzbek_numbers_in_any_spelling(self):
        for value in ('90 123 45 67', '+998 (90) 123-45-67', '998901234567', '8901234567'):
            self.assertEqual(sms_phone(value), '+998901234567', value)

    def test_foreign_and_broken_numbers_are_refused(self):
        for value in ('+7 916 123 45 67', '12345', '', 'нет номера'):
            with self.assertRaises(ValueError, msg=value):
                sms_phone(value)

    def test_parts_depend_on_alphabet(self):
        self.assertEqual(sms_parts('a' * 160), 1)
        self.assertEqual(sms_parts('a' * 161), 2)
        self.assertEqual(sms_parts('я' * 70), 1)
        self.assertEqual(sms_parts('я' * 71), 2)
        # Узбекская латиница с апострофом — обычный алфавит SMS
        self.assertEqual(sms_parts("To'lov muddati yaqinlashmoqda"), 1)


class EskizTests(SmsTestCase):
    def test_send_logs_in_once_and_remembers_token(self):
        gateway = self.gateway()
        fake = FakeProviders()
        with mock.patch(HTTP, fake):
            first = send_sms(self.company, '90 123 45 67', 'Bu Eskiz dan test')
            second = send_sms(self.company, '901234568', 'Bu Eskiz dan test')

        self.assertEqual(first.status, SmsMessage.Status.SENT)
        self.assertEqual(first.provider_message_id, 'e5f1c0de')
        self.assertEqual(second.status, SmsMessage.Status.SENT)
        self.assertEqual(fake.logins, 1)

        sent = fake.to('/message/sms/send')[0]
        self.assertEqual(sent['form']['mobile_phone'], '998901234567')
        self.assertEqual(sent['form']['from'], '4546')
        self.assertEqual(sent['form']['callback_url'], gateway.callback_url)
        self.assertEqual(sent['headers']['Authorization'], 'Bearer token-1')

        gateway.refresh_from_db()
        # Токен лежит зашифрованным
        self.assertEqual(gateway.token, 'token-1')
        self.assertNotIn('token-1', gateway.token_encrypted)

    def test_local_callback_address_is_not_sent(self):
        gateway = self.gateway()
        gateway.callback_url = 'http://localhost:8000/api/public/sms/key/'
        gateway.save()
        fake = FakeProviders()
        with mock.patch(HTTP, fake):
            send_sms(self.company, '901234567', 'Bu Eskiz dan test')
        self.assertNotIn('callback_url', fake.to('/message/sms/send')[0]['form'])

    def test_expired_token_logs_in_again(self):
        self.gateway()
        attempts = {'send': 0}

        def send(fake):
            attempts['send'] += 1
            if attempts['send'] == 1:
                return 401, body({'message': 'Expired Token'})
            return 200, body({'id': 77, 'status': 'waiting'})

        fake = FakeProviders(**{'/message/sms/send': send})
        with mock.patch(HTTP, fake):
            message = send_sms(self.company, '901234567', 'Bu Eskiz dan test')
        self.assertEqual(message.status, SmsMessage.Status.SENT)
        self.assertEqual(message.provider_message_id, '77')
        self.assertEqual(fake.logins, 2)

    def test_refusal_is_explained_in_eskiz_words(self):
        self.gateway()
        fake = FakeProviders(**{'/message/sms/send': (400, body({
            'status': 'error', 'message': 'Этот смс текст еще не прошел модерацию'}))})
        with mock.patch(HTTP, fake):
            message = send_sms(self.company, '901234567', 'Не одобренный текст')
        self.assertEqual(message.status, SmsMessage.Status.FAILED)
        self.assertIn('не прошел модерацию', message.error)

    def test_wrong_password(self):
        gateway = self.gateway()
        fake = FakeProviders(**{'/auth/login': (401, body({'message': 'Invalid credentials'}))})
        with mock.patch(HTTP, fake):
            message = send_sms(self.company, '901234567', 'Bu Eskiz dan test')
        self.assertEqual(message.status, SmsMessage.Status.FAILED)
        self.assertIn('почту или пароль', message.error)
        gateway.refresh_from_db()
        self.assertIn('почту или пароль', gateway.last_error)

    def test_check_reports_balance_without_sending(self):
        gateway = self.gateway()
        fake = FakeProviders()
        with mock.patch(HTTP, fake):
            info = EskizProvider(gateway).check()
        self.assertIn('125 000', info)
        self.assertEqual(fake.to('/message/sms/send'), [])


class PlayMobileTests(SmsTestCase):
    def test_payload_and_basic_auth(self):
        # Шлюз создаётся в базе и нужен для отправки; переменная не нужна
        self.gateway(SmsGateway.Provider.PLAYMOBILE, api_url='https://send.example.uz')
        fake = FakeProviders()
        with mock.patch(HTTP, fake):
            message = send_sms(self.company, '901234567', "To'lov eslatmasi")

        self.assertEqual(message.status, SmsMessage.Status.SENT)
        call = fake.to('/broker-api/send')[0]
        # Указан только сервер — путь дописывается
        self.assertEqual(call['url'], 'https://send.example.uz/broker-api/send')
        self.assertTrue(call['headers']['Authorization'].startswith('Basic '))
        sms = call['json']['messages'][0]
        self.assertEqual(sms['recipient'], '998901234567')
        self.assertEqual(sms['message-id'], message.provider_message_id)
        self.assertEqual(sms['sms'], {'originator': '3700', 'content': {'text': "To'lov eslatmasi"}})

    def test_error_code_is_translated(self):
        self.gateway(SmsGateway.Provider.PLAYMOBILE)
        fake = FakeProviders(**{'/broker-api/send': (400, body({
            'error-code': 102, 'error-description': 'Account locked'}))})
        with mock.patch(HTTP, fake):
            message = send_sms(self.company, '901234567', 'Текст')
        self.assertEqual(message.status, SmsMessage.Status.FAILED)
        self.assertIn('код 102', message.error)

    def test_check_accepts_validation_error_and_rejects_wrong_login(self):
        gateway = self.gateway(SmsGateway.Provider.PLAYMOBILE)
        with mock.patch(HTTP, FakeProviders(**{'/broker-api/send': (400, body({
                'error-code': 202, 'error-description': 'Empty recipient'}))})):
            self.assertIn('приняты', PlayMobileProvider(gateway).check())
        from apps.sms.providers import SmsProviderError
        with mock.patch(HTTP, FakeProviders(**{'/broker-api/send': (401, b'')})):
            with self.assertRaises(SmsProviderError):
                PlayMobileProvider(gateway).check()


class FailoverTests(SmsTestCase):
    def test_backup_provider_takes_over(self):
        self.gateway(SmsGateway.Provider.ESKIZ, priority=0)
        self.gateway(SmsGateway.Provider.PLAYMOBILE, priority=1)
        fake = FakeProviders(**{'notify.eskiz.uz': (503, b'Service Unavailable')})
        with mock.patch(HTTP, fake):
            message = send_sms(self.company, '901234567', 'Напоминание')

        self.assertEqual(message.status, SmsMessage.Status.SENT)
        self.assertEqual(message.provider, SmsGateway.Provider.PLAYMOBILE)
        # Отказ основного остаётся в журнале
        self.assertIn('Eskiz', message.error)

    def test_disabled_gateway_is_skipped(self):
        self.gateway(SmsGateway.Provider.ESKIZ, priority=0, is_active=False)
        self.gateway(SmsGateway.Provider.PLAYMOBILE, priority=1)
        fake = FakeProviders()
        with mock.patch(HTTP, fake):
            message = send_sms(self.company, '901234567', 'Напоминание')
        self.assertEqual(message.provider, SmsGateway.Provider.PLAYMOBILE)
        self.assertEqual(fake.to('notify.eskiz.uz'), [])

    def test_no_gateways(self):
        message = send_sms(self.company, '901234567', 'Напоминание')
        self.assertEqual(message.status, SmsMessage.Status.FAILED)
        self.assertIn('не подключены', message.error)

    def test_other_company_gateway_is_never_used(self):
        self.gateway(company=self.other_company)
        message = send_sms(self.company, '901234567', 'Напоминание')
        self.assertEqual(message.status, SmsMessage.Status.FAILED)


class DeliveryReportTests(SmsTestCase):
    def setUp(self):
        super().setUp()
        self.eskiz = self.gateway()
        with mock.patch(HTTP, FakeProviders()):
            self.message = send_sms(self.company, '901234567', 'Bu Eskiz dan test')

    def report(self, key=None, **payload):
        return APIClient().post(f'/api/public/sms/{key or self.eskiz.callback_key}/', payload)

    def test_delivered(self):
        response = self.report(message_id='e5f1c0de', status='DELIVRD', phone_number='998901234567')
        self.assertEqual(response.status_code, 200)
        self.message.refresh_from_db()
        self.assertEqual(self.message.status, SmsMessage.Status.DELIVERED)
        self.assertIsNotNone(self.message.delivered_at)

    def test_json_report_and_late_intermediate_status(self):
        APIClient().post(f'/api/public/sms/{self.eskiz.callback_key}/',
                         {'request_id': 'e5f1c0de', 'status': 'EXPIRED'}, format='json')
        self.report(message_id='e5f1c0de', status='ENROUTE')
        self.message.refresh_from_db()
        self.assertEqual(self.message.status, SmsMessage.Status.UNDELIVERED)
        self.assertEqual(self.message.provider_status, 'EXPIRED')

    def test_unknown_key_and_foreign_message(self):
        import uuid
        self.assertEqual(self.report(key=uuid.uuid4(), message_id='e5f1c0de', status='DELIVRD').status_code, 404)
        other = self.gateway(SmsGateway.Provider.PLAYMOBILE)
        # Ключ чужого подключения не трогает сообщения Eskiz
        self.report(key=other.callback_key, message_id='e5f1c0de', status='DELIVRD')
        self.message.refresh_from_db()
        self.assertEqual(self.message.status, SmsMessage.Status.SENT)


class GatewayApiTests(SmsTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.employee('sms_admin', self.company)
        self.stranger = self.employee('sms_stranger', self.other_company)

    def create(self, user=None, **data):
        payload = {'provider': 'ESKIZ', 'login': 'crm@example.uz', 'password': 'secret-pass', **data}
        return self.api(user or self.admin).post('/api/sms-gateways/', payload, format='json')

    def test_create_hides_password_and_remembers_callback(self):
        response = self.create(company=self.other_company.id)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotIn('password', response.data)
        # Администратор компании подключает только свою
        self.assertEqual(response.data['company'], self.company.id)
        self.assertIn('/api/public/sms/', response.data['callback_url'])
        gateway = SmsGateway.objects.get()
        self.assertEqual(gateway.password, 'secret-pass')
        self.assertNotIn('secret-pass', gateway.password_encrypted)

    def test_duplicate_provider_and_playmobile_sender(self):
        self.assertEqual(self.create().status_code, 201)
        duplicate = self.create()
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn('provider', duplicate.data)
        no_sender = self.create(provider='PLAYMOBILE')
        self.assertEqual(no_sender.status_code, 400)
        self.assertIn('sender', no_sender.data)
        self.assertEqual(self.create(provider='PLAYMOBILE', sender='3700').status_code, 201)

    def test_new_gateway_is_backup_and_can_become_primary(self):
        eskiz = self.create().data
        xabar = self.create(provider='PLAYMOBILE', sender='3700').data
        self.assertEqual((eskiz['priority'], xabar['priority']), (0, 1))
        response = self.api(self.admin).post(f"/api/sms-gateways/{xabar['id']}/primary/")
        self.assertEqual(response.status_code, 200)
        priorities = dict(SmsGateway.objects.values_list('provider', 'priority'))
        self.assertEqual(priorities, {'PLAYMOBILE': 0, 'ESKIZ': 1})

    def test_other_company_sees_nothing(self):
        gateway_id = self.create().data['id']
        client = self.api(self.stranger)
        self.assertEqual(client.get('/api/sms-gateways/').data, [])
        self.assertEqual(client.post(f'/api/sms-gateways/{gateway_id}/test/',
                                     {'phone': '901234567', 'text': 'x'}).status_code, 404)

    def test_without_settings_permission(self):
        role = Role.objects.create(name='nobody', code='NOBODY')
        user = User.objects.create_user('sms_nobody', password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = self.company
        profile.save()
        profile.roles.set([role])
        self.assertEqual(self.api(user).get('/api/sms-gateways/').status_code, 403)
        self.assertEqual(self.api(user).get('/api/sms-messages/').status_code, 403)

    def test_check_and_test_send(self):
        gateway_id = self.create().data['id']
        client = self.api(self.admin)
        with mock.patch(HTTP, FakeProviders()):
            checked = client.post(f'/api/sms-gateways/{gateway_id}/check/')
            sent = client.post(f'/api/sms-gateways/{gateway_id}/test/',
                               {'phone': '+998 90 123 45 67', 'text': 'Bu Eskiz dan test'})
        self.assertEqual(checked.status_code, 200)
        self.assertIn('баланс', checked.data['last_check_info'])
        self.assertEqual(sent.status_code, 200, sent.data)
        self.assertEqual(sent.data['status'], 'SENT')
        self.assertEqual(sent.data['purpose'], 'TEST')

        log = client.get('/api/sms-messages/')
        self.assertEqual(len(log.data), 1)
        self.assertEqual(log.data[0]['phone'], '+998901234567')
        self.assertEqual(self.api(self.stranger).get('/api/sms-messages/').data, [])

    def test_bad_phone_and_failed_check(self):
        gateway_id = self.create().data['id']
        client = self.api(self.admin)
        bad = client.post(f'/api/sms-gateways/{gateway_id}/test/', {'phone': '12345', 'text': 'x'})
        self.assertEqual(bad.status_code, 400)
        with mock.patch(HTTP, FakeProviders(**{'/auth/login': (401, b'{}')})):
            failed = client.post(f'/api/sms-gateways/{gateway_id}/check/')
        self.assertEqual(failed.status_code, 400)
        self.assertIn('почту или пароль', failed.data['detail'])
        self.assertIn('почту или пароль', SmsGateway.objects.get().last_error)

    def test_changing_password_drops_token(self):
        gateway_id = self.create().data['id']
        gateway = SmsGateway.objects.get()
        gateway.token = 'old-token'
        gateway.save()
        self.api(self.admin).patch(f'/api/sms-gateways/{gateway_id}/', {'password': 'new-pass'}, format='json')
        gateway.refresh_from_db()
        self.assertEqual(gateway.token, '')
        self.assertEqual(gateway.password, 'new-pass')
        # Пустой пароль при правке — оставить прежний
        self.api(self.admin).patch(f'/api/sms-gateways/{gateway_id}/', {'password': '', 'sender': 'DVGROUP'},
                                   format='json')
        gateway.refresh_from_db()
        self.assertEqual((gateway.password, gateway.sender), ('new-pass', 'DVGROUP'))
