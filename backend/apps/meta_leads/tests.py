"""
Приём лидов из рекламы Meta.

Сеть подменена, остальное настоящее: подпись уведомления, очередь,
создание клиента и заявки, права. Закреплены решения, ошибка в которых
стоила бы потерянного или чужого лида:

1. уведомление без верной подписи не принимается;
2. лид сохраняется до запроса данных и не пропадает, если Meta недоступна;
3. повторное уведомление не создаёт вторую заявку;
4. заявку видит назначенный менеджер со стандартными правами;
5. секреты не отдаются наружу, чужая компания недоступна.
"""

import hashlib
import hmac
import io
import json
import urllib.error
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Application, Client, ClientPhoneNumber
from apps.distribution.models import DistributionGroup, Shift
from apps.meta_leads import graph
from apps.meta_leads.graph import MetaGraphClient, MetaGraphError
from apps.meta_leads.models import MetaLead, MetaLeadSource
from apps.meta_leads.parsing import as_phone, parse_answers
from apps.meta_leads.services import MAX_ATTEMPTS, connect_page
from permissions.models import Company, PartnerAPIKey, Permission, Role, UserProfile

User = get_user_model()

SECRET = 'app-secret-value'
LOCAL_CACHE = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}


def lead_data(phone='+998901112233', name='Aziz Karimov', **extra):
    return {
        'id': '1', 'created_time': '2026-12-15T08:49:14+0000',
        'campaign_name': 'Yangi bino', 'ad_name': 'Video 1',
        'field_data': [
            {'name': 'full_name', 'values': [name]},
            {'name': 'phone_number', 'values': [phone]},
            {'name': 'qaysi_kvartira_kerak?', 'values': ['2 xonali']},
        ],
        **extra,
    }


class FakeGraph:
    """Отвечает вместо Meta. ``leads`` — данные или исключение по номеру объекта."""

    def __init__(self):
        self.default = lead_data()
        self.leads = {}
        self.calls = []

    def __call__(self, client, method, path, **params):
        self.calls.append((method, path, params, client.access_token))
        answer = self.leads.get(path, self.default)
        if isinstance(answer, Exception):
            raise answer
        return answer


