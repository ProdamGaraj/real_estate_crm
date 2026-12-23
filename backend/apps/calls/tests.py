"""
Проверки раздела «Звонки».

Закрепляют три решения, на которых держится раздел.

1. **Видеть звонок и слушать разговор — разные права.** Руководитель
   отдела должен видеть статистику подчинённых, но доступ к самим записям
   выдаётся отдельно: это тайна связи и персональные данные обеих сторон.
2. **Запись не раздаётся по прямой ссылке.** Каталог ``calls/`` не
   публичный, API отдаёт ссылку с подписанным токеном. Если кто-то
   добавит ``calls/`` в ``PUBLIC_MEDIA_PREFIXES``, тест об этом скажет.
3. **Содержимое звонка не правится из интерфейса.** Номер, время и
   длительность пришли от оператора связи. Раздел нужен как доказательство
   в спорной ситуации, а переписанное задним числом ничего не доказывает.

Плюс разбор выгрузки поставщика: состав полей у него в документации не
описан, поэтому сопоставление закреплено тестом — иначе смена формата
обнаружится только по пустому разделу.
"""

import io
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.calls.models import Call, CallRecording, CallResult, TrackingNumber
from apps.calls.providers.moizvonki import parse_call
from permissions.models import Company, Department, Permission, Role, UserProfile
from real_estate_project.media_access import PUBLIC_MEDIA_PREFIXES, is_public_media

User = get_user_model()

MEDIA_FOR_TESTS = tempfile.mkdtemp(prefix='crm-calls-tests-')


class CallParsingTests(TestCase):
    """Разбор записи журнала «Моих Звонков»."""

    def test_maps_basic_fields(self):
        parsed = parse_call({
            'db_call_id': '4812',
            'direction': 'incoming',
            'disposition': 'answered',
            'client_phone': '+998 90 123-45-67',
            'user_phone': '998951112233',
            'start_time': 1765000000,
            'duration': 95,
            'talk_duration': 80,
            'record_url': 'https://example.test/r/4812.mp3',
        })

        self.assertEqual(parsed['external_id'], '4812')
        self.assertEqual(parsed['direction'], 'in')
        self.assertEqual(parsed['status'], 'answered')
        self.assertEqual(parsed['talk_sec'], 80)
        self.assertEqual(parsed['duration_sec'], 95)
        self.assertTrue(parsed['recording_url'])
        self.assertIsNotNone(parsed['started_at'])

    def test_call_without_id_is_skipped(self):
        """
        Без идентификатора поставщика звонок не сохранить.

        Он единственное, что защищает от повторной загрузки: следующий
        проход завёл бы тот же разговор второй раз.
        """
        self.assertIsNone(parse_call({'direction': 'outgoing', 'duration': 10}))

    def test_missed_call_is_not_counted_as_talk(self):
        parsed = parse_call({
            'db_call_id': '7',
            'direction': 'outgoing',
            'disposition': 'no_answer',
            'client_phone': '901234567',
            'start_time': '2026-12-14 10:00:00',
            'duration': 20,
            'talk_duration': 0,
        })
        self.assertEqual(parsed['status'], 'no_answer')
        self.assertEqual(parsed['talk_sec'], 0)
        self.assertEqual(parsed['direction'], 'out')

    def test_talk_is_never_longer_than_call(self):
        """Иначе средняя длительность разговора в отчёте выходит за границы."""
        parsed = parse_call({
            'db_call_id': '8',
            'start_time': 1765000000,
            'duration': 30,
            'talk_duration': 120,
        })
        self.assertLessEqual(parsed['talk_sec'], parsed['duration_sec'])


class PhoneNormalizationTests(TestCase):
    """Номера приводятся к единому виду при сохранении."""

    def test_tracking_number_normalized(self):
        number = TrackingNumber.objects.create(number='(95) 111-22-33', label='Менеджер 1')
        self.assertEqual(number.number, '+998951112233')

    def test_call_phones_normalized(self):
        call = Call.objects.create(
            direction=Call.Direction.IN,
            client_phone='90 123 45 67',
            company_phone='998951112233',
            started_at=timezone.now(),
        )
        self.assertEqual(call.client_phone, '+998901234567')
        self.assertEqual(call.company_phone, '+998951112233')


