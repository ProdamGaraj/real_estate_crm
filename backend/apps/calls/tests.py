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