@override_settings(CACHES=LOCAL_CACHE)
class MetaLeadsBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.company = Company.objects.create(name='Первая', code='ONE')
        cls.other = Company.objects.create(name='Вторая', code='TWO')
        cls.manager_role = Role.objects.get(code='MANAGER')
        cls.anna = cls.make_user('anna', cls.company, cls.manager_role)
        cls.bek = cls.make_user('bek', cls.company, cls.manager_role)
        cls.admin_role = Role.objects.create(name='Настройщик', code='INTEGRATOR', scope='COMPANY')
        cls.admin_role.permissions.set(
            Permission.objects.filter(resource='PARTNER_API_KEY', scope='COMPANY'))
        cls.boss = cls.make_user('boss', cls.company, cls.admin_role)
        cls.foreign_boss = cls.make_user('foreign', cls.other, cls.admin_role)

    @staticmethod
    def make_user(username, company, role):
        user = User.objects.create_user(username, password='x', first_name=username.title())
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company
        profile.is_active = True
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def setUp(self):
        self.source = self.make_source(self.company, '111', [self.anna, self.bek])
        self.graph = FakeGraph()
        patcher = mock.patch.object(MetaGraphClient, '_call', autospec=True, side_effect=self.graph)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def make_source(company, page_id, assignees=(), secret=SECRET):
        source = MetaLeadSource(company=company, name='Instagram', page_id=page_id)
        source.app_secret = secret
        source.access_token = 'token-value'
        source.save()
        if assignees:
            # Кому достаются лиды, решает очередь компании: менеджеры — в её
            # группе и на смене
            group, _ = DistributionGroup.objects.get_or_create(
                company=company, name='Все заявки', defaults={'order': 1})
            group.participants.add(*assignees)
            for user in assignees:
                Shift.objects.update_or_create(
                    user=user, defaults={'date': timezone.localdate(), 'started_at': timezone.now()})
        return source

    def api(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def payload(self, *lead_ids, page_id='111'):
        return {'object': 'page', 'entry': [{
            'id': page_id, 'time': 1, 'changes': [
                # Meta присылает номера числами
                {'field': 'leadgen', 'value': {
                    'leadgen_id': int(i), 'page_id': int(page_id), 'form_id': 5, 'ad_id': 6,
                    'created_time': 1}} for i in lead_ids],
        }]}

    def notify(self, payload, secret=SECRET):
        body = json.dumps(payload).encode()
        signature = 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return self.client.post(
            f'/api/public/meta/{self.source.webhook_key}/', data=body,
            content_type='application/json', headers={'X-Hub-Signature-256': signature})


class WebhookTests(MetaLeadsBase):
    def url(self):
        return f'/api/public/meta/{self.source.webhook_key}/'

    def test_meta_confirms_address_with_verify_token(self):
        response = self.client.get(self.url(), {
            'hub.mode': 'subscribe', 'hub.challenge': '1158201444',
            'hub.verify_token': self.source.verify_token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'1158201444')
        self.assertTrue(response['Content-Type'].startswith('text/plain'))
        self.source.refresh_from_db()
        self.assertIsNotNone(self.source.verified_at)

    def test_wrong_verify_token_is_refused(self):
        response = self.client.get(self.url(), {
            'hub.mode': 'subscribe', 'hub.challenge': '1', 'hub.verify_token': 'нет'})
        self.assertEqual(response.status_code, 403)
        self.source.refresh_from_db()
        self.assertIsNone(self.source.verified_at)

    def test_unknown_address_is_404(self):
        response = self.client.get('/api/public/meta/00000000-0000-4000-8000-000000000000/')
        self.assertEqual(response.status_code, 404)

    def test_forged_notification_is_refused(self):
        body = json.dumps(self.payload('1')).encode()
        for signature in ('', 'sha256=', 'sha256=' + '0' * 64, 'sha1=abc', 'sha256=\xe6\xe6'):
            with self.subTest(signature=signature):
                response = self.client.generic(
                    'POST', self.url(), body, content_type='application/json',
                    HTTP_X_HUB_SIGNATURE_256=signature)
                self.assertEqual(response.status_code, 403)
        self.assertEqual(self.notify(self.payload('1'), secret='чужой').status_code, 403)
        self.assertFalse(MetaLead.objects.exists())
        self.assertEqual(self.graph.calls, [])

    def test_lead_becomes_application(self):
        self.assertEqual(self.notify(self.payload('777')).status_code, 200)

        application = Application.objects.get()
        self.assertEqual(application.company, self.company)
        self.assertEqual(application.status, 'NEW')
        self.assertEqual(application.source, 'SOCIAL_MEDIA')
        self.assertEqual(application.precise_source.name, 'Yangi bino')
        self.assertEqual(application.client.full_name, 'Aziz Karimov')
        self.assertEqual(application.client.phone_numbers.get().phone_number, '+998901112233')
        self.assertIn('Объявление: Video 1', application.notes)
        self.assertIn('Оставил заявку: 15.12.2026', application.notes)
        self.assertIn('qaysi kvartira kerak?: 2 xonali', application.notes)
        lead = MetaLead.objects.get()
        self.assertEqual((lead.status, lead.leadgen_id, lead.application), ('DONE', '777', application))

    def test_platform_becomes_the_source(self):
        for number, (platform, name) in enumerate((('ig', 'Instagram'), ('fb', 'Facebook'), ('', None)), start=1):
            self.graph.leads[str(number)] = lead_data(phone=f'+99890111220{number}', platform=platform)
            self.notify(self.payload(str(number)))
            application = MetaLead.objects.get(leadgen_id=str(number)).application
            with self.subTest(platform=platform):
                self.assertEqual(getattr(application.lead_source, 'name', None), name)
                self.assertEqual(application.source, 'SOCIAL_MEDIA')

    def test_hidden_utm_fields_are_labels_not_answers(self):
        data = lead_data(platform='fb')
        data['field_data'] += [{'name': 'utm_source', 'values': ['ig']},
                               {'name': 'utm_content', 'values': ['video_1']}]
        self.graph.default = data
        self.notify(self.payload('1'))
        application = Application.objects.get()
        self.assertEqual(application.lead_source.name, 'Instagram')
        self.assertEqual((application.utm_source, application.utm_content), ('ig', 'video_1'))
        self.assertNotIn('utm', application.notes)

    def test_repeated_notification_creates_nothing(self):
        self.notify(self.payload('777'))
        self.notify(self.payload('777'))
        self.assertEqual(MetaLead.objects.count(), 1)
        self.assertEqual(Application.objects.count(), 1)
        # Повтор уведомления не дописывает заявку и не раздаёт её второй раз
        actions = list(Application.objects.get().logs.values_list('action', flat=True))
        self.assertEqual(sum(action.startswith('Заявка создана') for action in actions), 1)
        self.assertEqual(sum(action.startswith('Распределение') for action in actions), 1)
        self.assertFalse(any(action.startswith('Повторное') for action in actions))

    def test_same_person_twice_in_a_day_is_one_application(self):
        self.notify(self.payload('1'))
        self.notify(self.payload('2'))
        self.assertEqual(MetaLead.objects.filter(status='DONE').count(), 2)
        self.assertEqual(Application.objects.count(), 1)

    def test_batch_is_processed_one_by_one(self):
        for n in range(1, 4):
            self.graph.leads[str(n)] = lead_data(phone=f'+99890111220{n}')
        self.notify(self.payload('1', '2', '3'))
        self.assertEqual(Application.objects.count(), 3)

    def test_lead_without_phone_is_visible_but_not_an_application(self):
        self.graph.default = lead_data(phone='<test lead: dummy data for phone_number>')
        self.assertEqual(self.notify(self.payload('1')).status_code, 200)
        lead = MetaLead.objects.get()
        self.assertEqual(lead.status, 'SKIPPED')
        self.assertTrue(lead.error)
        self.assertFalse(Application.objects.exists())

    def test_unknown_and_disabled_pages_are_ignored(self):
        # Кнопка Test в кабинете Meta присылает вымышленную страницу
        self.assertEqual(self.notify(self.payload('1', page_id='444444444444')).status_code, 200)
        MetaLeadSource.objects.update(is_active=False)
        self.assertEqual(self.notify(self.payload('2')).status_code, 200)
        self.assertFalse(MetaLead.objects.exists())
        self.source.refresh_from_db()
        self.assertIsNotNone(self.source.last_event_at)

    def test_second_page_of_same_company_arrives_by_the_same_address(self):
        second = self.make_source(self.company, '222')
        self.notify(self.payload('1', page_id='222'))
        self.assertEqual(MetaLead.objects.get().source, second)

    def test_address_confirmed_once_covers_all_pages_of_the_app(self):
        second = self.make_source(self.company, '222')
        another_app = self.make_source(self.company, '333', secret='другое приложение')
        foreign = self.make_source(self.other, '444')
        self.client.get(self.url(), {
            'hub.mode': 'subscribe', 'hub.challenge': '1', 'hub.verify_token': self.source.verify_token})
        third = self.make_source(self.company, '555')
        connect_page(third)
        connect_page(another_app)
        for source, confirmed in ((self.source, True), (second, True), (third, True),
                                  (another_app, False), (foreign, False)):
            with self.subTest(page=source.page_id):
                source.refresh_from_db()
                self.assertEqual(source.verified_at is not None, confirmed)

    def test_company_cannot_inject_lead_into_another(self):
        self.make_source(self.other, '333', secret='другой секрет')
        self.notify(self.payload('1', page_id='333'))
        self.assertFalse(MetaLead.objects.exists())

    def test_odd_payloads_do_not_break_the_endpoint(self):
        for payload in ([], 'x', {'object': 'page'}, {'object': 'page', 'entry': [1, {'changes': 'x'}]},
                        {'object': 'page', 'entry': [{'id': '111', 'changes': [
                            {'field': 'leadgen', 'value': None},
                            {'field': 'leadgen', 'value': {'leadgen_id': '../me', 'page_id': 111}},
                            {'field': 'feed', 'value': {'leadgen_id': 5, 'page_id': 111}}]}]}):
            with self.subTest(payload=payload):
                self.assertEqual(self.notify(payload).status_code, 200)
        self.assertFalse(MetaLead.objects.exists())


class RetryTests(MetaLeadsBase):
    def run_queue(self):
        MetaLead.objects.filter(status='PENDING').update(next_attempt_at=timezone.now())
        call_command('process_meta_leads', stdout=io.StringIO())

    def test_lead_survives_meta_outage(self):
        self.graph.default = MetaGraphError('Meta не отвечает', unavailable=True)
        self.assertEqual(self.notify(self.payload('1', '2', '3')).status_code, 200)
        self.assertEqual(MetaLead.objects.filter(status='PENDING').count(), 3)
        # После первого отказа остальные ждут планировщика, а не таймаутов
        self.assertEqual(len(self.graph.calls), 1)
        self.source.refresh_from_db()
        self.assertIn('не отвечает', self.source.last_error)

        self.graph.default = lead_data()
        self.run_queue()
        self.assertEqual(MetaLead.objects.filter(status='DONE').count(), 3)
        self.assertEqual(Application.objects.count(), 1)
        self.source.refresh_from_db()
        self.assertEqual(self.source.last_error, '')

    def test_postponed_lead_waits_for_its_time(self):
        self.graph.default = MetaGraphError('токен', code=190)
        self.notify(self.payload('1'))
        before = len(self.graph.calls)
        call_command('process_meta_leads', stdout=io.StringIO())
        self.assertEqual(len(self.graph.calls), before)

    def test_internal_failure_keeps_the_lead(self):
        with mock.patch('apps.meta_leads.services.register_lead', side_effect=RuntimeError('сбой')), \
                self.assertLogs('apps.meta_leads', level='ERROR'):
            self.assertEqual(self.notify(self.payload('1')).status_code, 200)
        self.assertEqual(MetaLead.objects.get().status, 'PENDING')
        self.run_queue()
        self.assertEqual(Application.objects.count(), 1)

    def test_given_up_lead_returns_after_reconnect(self):
        self.graph.default = MetaGraphError('токен', code=190)
        self.notify(self.payload('1'))
        MetaLead.objects.update(attempts=MAX_ATTEMPTS - 1)
        self.run_queue()
        self.assertEqual(MetaLead.objects.get().status, 'FAILED')

        self.graph.default = lead_data()
        self.graph.leads['111'] = {'id': '111', 'name': 'ЖК', 'access_token': 'page-token'}
        connect_page(self.source)
        call_command('process_meta_leads', stdout=io.StringIO())
        self.assertEqual(MetaLead.objects.get().status, 'DONE')
        self.assertEqual(self.graph.calls[-1][3], 'page-token')


class AssignmentTests(MetaLeadsBase):
    def send(self, number, phone):
        self.graph.leads[str(number)] = lead_data(phone=phone)
        self.notify(self.payload(str(number)))
        return MetaLead.objects.get(leadgen_id=str(number)).application

    def test_leads_go_round(self):
        authors = [self.send(n, f'+99890111220{n}').created_by for n in range(1, 5)]
        self.assertEqual(authors, [self.anna, self.bek, self.anna, self.bek])

    def test_default_manager_sees_and_edits_own_lead_only(self):
        application = self.send(1, '+998901112201')
        self.assertEqual(application.created_by, self.anna)
        url = f'/api/applications/{application.pk}/'
        self.assertEqual(self.api(self.anna).get(url).status_code, 200)
        self.assertEqual(
            self.api(self.anna).patch(url, {'status': 'IN_PROGRESS'}, format='json').status_code, 200)
        self.assertEqual(self.api(self.bek).get(url).status_code, 404)

    def test_known_client_stays_with_his_manager(self):
        client = Client.objects.create(full_name='Иванов Иван', company=self.company)
        ClientPhoneNumber.objects.create(client=client, phone_number='901112233')
        Application.objects.create(client=client, company=self.company, source='CALL', created_by=self.bek)

        application = self.send(1, '+998901112233')
        self.assertEqual(application.client, client)
        self.assertEqual(application.created_by, self.bek)
        client.refresh_from_db()
        self.assertEqual(client.full_name, 'Иванов Иван')
        # Очередь при этом не сдвинулась
        self.assertEqual(self.send(2, '+998901112202').created_by, self.anna)

    def test_client_of_another_company_is_not_touched(self):
        stranger = Client.objects.create(full_name='Чужой', company=self.other)
        ClientPhoneNumber.objects.create(client=stranger, phone_number='+998901112233')
        self.assertNotEqual(self.send(1, '+998901112233').client, stranger)

    def test_dismissed_manager_is_skipped(self):
        UserProfile.objects.filter(user=self.anna).update(is_active=False)
        self.assertEqual(self.send(1, '+998901112201').created_by, self.bek)
        self.assertEqual(self.send(2, '+998901112202').created_by, self.bek)

    def test_nobody_selected_leaves_lead_without_author(self):
        DistributionGroup.objects.filter(company=self.company).delete()
        self.assertIsNone(self.send(1, '+998901112201').created_by)


class SettingsApiTests(MetaLeadsBase):
    url = '/api/meta-lead-sources/'

    def body(self, **extra):
        return {'name': 'Реклама', 'page_id': '999', 'app_secret': 's3cret-app',
                'access_token': 't0ken-user', **extra}

    def test_secrets_are_encrypted_and_never_returned(self):
        response = self.api(self.boss).post(self.url, self.body(), format='json')
        self.assertEqual(response.status_code, 201, response.data)
        source = MetaLeadSource.objects.get(page_id='999')
        self.assertEqual((source.app_secret, source.access_token), ('s3cret-app', 't0ken-user'))
        self.assertNotIn('s3cret-app', source.app_secret_encrypted)
        self.assertEqual(source.company, self.company)
        self.assertEqual(source.created_by, self.boss)

        text = json.dumps(response.json()) + self.api(self.boss).get(self.url).content.decode()
        for secret in ('s3cret-app', 't0ken-user', source.app_secret_encrypted):
            self.assertNotIn(secret, text)
        self.assertIn(f'/api/public/meta/{source.webhook_key}/', response.data['callback_url'])

    def test_empty_secret_on_edit_keeps_the_old_one(self):
        self.source.page_token = 'page'
        self.source.subscribed_at = timezone.now()
        self.source.save()
        url = f'{self.url}{self.source.pk}/'
        api = self.api(self.boss)
        self.assertEqual(api.patch(url, {'name': 'Новое', 'app_secret': ''}, format='json').status_code, 200)
        self.source.refresh_from_db()
        self.assertEqual((self.source.app_secret, self.source.page_token), (SECRET, 'page'))
        self.assertIsNotNone(self.source.subscribed_at)

        self.assertEqual(api.patch(url, {'access_token': 'new'}, format='json').status_code, 200)
        self.source.refresh_from_db()
        self.assertEqual(self.source.page_token, 'new')
        self.assertIsNone(self.source.subscribed_at)

    def test_required_and_invalid_fields(self):
        api = self.api(self.boss)
        for patch, field in (
            ({'app_secret': ''}, 'app_secret'), ({'access_token': ' '}, 'access_token'),
            ({'page_id': 'my.page'}, 'page_id'), ({'page_id': '111'}, 'page_id'),
        ):
            with self.subTest(patch=patch):
                response = api.post(self.url, self.body(**patch), format='json')
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.data)

    def test_company_admin_cannot_bind_page_to_another_company(self):
        response = self.api(self.boss).post(self.url, self.body(company=self.other.pk), format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(MetaLeadSource.objects.get(page_id='999').company, self.company)

        self.api(self.boss).patch(f'{self.url}{self.source.pk}/', {'company': self.other.pk}, format='json')
        self.source.refresh_from_db()
        self.assertEqual(self.source.company, self.company)

    def test_other_company_and_manager_have_no_access(self):
        detail = f'{self.url}{self.source.pk}/'
        foreign = self.api(self.foreign_boss)
        self.assertEqual(foreign.get(self.url).data, [])
        for response in (foreign.get(detail), foreign.patch(detail, {'name': 'x'}, format='json'),
                         foreign.delete(detail), foreign.post(f'{detail}connect/'),
                         foreign.get(f'{detail}leads/')):
            self.assertEqual(response.status_code, 404)
        self.assertEqual(self.api(self.anna).get(self.url).status_code, 403)
        self.assertEqual(APIClient().get(self.url).status_code, 401)

    def test_connect_subscribes_page_with_its_own_token(self):
        self.graph.leads['111'] = {'id': '111', 'name': 'Yangi Jahon', 'access_token': 'page-token'}
        self.graph.leads['111/subscribed_apps'] = {'success': True}
        response = self.api(self.boss).post(f'{self.url}{self.source.pk}/connect/')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['page_name'], 'Yangi Jahon')
        self.assertIsNotNone(response.data['subscribed_at'])
        method, path, params, token = self.graph.calls[-1]
        self.assertEqual((method, path, token), ('POST', '111/subscribed_apps', 'page-token'))
        self.assertEqual(params, {'subscribed_fields': 'leadgen'})

    def test_connect_failure_is_shown_and_remembered(self):
        self.graph.default = MetaGraphError('Meta отказала (код 190): токен', code=190)
        response = self.api(self.boss).post(f'{self.url}{self.source.pk}/connect/')
        self.assertEqual(response.status_code, 400)
        self.assertIn('190', response.data['detail'])
        self.source.refresh_from_db()
        self.assertIn('190', self.source.last_error)

    def test_recent_leads(self):
        self.notify(self.payload('1'))
        rows = self.api(self.boss).get(f'{self.url}{self.source.pk}/leads/').data
        self.assertEqual([(r['leadgen_id'], r['status'], r['assignee']) for r in rows],
                         [('1', 'DONE', 'Anna')])


class GraphClientTests(TestCase):
    """Настоящий клиент, подменён только ``urlopen``."""

    def call(self, **urlopen):
        with mock.patch.object(graph.urllib.request, 'urlopen', **urlopen) as opened:
            try:
                return MetaGraphClient('TOKEN', 'SECRET').get_lead('5'), opened
            except MetaGraphError as exc:
                return exc, opened

    @staticmethod
    def answer():
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"id": "5"}'
        return response

    @staticmethod
    def refusal(code, message):
        return urllib.error.HTTPError('u', 400, 'Bad', {}, io.BytesIO(
            json.dumps({'error': {'code': code, 'message': message}}).encode()))

    def test_token_is_in_header_not_in_url(self):
        result, opened = self.call(return_value=self.answer())
        self.assertEqual(result, {'id': '5'})
        request = opened.call_args.args[0]
        self.assertEqual(request.get_header('Authorization'), 'Bearer TOKEN')
        self.assertNotIn('TOKEN', request.full_url)
        proof = hmac.new(b'SECRET', b'TOKEN', hashlib.sha256).hexdigest()
        self.assertIn(f'appsecret_proof={proof}', request.full_url)

    def test_without_ad_permissions_lead_is_still_fetched(self):
        refused = [self.refusal(100, 'нет прав') for _ in range(3)]
        result, opened = self.call(side_effect=[*refused, self.answer()])
        self.assertEqual(result, {'id': '5'})
        for name in ('campaign_name', 'platform'):
            self.assertNotIn(name, opened.call_args.args[0].full_url)

    def test_refused_platform_does_not_cost_the_campaign(self):
        result, opened = self.call(side_effect=[self.refusal(100, 'platform'), self.answer()])
        self.assertEqual(result, {'id': '5'})
        self.assertIn('campaign_name', opened.call_args.args[0].full_url)

    def test_bad_token_is_not_retried(self):
        result, opened = self.call(side_effect=self.refusal(190, 'expired'))
        self.assertEqual((result.code, result.unavailable), (190, False))
        self.assertIn('expired', str(result))
        self.assertEqual(opened.call_count, 1)

    def test_timeout_means_unavailable(self):
        result, opened = self.call(side_effect=TimeoutError('timed out'))
        self.assertTrue(result.unavailable)
        self.assertEqual(opened.call_count, 1)