@override_settings(
    MEDIA_ROOT=MEDIA_FOR_TESTS,
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
)
class CallAccessTests(TestCase):
    """Кто какие звонки видит и кто может их слушать."""

    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())

        self.company = Company.objects.create(
            name='Альфа', code='CALLS_A', deal_currency='UZS', supported_currencies=['UZS'])
        self.other_company = Company.objects.create(
            name='Бета', code='CALLS_B', deal_currency='UZS', supported_currencies=['UZS'])
        self.department = Department.objects.create(
            company=self.company, name='Продажи', code='CALLS_DA')

        # Менеджер: видит только свои звонки, слушать не может
        self.manager = self._employee(
            'calls_manager',
            Permission.objects.filter(resource='CALL', scope='OWN'),
        )
        # Руководитель: видит звонки компании и имеет право слушать
        self.head = self._employee(
            'calls_head',
            Permission.objects.filter(resource__in=['CALL', 'CALL_RECORDING'], scope='COMPANY'),
        )
        self.colleague = self._employee(
            'calls_colleague',
            Permission.objects.filter(resource='CALL', scope='OWN'),
        )

        self.own_call = self._call(self.manager)
        self.foreign_call = self._call(self.colleague)

    # ─────────────────────────── данные ───────────────────────────

    def _employee(self, username, permissions):
        role = Role.objects.create(name=username, code=username.upper())
        role.permissions.set(permissions)
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = self.company, self.department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def _call(self, user, minutes_ago=5):
        return Call.objects.create(
            direction=Call.Direction.OUT,
            status=Call.Status.ANSWERED,
            client_phone='901234567',
            started_at=timezone.now() - timedelta(minutes=minutes_ago),
            duration_sec=90,
            talk_sec=75,
            user=user,
            company=self.company,
            department=self.department,
            provider='moizvonki',
            external_id=f'ext-{user.username}-{minutes_ago}',
        )

    def _recording(self, call):
        recording = CallRecording.objects.create(
            call=call,
            status=CallRecording.Status.READY,
            duration_sec=75,
            content_type='audio/mpeg',
        )
        recording.file.save('call.mp3', ContentFile(b'audio-bytes'), save=True)
        return recording

    def _api(self, user):
        api = APIClient()
        api.force_authenticate(user)
        return api

    # ─────────────────────────── проверки ──────────────────────────

    def test_manager_sees_only_own_calls(self):
        response = self._api(self.manager).get('/api/calls/')
        self.assertEqual(response.status_code, 200)
        ids = {row['id'] for row in response.data}
        self.assertIn(self.own_call.id, ids)
        self.assertNotIn(self.foreign_call.id, ids)

    def test_head_sees_whole_company(self):
        response = self._api(self.head).get('/api/calls/')
        self.assertEqual(response.status_code, 200)
        ids = {row['id'] for row in response.data}
        self.assertIn(self.own_call.id, ids)
        self.assertIn(self.foreign_call.id, ids)

    def test_recording_requires_separate_permission(self):
        """
        Менеджер видит свой звонок, но слушать его не может.

        Это и есть разделение прав: отметка «запись есть» в таблице не
        даёт доступа к самому разговору.
        """
        self._recording(self.own_call)
        api = self._api(self.manager)

        listing = api.get('/api/calls/')
        row = next(r for r in listing.data if r['id'] == self.own_call.id)
        self.assertTrue(row['has_recording'])

        response = api.get(f'/api/calls/{self.own_call.id}/recording/')
        self.assertEqual(response.status_code, 403)

    def test_head_gets_signed_recording_link(self):
        self._recording(self.own_call)
        response = self._api(self.head).get(f'/api/calls/{self.own_call.id}/recording/')
        self.assertEqual(response.status_code, 200)
        # Ссылка обязана быть подписанной: без токена отдача вернёт 403
        self.assertIn('token=', response.data['url'])

    def test_recordings_are_not_public_media(self):
        """
        Каталог записей не должен попасть в список публичных.

        Там лежат маркетинговые материалы, которые nginx отдаёт без
        проверки. Запись разговора рядом с ними означала бы доступ к
        чужому разговору по прямой ссылке.
        """
        self.assertNotIn('calls/', PUBLIC_MEDIA_PREFIXES)
        self.assertFalse(is_public_media('calls/2026/12/call_1.mp3'))

    def test_missing_recording_answers_404(self):
        response = self._api(self.head).get(f'/api/calls/{self.own_call.id}/recording/')
        self.assertEqual(response.status_code, 404)

    def test_expired_recording_is_reported_honestly(self):
        """
        Удалённую у поставщика запись показываем как потерянную.

        Облако хранит файлы ограниченное время. Молчаливый пустой плеер
        заставил бы искать проблему у себя, хотя файла уже нет нигде.
        """
        CallRecording.objects.create(
            call=self.own_call, status=CallRecording.Status.EXPIRED)
        response = self._api(self.head).get(f'/api/calls/{self.own_call.id}/recording/')
        self.assertEqual(response.status_code, 410)

    def test_call_content_is_read_only(self):
        """Правятся итог и комментарий, свидетельство о звонке — нет."""
        result = CallResult.objects.create(
            company=self.company, code='MEET', name='Назначена встреча', is_success=True)
        original_phone = self.own_call.client_phone
        original_started = self.own_call.started_at

        response = self._api(self.manager).patch(
            f'/api/calls/{self.own_call.id}/',
            {
                'result': result.id,
                'comment': 'Клиент просил перезвонить',
                'client_phone': '900000000',
                'started_at': '2020-01-01T00:00:00Z',
                'talk_sec': 99999,
            },
            format='json',
        )
        self.assertEqual(response.status_code, 200)

        self.own_call.refresh_from_db()
        self.assertEqual(self.own_call.result_id, result.id)
        self.assertEqual(self.own_call.comment, 'Клиент просил перезвонить')
        self.assertEqual(self.own_call.client_phone, original_phone)
        self.assertEqual(self.own_call.started_at, original_started)
        self.assertEqual(self.own_call.talk_sec, 75)

    def test_foreign_result_is_rejected(self):
        """Справочник чужой компании подставить нельзя."""
        foreign = CallResult.objects.create(
            company=self.other_company, code='X', name='Чужой результат')
        response = self._api(self.manager).patch(
            f'/api/calls/{self.own_call.id}/',
            {'result': foreign.id},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

    def test_manual_call_is_marked_as_manual(self):
        """
        Звонок, заведённый руками, должен быть отличим от выгруженного.

        Иначе отчёт по звонкам можно нарисовать, не сделав ни одного.
        """
        response = self._api(self.manager).post(
            '/api/calls/',
            {
                'direction': 'out',
                'status': 'answered',
                'client_phone': '901112233',
                'started_at': timezone.now().isoformat(),
                'duration_sec': 60,
                'talk_sec': 50,
                'comment': 'Звонил с личного номера',
            },
            format='json',
        )
        self.assertEqual(response.status_code, 201)
        created = Call.objects.get(comment='Звонил с личного номера')
        self.assertEqual(created.source, Call.Source.MANUAL)
        self.assertEqual(created.user_id, self.manager.id)
        self.assertEqual(created.company_id, self.company.id)

    def test_manual_call_rejects_talk_longer_than_call(self):
        response = self._api(self.manager).post(
            '/api/calls/',
            {
                'direction': 'out',
                'status': 'answered',
                'client_phone': '901112233',
                'started_at': timezone.now().isoformat(),
                'duration_sec': 10,
                'talk_sec': 600,
            },
            format='json',
        )
        self.assertEqual(response.status_code, 400)

    def test_stats_counts_only_visible_calls(self):
        """Сводка считается по той же выборке, что и список."""
        response = self._api(self.manager).get('/api/calls/stats/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['total'], 1)
        self.assertEqual(response.data['answered'], 1)
        self.assertEqual(response.data['avg_talk_sec'], 75)

    def test_used_result_is_disabled_not_deleted(self):
        """
        Удаление использованного результата изменило бы прошлые отчёты.

        Поэтому справочник выключается, а звонки сохраняют свой итог.
        """
        result = CallResult.objects.create(
            company=self.company, code='DONE', name='Отработан')
        self.own_call.result = result
        self.own_call.save(update_fields=['result'])

        admin = User.objects.create_superuser('calls_admin', password='pass-for-tests')
        UserProfile.objects.get_or_create(user=admin)
        response = self._api(admin).delete(f'/api/call-results/{result.id}/')
        self.assertIn(response.status_code, (200, 204))

        result.refresh_from_db()
        self.assertFalse(result.is_active)
        self.own_call.refresh_from_db()
        self.assertEqual(self.own_call.result_id, result.id)

class CallSourceMonitoringTests(TestCase):
    """
    Проверка «от этого номера давно нет записей».

    Она существует потому, что запись на телефоне ломается молча:
    обновление системы сбрасывает настройку, сотрудник отключает
    приложение, заканчивается оплата у поставщика. Ошибки не возникает —
    просто со следующего дня по номеру перестают приходить записи, и
    обнаруживается это через месяц, когда разговор понадобился.
    """

    def setUp(self):
        self.number = TrackingNumber.objects.create(number='951112233', label='Менеджер 1')

    def _call(self, days_ago, with_recording=True, status=Call.Status.ANSWERED):
        call = Call.objects.create(
            direction=Call.Direction.OUT,
            status=status,
            client_phone='901234567',
            started_at=timezone.now() - timedelta(days=days_ago),
            talk_sec=60,
            duration_sec=70,
            tracking_number=self.number,
        )
        if with_recording:
            CallRecording.objects.create(call=call, status=CallRecording.Status.READY)
        return call

    def _run(self):
        out = io.StringIO()
        call_command('check_call_sources', stdout=out)
        return out.getvalue()

    def test_working_number_is_quiet(self):
        for day in range(6):
            self._call(day)
        self.assertIn('на связи', self._run())

    def test_silent_number_is_reported(self):
        """Номер, по которому давно нет звонков вовсе."""
        self._call(days_ago=10)
        self.assertIn('нет звонков', self._run())

    def test_new_number_is_not_reported(self):
        """
        Только что заведённый номер — не замолчавший.

        Иначе каждая новая линия давала бы ложную тревогу до первого звонка.
        """
        self.assertIn('на связи', self._run())

    def test_calls_without_recordings_are_reported(self):
        """
        Журнал звонков идёт, а записей нет — настройка записи слетела.

        Это главный признак, ради которого проверка и написана.
        """
        for day in range(6):
            self._call(day, with_recording=False)
        output = self._run()
        self.assertIn('записи есть только у', output)

    def test_single_missing_recording_is_tolerated(self):
        """
        Один пропуск — не поломка.

        Разговор через Wi-Fi Calling штатный рекордер не пишет, короткие
        звонки тоже попадают не всегда. Тревога по каждому пропуску
        приучила бы не обращать на неё внимания.
        """
        for day in range(6):
            self._call(day, with_recording=day != 0)
        self.assertIn('на связи', self._run())


# Минимальные заголовки форматов: проверка сверяет начало файла с расширением
MP3_BYTES = b'ID3\x04\x00\x00\x00\x00\x00\x00' + b'\x00' * 2048
WAV_BYTES = b'RIFF\x24\x08\x00\x00WAVEfmt ' + b'\x00' * 2048


@override_settings(
    MEDIA_ROOT=MEDIA_FOR_TESTS,
    CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
)
class PbxTestCase(TestCase):
    """Компания с АТС: ключ, менеджер и его линия."""

    def setUp(self):
        from permissions.models import PartnerAPIKey

        self.company = Company.objects.create(
            name='Альфа', code='PBX_A', deal_currency='UZS', supported_currencies=['UZS'])
        self.other_company = Company.objects.create(
            name='Бета', code='PBX_B', deal_currency='UZS', supported_currencies=['UZS'])
        self.department = Department.objects.create(
            company=self.company, name='Продажи', code='PBX_DA')

        self.manager = User.objects.create_user('pbx_manager', password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=self.manager)
        profile.company, profile.department = self.company, self.department
        profile.save()

        self.line = TrackingNumber.objects.create(
            company=self.company, number='951112233', external_id='a18',
            source=TrackingNumber.Source.PBX, user=self.manager, label='Менеджер 101')

        key = PartnerAPIKey(name='АТС офиса', allowed_scopes=['UPLOAD_CALLS'])
        key.save()
        key.companies.add(self.company)
        self.key = key
        self.api_key = key.issued_key


class PbxUploadTests(PbxTestCase):
    """
    Приём звонков с офисной АТС.

    Закрепляет то, что нельзя сломать незаметно: АТС повторяет отправку,
    пока не получит ответ, — значит повтор не должен плодить звонки; ключ
    привязан к компании — значит звонок не должен уйти сотруднику или
    клиенту другой компании; запись — свидетельство разговора, и под её
    видом нельзя положить в хранилище произвольный файл.
    """

    URL = '/api/calls/pbx/'
    HEARTBEAT_URL = '/api/calls/pbx/heartbeat/'

    # ─────────────────────────── помощники ───────────────────────────

    def _payload(self, **overrides):
        payload = {
            'call_id': '1797252936.23',
            'direction': 'out',
            'status': 'answered',
            'client_phone': '+998901234567',
            'line': 'a18',
            'line_number': '+998951112233',
            'started_at': '2026-12-14T17:55:36+05:00',
            'answered_at': '2026-12-14T17:55:48+05:00',
            'ended_at': '2026-12-14T17:56:25+05:00',
            'duration_sec': 49,
            'talk_sec': 37,
        }
        payload.update(overrides)
        return payload

    def _post(self, payload, recording=None, key=None, name='call.mp3'):
        data = dict(payload)
        if recording is not None:
            data['recording'] = ContentFile(recording, name=name)
        headers = {} if key is False else {'HTTP_X_API_KEY': key or self.api_key}
        return APIClient().post(self.URL, data, format='multipart', secure=True, **headers)

    def _heartbeat(self, payload):
        return APIClient().post(self.HEARTBEAT_URL, payload, format='json', secure=True,
                                HTTP_X_API_KEY=self.api_key)

    # ─────────────────────────── доступ ──────────────────────────────

    def test_upload_requires_key(self):
        response = self._post(self._payload(), key=False)
        # Не 401: у этих адресов нет входа по паролю, и DRF без класса
        # аутентификации отвечает на отсутствие ключа 403 — как партнёрский API
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Call.objects.exists())

    def test_key_without_calls_scope_is_refused(self):
        """Ключ сайта-партнёра не должен уметь подкладывать звонки."""
        from permissions.models import PartnerAPIKey

        site_key = PartnerAPIKey(name='Сайт', allowed_scopes=['CREATE_APPLICATION'])
        site_key.save()
        site_key.companies.add(self.company)

        response = self._post(self._payload(), key=site_key.issued_key)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Call.objects.exists())

    def test_key_without_company_is_refused(self):
        self.key.companies.clear()
        response = self._post(self._payload(), recording=MP3_BYTES)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Call.objects.exists())

    # ─────────────────────────── звонок ──────────────────────────────

    def test_call_is_assigned_to_line_owner(self):
        response = self._post(self._payload(), recording=MP3_BYTES)
        self.assertEqual(response.status_code, 201, response.data)

        call = Call.objects.get()
        self.assertEqual(call.source, Call.Source.PBX)
        self.assertEqual(call.user, self.manager)
        self.assertEqual(call.company, self.company)
        self.assertEqual(call.department, self.department)
        self.assertEqual(call.tracking_number, self.line)
        self.assertEqual(call.client_phone, '+998901234567')
        self.assertEqual(call.company_phone, '+998951112233')
        self.assertEqual((call.duration_sec, call.talk_sec), (49, 37))

        recording = call.recording
        self.assertEqual(recording.status, CallRecording.Status.READY)
        self.assertEqual(recording.content_type, 'audio/mpeg')
        self.assertTrue(recording.file.name.startswith('calls/'))
        self.assertFalse(is_public_media(recording.file.name))

    def test_shared_number_is_split_by_extension(self):
        """Номер один на весь отдел: менеджера отличает внутренний номер."""
        second = User.objects.create_user('pbx_second', password='pass-for-tests')
        for extension, user in (('101', self.manager), ('102', second)):
            TrackingNumber.objects.create(
                company=self.company, number=extension, external_id=extension,
                source=TrackingNumber.Source.PBX, user=user)

        # Третий — пропущенный: не ответил никто, и приписывать его некому
        for call_id, line, expected in (('1.1', '101', self.manager), ('1.2', '102', second),
                                        ('1.3', '', None)):
            response = self._post(self._payload(
                call_id=call_id, line=line, line_number='+998781130000'))
            self.assertEqual(response.status_code, 201, response.data)
            call = Call.objects.get(pk=response.data['id'])
            self.assertEqual(call.user, expected)
            self.assertEqual(call.company_phone, '+998781130000')

    def test_repeated_upload_does_not_duplicate_call(self):
        """АТС повторяет отправку, если не дождалась ответа."""
        first = self._post(self._payload(), recording=MP3_BYTES)
        second = self._post(self._payload(), recording=MP3_BYTES)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertFalse(second.data['created'])
        self.assertEqual(Call.objects.count(), 1)
        self.assertEqual(CallRecording.objects.count(), 1)

    def test_recording_may_arrive_after_call(self):
        self._post(self._payload())
        self.assertFalse(CallRecording.objects.exists())

        response = self._post(self._payload(), recording=WAV_BYTES, name='call.wav')
        self.assertEqual(response.status_code, 200)
        recording = Call.objects.get().recording
        self.assertEqual(recording.status, CallRecording.Status.READY)
        self.assertEqual(recording.content_type, 'audio/wav')

    def test_same_call_id_from_another_pbx_is_separate_call(self):
        """Идентификаторы звонков у двух АТС могут совпасть."""
        from permissions.models import PartnerAPIKey

        second_pbx = PartnerAPIKey(name='АТС филиала', allowed_scopes=['UPLOAD_CALLS'])
        second_pbx.save()
        second_pbx.companies.add(self.company)

        self._post(self._payload())
        self._post(self._payload(), key=second_pbx.issued_key)
        self.assertEqual(Call.objects.count(), 2)

    def test_line_of_another_company_is_not_used(self):
        """Линия с тем же идентификатором в другой компании — не наша."""
        self.line.delete()
        stranger = User.objects.create_user('pbx_stranger', password='pass-for-tests')
        TrackingNumber.objects.create(
            company=self.other_company, number='951112233', external_id='a18', user=stranger)

        self._post(self._payload())
        call = Call.objects.get()
        self.assertIsNone(call.user)
        self.assertEqual(call.company, self.company)

    def test_client_is_matched_only_within_company(self):
        from apps.crm.models import Client, ClientPhoneNumber

        foreign = Client.objects.create(full_name='Чужой Клиент', company=self.other_company)
        ClientPhoneNumber.objects.create(client=foreign, phone_number='+998901234567')
        self._post(self._payload(call_id='c1'))
        self.assertIsNone(Call.objects.get(external_id__endswith=':c1').client)

        own = Client.objects.create(full_name='Свой Клиент', company=self.company)
        ClientPhoneNumber.objects.create(client=own, phone_number='+998901234567')
        self._post(self._payload(call_id='c2'))
        self.assertEqual(Call.objects.get(external_id__endswith=':c2').client, own)

    def test_missed_call_without_recording(self):
        response = self._post(self._payload(
            status='no_answer', talk_sec=0, answered_at='', duration_sec=30))
        self.assertEqual(response.status_code, 201, response.data)
        call = Call.objects.get()
        self.assertEqual(call.status, Call.Status.NO_ANSWER)
        self.assertEqual(response.data['recording'], 'none')

    def test_hidden_caller_number_is_accepted(self):
        response = self._post(self._payload(direction='in', client_phone=''))
        self.assertEqual(response.status_code, 201, response.data)

    def test_talk_is_trimmed_to_call_length(self):
        self._post(self._payload(status='no_answer', duration_sec=40, talk_sec=41))
        call = Call.objects.get()
        self.assertEqual(call.talk_sec, 40)
        self.assertEqual(call.status, Call.Status.ANSWERED)

    def test_disguised_file_is_rejected(self):
        """Под видом записи разговора нельзя положить страницу со скриптом."""
        response = self._post(self._payload(), recording=b'<html><script>alert(1)</script>')
        self.assertEqual(response.status_code, 400)
        response = self._post(self._payload(), recording=MP3_BYTES, name='call.html')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Call.objects.exists())

    # ─────────────────────────── связь с АТС ─────────────────────────

    def test_heartbeat_reports_disconnected_phone(self):
        from apps.calls.models import CallSyncState

        response = self._heartbeat({'lines': [
            {'line': 'a18', 'connected': False, 'state': 'None'},
            {'line': 'a19', 'connected': True, 'state': 'Free'},
        ], 'queued': 0})
        self.assertEqual(response.status_code, 200)

        state = CallSyncState.objects.get(provider='asterisk')
        self.assertIn('a18', state.last_error)
        self.assertNotIn('a19', state.last_error)

        out = io.StringIO()
        call_command('check_call_sources', stdout=out)
        self.assertIn('не подключены линии: a18', out.getvalue())

    def test_heartbeat_passes_pbx_own_error(self):
        """Asterisk упал — линий не видно, но АТС должна об этом сказать."""
        from apps.calls.models import CallSyncState

        self._heartbeat({'lines': [], 'error': 'Asterisk не отвечает'})
        self.assertIn('Asterisk не отвечает',
                      CallSyncState.objects.get(provider='asterisk').last_error)

    def test_healthy_heartbeat_clears_alarm(self):
        from apps.calls.models import CallSyncState

        self._heartbeat({'lines': [{'line': 'a18', 'connected': False}]})
        self._heartbeat({'lines': [{'line': 'a18', 'connected': True}]})
        self.assertEqual(CallSyncState.objects.get(provider='asterisk').last_error, '')

    def test_silent_pbx_is_reported(self):
        """Свет или интернет в офисе пропал — CRM должна это заметить."""
        from apps.calls.models import CallSyncState

        self._heartbeat({'lines': [{'line': 'a18', 'connected': True}]})
        CallSyncState.objects.filter(provider='asterisk').update(
            last_run_at=timezone.now() - timedelta(hours=2))

        out = io.StringIO()
        call_command('check_call_sources', stdout=out)
        self.assertIn('не выходит на связь', out.getvalue())

    def test_retired_pbx_is_not_reported(self):
        """АТС сняли с работы и выключили её ключ — тревога не нужна."""
        from apps.calls.models import CallSyncState

        self._heartbeat({'lines': [{'line': 'a18', 'connected': False}]})
        CallSyncState.objects.filter(provider='asterisk').update(
            last_run_at=timezone.now() - timedelta(hours=2))
        self.key.is_active = False
        self.key.save()

        out = io.StringIO()
        call_command('check_call_sources', stdout=out)
        self.assertNotIn('АТС', out.getvalue())


class PbxLiveCallTests(PbxTestCase):
    """Окно входящего звонка: событие АТС → то, что видит сотрудник."""

    EVENTS_URL = '/api/calls/pbx/events/'
    LIVE_URL = '/api/calls/live/'

    def setUp(self):
        super().setUp()
        from django.core.cache import cache
        cache.clear()
        permission, _ = Permission.objects.get_or_create(
            action='VIEW', resource='CALL', scope='OWN')
        role = Role.objects.create(name='Оператор', code='PBX_OPERATOR')
        role.permissions.add(permission)
        self.manager.profile.roles.add(role)

    def _events(self, *events, key=None):
        payload = {'events': [
            {'event': event, 'call_id': call_id, 'line': line, 'client_phone': '998901234567'}
            for event, call_id, line in events]}
        return APIClient().post(self.EVENTS_URL, payload, format='json', secure=True,
                                HTTP_X_API_KEY=key or self.api_key)

    def _live(self, user=None):
        client = APIClient()
        client.force_authenticate(user or self.manager)
        response = client.get(self.LIVE_URL)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_ringing_shows_client_card(self):
        from apps.crm.models import Client, ClientPhoneNumber
        client = Client.objects.create(full_name='Свой Клиент', company=self.company)
        ClientPhoneNumber.objects.create(client=client, phone_number='+998901234567')
        foreign = Client.objects.create(full_name='Чужой Клиент', company=self.other_company)
        ClientPhoneNumber.objects.create(client=foreign, phone_number='+998901234567')

        self.assertEqual(self._events(('ringing', '1.0', 'a18')).json()['shown'], 1)
        live = self._live()
        self.assertTrue(live['participant'])
        self.assertEqual(live['call']['state'], 'ringing')
        self.assertEqual(live['call']['client_phone'], '+998901234567')
        self.assertEqual(live['call']['clients'], [{'id': client.pk, 'full_name': 'Свой Клиент'}])

    def test_window_closes_when_someone_else_answered(self):
        self._events(('ringing', '1.0', 'a18'), ('ended', '1.0', 'a18'))
        self.assertIsNone(self._live()['call'])

    def test_end_of_previous_call_keeps_current(self):
        self._events(('ringing', '1.0', 'a18'), ('ringing', '2.0', 'a18'), ('ended', '1.0', 'a18'))
        self.assertEqual(self._live()['call']['call_id'], '2.0')

    def test_second_line_does_not_replace_conversation(self):
        self._events(('answered', '1.0', 'a18'), ('ringing', '2.0', 'a18'))
        self.assertEqual(self._live()['call']['call_id'], '1.0')

    def test_others_do_not_see_the_call(self):
        self._events(('ringing', '1.0', 'a18'))
        other = User.objects.create_user('pbx_other', password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=other)
        profile.company = self.company
        profile.save()
        profile.roles.add(self.manager.profile.roles.first())
        self.assertEqual(self._live(other), {'participant': False, 'call': None})

    def test_unknown_line_is_not_an_error(self):
        response = self._events(('ringing', '1.0', '999'))
        self.assertEqual((response.status_code, response.json()['shown']), (200, 0))

    def test_events_require_calls_key(self):
        from permissions.models import PartnerAPIKey
        key = PartnerAPIKey(name='Сайт', allowed_scopes=['VIEW_PROJECTS'])
        key.save()
        key.companies.add(self.company)
        self.assertEqual(self._events(('ringing', '1.0', 'a18'), key=key.issued_key).status_code, 403)