class ParsingTests(TestCase):
    def answers(self, **fields):
        return parse_answers([{'name': k, 'values': [v]} for k, v in fields.items()])

    def test_phone_spellings(self):
        for value in ('+998 90 111-22-33', '901112233', '(90) 111 22 33', '901112233, 935554466'):
            with self.subTest(value=value):
                self.assertEqual(as_phone(value), '+998901112233')
        for value in ('', None, '12345', '<test lead>', '1' * 16):
            with self.subTest(value=value):
                self.assertIsNone(as_phone(value))

    def test_own_questions_are_recognised_by_meaning(self):
        phone, name, _, rest = self.answers(**{
            'ismingiz?': 'Aziz', 'telefon_raqamingiz?': '90 111 22 33', 'xonalar_soni': '3'})
        self.assertEqual((phone, name, rest), ('+998901112233', 'Aziz', [('xonalar soni', '3')]))

    def test_first_and_last_name(self):
        self.assertEqual(self.answers(first_name='Aziz', last_name='Karimov')[1], 'Aziz Karimov')

    def test_unreadable_phone_stays_in_notes(self):
        phone, _, _, rest = self.answers(phone_number='позвоните мне')
        self.assertIsNone(phone)
        self.assertEqual(rest, [('phone number', 'позвоните мне')])