class PbxOverviewTests(PbxTestCase):
    """Вкладка «Телефония»: АТС называет свои номера, в CRM выбирают, чей какой."""

    OVERVIEW_URL = '/api/tracking-numbers/pbx/'
    ASSIGN_URL = '/api/tracking-numbers/assign/'

    def setUp(self):
        super().setUp()
        from django.core.cache import cache
        cache.clear()
        self.head = self._employee('pbx_head', self.company, 'VIEW', 'EDIT')
        self.client_api = APIClient()
        self.client_api.force_authenticate(self.head)

    def _employee(self, username, company, *actions):
        user = User.objects.create_user(username, password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company
        profile.save()
        role = Role.objects.create(name=username, code=username.upper())
        for action in actions:
            role.permissions.add(Permission.objects.get_or_create(
                action=action, resource='SETTINGS', scope='COMPANY')[0])
        profile.roles.set([role])
        # Заново из базы: сигнал уже закэшировал у user профиль без компании
        return User.objects.get(pk=user.pk)

    def _heartbeat(self, **payload):
        response = APIClient().post(
            '/api/calls/pbx/heartbeat/', payload, format='json', secure=True,
            HTTP_X_API_KEY=self.api_key)
        self.assertEqual(response.status_code, 200, response.content)

    def _overview(self):
        response = self.client_api.get(self.OVERVIEW_URL)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def _assign(self, extension, user, client=None):
        return (client or self.client_api).post(
            self.ASSIGN_URL, {'extension': extension, 'user': user}, format='json')

    def test_waiting_for_first_signal(self):
        connection = self._overview()['connections'][0]
        self.assertEqual((connection['online'], connection['last_seen']), (False, None))

    def test_pbx_brings_its_extensions(self):
        self._heartbeat(lines=[{'line': 'skyline', 'connected': True}],
                        extensions=[{'number': '102', 'name': 'Aziz'}, {'number': '101', 'name': 'Dilnoza'}])
        overview = self._overview()
        self.assertTrue(overview['connections'][0]['online'])
        self.assertEqual(overview['connections'][0]['lines'][0]['line'], 'skyline')
        rows = [(row['extension'], row['name'], row['on_pbx'], row['user']) for row in overview['extensions']]
        self.assertEqual(rows, [('101', 'Dilnoza', True, None), ('102', 'Aziz', True, None),
                                ('a18', '', False, self.manager.pk)])
        self.assertEqual({row['id'] for row in overview['employees']}, {self.manager.pk, self.head.pk})

    def test_extensions_survive_heartbeat_without_them(self):
        self._heartbeat(extensions=[{'number': '101', 'name': 'Dilnoza'}])
        self._heartbeat(lines=[])
        self.assertIn('101', [row['extension'] for row in self._overview()['extensions']])

    def test_assigned_extension_gets_calls(self):
        self.assertEqual(self._assign('101', self.manager.pk).status_code, 200)
        number = TrackingNumber.objects.get(external_id='101')
        self.assertEqual((number.company, number.user, number.source),
                         (self.company, self.manager, TrackingNumber.Source.PBX))
        APIClient().post('/api/calls/pbx/', {
            'call_id': '1.5', 'direction': 'in', 'status': 'answered', 'client_phone': '998901234567',
            'line': '101', 'line_number': '781130000', 'started_at': '2026-12-23T15:00:00+05:00',
            'duration_sec': 20, 'talk_sec': 10,
        }, format='multipart', secure=True, HTTP_X_API_KEY=self.api_key)
        self.assertEqual(Call.objects.get().user, self.manager)

    def test_reassigning_keeps_one_number(self):
        self._assign('101', self.manager.pk)
        self._assign('101', self.head.pk)
        self._assign('101', None)
        self.assertEqual(list(TrackingNumber.objects.filter(external_id='101').values_list('user')), [(None,)])

    def test_employee_of_another_company_is_refused(self):
        stranger = self._employee('pbx_stranger', self.other_company)
        self.assertEqual(self._assign('101', stranger.pk).status_code, 400)

    def test_company_parameter_is_for_system_admin_only(self):
        self.assertEqual(
            len(self.client_api.get(self.OVERVIEW_URL, {'company': self.other_company.pk})
                .json()['connections']), 1)

    def test_settings_permission_is_required(self):
        operator = APIClient()
        operator.force_authenticate(self._employee('pbx_operator', self.company))
        self.assertEqual(operator.get(self.OVERVIEW_URL).status_code, 403)
        self.assertEqual(self._assign('101', None, client=operator).status_code, 403)