@override_settings(CACHES=LOCAL_CACHE)
class PartnerApiTests(TestCase):
    """Партнёрский API переведён на общие правила — поведение прежнее."""

    def setUp(self):
        self.company = Company.objects.create(name='Первая', code='ONE')
        self.key = PartnerAPIKey(name='Сайт', allowed_scopes=['CREATE_APPLICATION'])
        self.key.set_key('key')
        self.key.save()
        self.key.companies.add(self.company)

    def send(self, **extra):
        return APIClient().post('/api/public/applications/', {
            'full_name': 'Aziz', 'phone_number': '+998901112233', 'source': 'INTERNET', **extra,
        }, format='json', secure=True, headers={'X-API-Key': 'key'})

    def test_repeat_within_a_day_extends_application(self):
        self.assertEqual(self.send(notes='первое').status_code, 201)
        self.assertEqual(
            self.send(notes='второе', phone_number='901112233', full_name='Другой').status_code, 201)
        application = Application.objects.get()
        self.assertEqual(application.notes, 'первое\nвторое')
        self.assertEqual(application.client.full_name, 'Aziz')
        actions = list(application.logs.order_by('id').values_list('action', flat=True))
        self.assertEqual(
            [action for action in actions if not action.startswith('Распределение')],
            ['Заявка создана через партнёрский API (партнёр: Сайт).',
             'Повторное обращение через партнёрский API (партнёр: Сайт).'])
        # Групп распределения у компании нет — заявку передаст руководитель,
        # а повтор не пытается раздать её заново (раздачу с сайта — см. apps/distribution/tests.py)
        self.assertIsNone(application.created_by)
        self.assertEqual([action for action in actions if action.startswith('Распределение')],
                         ['Распределение: подходящей группы нет — заявку передаст руководитель.'])
        self.assertEqual(application.client.logs.get().action,
                         'Клиент создан через партнёрский API (партнёр: Сайт).')

    def test_next_day_or_closed_means_new_application(self):
        self.send()
        Application.objects.update(created_at=timezone.now() - timedelta(hours=25))
        self.send()
        Application.objects.update(status='CLOSED_LOST')
        self.send()
        self.assertEqual(Application.objects.count(), 3)
        self.assertEqual(Client.objects.count(), 1)

    def test_key_without_company_is_refused(self):
        self.key.companies.clear()
        self.assertEqual(self.send().status_code, 403)
