"""
Приём звонков с офисной АТС (Asterisk).

Как устроено. В офисе стоит небольшой компьютер с Asterisk. Рабочие
телефоны менеджеров подключены к нему по Bluetooth, менеджеры говорят
через софтфон, а клиент видит номер симки телефона. Каждый разговор АТС
пишет в файл и после окончания сама присылает сюда данные звонка и
запись. Её часть лежит в репозитории: ``pbx/crm_pbx.py``.

Почему АТС приходит сама, а не CRM её опрашивает: у офиса нет постоянного
внешнего адреса, и открывать порты наружу ради записей не нужно.
Исходящее соединение из офиса проходит через любой роутер.

Доступ — по API-ключу партнёра с разрешением ``UPLOAD_CALLS``
(«Настройки → API-ключи»). Ключ привязан к компании: все звонки с этой
АТС принадлежат ей, сотрудник ищется только среди её рабочих номеров,
клиент — только среди её клиентов.

Повторная отправка безопасна. АТС повторяет звонок, пока не получит ответ
2xx, и если ответ потерялся по дороге, тот же звонок придёт ещё раз. Он
узнаётся по паре ``provider`` + ``external_id``, а в ``external_id`` входит
номер ключа: две АТС с совпавшими идентификаторами звонков друг другу не
мешают.

Сигнал «на связи». Кроме звонков АТС раз в несколько минут присылает
состояние линий (``heartbeat``). Без него молчание офиса неотличимо от
отсутствия звонков: телефон отвалился от Bluetooth, пропал интернет или
выключили свет — а в CRM просто тихо. Последний контакт и отключённые
линии хранятся в ``CallSyncState``; тревогу поднимает
``check_call_sources``.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.crm.phones import normalize_phone
from permissions.permissions import HasPartnerUploadCallsScope
from real_estate_project.uploads import INLINE_TYPES, file_extension

from . import live
from .linking import find_client, find_tracking_number
from .models import Call, CallRecording, CallSyncState

PROVIDER = 'asterisk'

# Тот же предел, что у загрузчика «Моих Звонков»: час разговора в MP3 —
# около 10 МБ, в WAV — около 60 МБ
MAX_RECORDING_BYTES = 64 * 1024 * 1024
# Звонок дольше шести часов — ошибка часов на АТС, а не разговор
MAX_CALL_SEC = 6 * 60 * 60
# Форматы, которые АТС умеет отдавать и браузер умеет играть
AUDIO_EXTENSIONS = ('mp3', 'wav', 'ogg', 'opus', 'm4a')


def state_account(key):
    """Под этим именем хранится состояние АТС с данным ключом."""
    return f'key-{key.pk}'


def _audio_signature_matches(extension, head):
    """
    Начало файла похоже на заявленный формат.

    Расширение задаёт отправитель. Без сверки под видом записи разговора
    можно было бы положить в хранилище что угодно.
    """
    if extension == 'mp3':
        return head.startswith(b'ID3') or (
            len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0)
    if extension == 'wav':
        return head[:4] == b'RIFF' and head[8:12] == b'WAVE'
    if extension in ('ogg', 'opus'):
        return head[:4] == b'OggS'
    if extension == 'm4a':
        return head[4:8] == b'ftyp'
    return False


class PbxCallSerializer(serializers.Serializer):
    """
    Звонок, присланный АТС.

    Номера приводятся к единому виду уже при сохранении, поэтому здесь
    проверяется только то, без чего звонок бессмыслен.
    """

    call_id = serializers.RegexField(
        r'^[A-Za-z0-9._:-]{1,64}$',
        help_text='Идентификатор звонка на АТС (UNIQUEID Asterisk)',
    )
    direction = serializers.ChoiceField(choices=Call.Direction.choices)
    status = serializers.ChoiceField(choices=Call.Status.choices)
    # Скрытый номер звонящего приходит пустым — звонок всё равно сохраняем
    client_phone = serializers.CharField(max_length=32, allow_blank=True)
    line = serializers.CharField(
        max_length=64, required=False, allow_blank=True,
        help_text='Линия на АТС (идентификатор телефона в chan_mobile.conf)',
    )
    line_number = serializers.CharField(
        max_length=32, required=False, allow_blank=True,
        help_text='Номер симки этой линии',
    )
    started_at = serializers.DateTimeField()
    answered_at = serializers.DateTimeField(required=False, allow_null=True)
    ended_at = serializers.DateTimeField(required=False, allow_null=True)
    duration_sec = serializers.IntegerField(min_value=0, max_value=MAX_CALL_SEC)
    talk_sec = serializers.IntegerField(min_value=0, max_value=MAX_CALL_SEC, default=0)
    recording = serializers.FileField(required=False, allow_empty_file=False)

    def validate_recording(self, upload):
        extension = file_extension(upload.name)
        if extension not in AUDIO_EXTENSIONS:
            raise serializers.ValidationError(
                f'Запись принимается в форматах: {", ".join(AUDIO_EXTENSIONS)}.')
        if upload.size > MAX_RECORDING_BYTES:
            raise serializers.ValidationError(
                f'Запись больше {MAX_RECORDING_BYTES // (1024 * 1024)} МБ.')
        head = upload.read(12)
        upload.seek(0)
        if not _audio_signature_matches(extension, head):
            raise serializers.ValidationError(
                f'Содержимое файла не похоже на .{extension}.')
        return upload

    def validate(self, data):
        # Разговор не бывает длиннее звонка. Расхождение в секунду
        # возникает из-за округления на АТС, поэтому обрезаем, а не отказываем
        data['talk_sec'] = min(data['talk_sec'], data['duration_sec'])
        # Состоявшийся разговор — состоявшийся, что бы ни сказала АТС
        if data['talk_sec'] > 0:
            data['status'] = Call.Status.ANSWERED
        return data


class PbxLineSerializer(serializers.Serializer):
    line = serializers.CharField(max_length=64)
    connected = serializers.BooleanField()
    state = serializers.CharField(max_length=32, required=False, allow_blank=True)


class PbxExtensionSerializer(serializers.Serializer):
    number = serializers.RegexField(r'^\d{2,10}$')
    name = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')


class PbxHeartbeatSerializer(serializers.Serializer):
    lines = PbxLineSerializer(many=True, required=False)
    extensions = PbxExtensionSerializer(
        many=True, required=False, max_length=500,
        help_text='Внутренние номера, заведённые на АТС',
    )
    queued = serializers.IntegerField(
        min_value=0, required=False, default=0,
        help_text='Сколько звонков ждут отправки на стороне АТС',
    )
    # Поломка, которую АТС видит сама: например, Asterisk не отвечает и
    # состояние линий узнать неоткуда
    error = serializers.CharField(max_length=200, required=False, allow_blank=True)


class PbxEventSerializer(serializers.Serializer):
    """Что происходит со звонком у одного сотрудника."""

    event = serializers.ChoiceField(choices=[live.RINGING, live.ANSWERED, live.ENDED])
    call_id = serializers.RegexField(r'^[A-Za-z0-9._:-]{1,64}$')
    line = serializers.CharField(max_length=64, help_text='Внутренний номер сотрудника')
    client_phone = serializers.CharField(max_length=32, allow_blank=True)


class PbxEventsSerializer(serializers.Serializer):
    # Очередь звонит всем сразу, поэтому события приходят пачкой: иначе один
    # входящий на восьмерых тратил бы четверть минутного лимита ключа
    events = PbxEventSerializer(many=True, allow_empty=False, max_length=200)


class _PbxView(APIView):
    """Общее для приёма от АТС: доступ по ключу, лимит — из ключа."""

    authentication_classes = []  # API-ключ проверяется в permission_classes
    permission_classes = [HasPartnerUploadCallsScope]
    # Частоту ограничивает сам ключ (requests_per_minute / per_day). Общий
    # анонимный лимит в 100 запросов в час восемь линий выбрали бы к обеду
    throttle_classes = []

    def company(self, request):
        """Компания, которой принадлежит АТС: первая по порядку у ключа."""
        return request.partner_api_key.companies.order_by('id').first()

    def touch_state(self, request, error=None, details=None):
        """
        Отметка «АТС была на связи».

        ``error`` передаёт только сигнал о состоянии линий: приход звонка
        доказывает, что АТС жива, но о других линиях ничего не говорит.
        """
        state, _ = CallSyncState.objects.get_or_create(
            provider=PROVIDER, account=state_account(request.partner_api_key))
        state.last_run_at = timezone.now()
        fields = ['last_run_at']
        if error is not None:
            state.last_error = error
            fields.append('last_error')
        if details is not None:
            state.details = {**state.details, **details}
            fields.append('details')
        state.save(update_fields=fields)


class PbxCallUploadView(_PbxView):
    """
    ``POST /api/calls/pbx/`` — звонок и запись с офисной АТС.

    Ответ ``201`` — звонок новый, ``200`` — уже был (повторная отправка).
    В обоих случаях АТС считает звонок доставленным.
    """

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request):
        company = self.company(request)
        if company is None:
            return Response(
                {'detail': 'API-ключ не привязан ни к одной компании — звонки принять некуда.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = PbxCallSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        external_id = f'{request.partner_api_key.pk}:{data["call_id"]}'
        call, created = self._store_call(external_id, data, company)
        recording = self._attach_recording(call, data.get('recording'))
        self.touch_state(request)

        return Response(
            {'id': call.pk, 'created': created, 'recording': recording},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @staticmethod
    def _store_call(external_id, data, company):
        existing = Call.objects.filter(provider=PROVIDER, external_id=external_id).first()
        if existing:
            return existing, False

        line_number = normalize_phone(data.get('line_number', ''))
        tracking = find_tracking_number(line_number, data.get('line', ''), companies=[company])
        user = tracking.user if tracking else None
        profile = getattr(user, 'profile', None)

        try:
            with transaction.atomic():
                call = Call.objects.create(
                    provider=PROVIDER,
                    external_id=external_id,
                    source=Call.Source.PBX,
                    direction=data['direction'],
                    status=data['status'],
                    client_phone=data['client_phone'],
                    company_phone=line_number or (tracking.number if tracking else ''),
                    started_at=data['started_at'],
                    answered_at=data.get('answered_at'),
                    ended_at=data.get('ended_at'),
                    duration_sec=data['duration_sec'],
                    talk_sec=data['talk_sec'],
                    tracking_number=tracking,
                    user=user,
                    # Компания — всегда компания ключа: звонок с её АТС не
                    # может оказаться в другой, даже если у сотрудника в
                    # профиле указана другая
                    company=company,
                    department=getattr(profile, 'department', None),
                    client=find_client(data['client_phone'], company=company),
                )
        except IntegrityError:
            # Тот же звонок пришёл параллельно и успел раньше
            return Call.objects.get(provider=PROVIDER, external_id=external_id), False
        return call, True

    @staticmethod
    def _attach_recording(call, upload):
        """
        Сохраняет запись. Возвращает её состояние для ответа АТС.

        Уже загруженную запись не заменяем: это свидетельство разговора,
        и второй файл с тем же идентификатором — повтор, а не исправление.
        """
        recording = CallRecording.objects.filter(call=call).first()
        if recording and recording.status == CallRecording.Status.READY and recording.file:
            return recording.status
        if upload is None:
            return recording.status if recording else 'none'

        extension = file_extension(upload.name)
        if recording is None:
            recording = CallRecording(call=call)
        recording.file.save(f'call_{call.pk}.{extension}', upload, save=False)
        recording.size_bytes = upload.size
        recording.content_type = INLINE_TYPES.get(extension, '')
        recording.duration_sec = call.talk_sec
        recording.status = CallRecording.Status.READY
        recording.error = ''
        recording.downloaded_at = timezone.now()
        try:
            recording.save()
        except IntegrityError:
            # Параллельный повтор успел сохранить свою копию
            return CallRecording.Status.READY
        return recording.status


class PbxHeartbeatView(_PbxView):
    """
    ``POST /api/calls/pbx/heartbeat/`` — АТС на связи, состояние линий.

    Тело — JSON: ``{"lines": [{"line": "a18", "connected": true}], "queued": 0}``.
    """

    parser_classes = [JSONParser]

    def post(self, request):
        serializer = PbxHeartbeatSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        problems = []
        if data.get('error'):
            problems.append(data['error'])
        offline = [line['line'] for line in data.get('lines', []) if not line['connected']]
        if offline:
            problems.append(f'не подключены линии: {", ".join(offline)}')
        # Очередь растёт, когда АТС не может отправить звонки: обычно это
        # ошибка в ключе или отказ на нашей стороне. Десяток — обычный
        # хвост после короткого обрыва интернета, больше — уже поломка
        if data['queued'] > 20:
            problems.append(f'не отправлено звонков: {data["queued"]}')

        details = {'lines': data.get('lines', []), 'queued': data['queued']}
        # Список номеров АТС шлёт не всегда: старая версия скрипта или база
        # FreePBX не ответила. Прежний тогда не затираем
        if 'extensions' in data:
            details['extensions'] = data['extensions']
        self.touch_state(request, error='; '.join(problems), details=details)
        return Response({'status': 'ok'})


class PbxEventView(_PbxView):
    """
    ``POST /api/calls/pbx/events/`` — что происходит со звонком сейчас.

    Тело — JSON: ``{"events": [{"event": "ringing", "call_id": "…",
    "line": "101", "client_phone": "998901234567"}]}``. События применяются
    по порядку. Линия без сотрудника — не ошибка: рабочий номер могли ещё
    не завести.
    """

    parser_classes = [JSONParser]

    def post(self, request):
        company = self.company(request)
        if company is None:
            return Response(
                {'detail': 'API-ключ не привязан ни к одной компании — звонки принять некуда.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = PbxEventsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        lines = {}
        shown = 0
        for item in serializer.validated_data['events']:
            line = item['line']
            if line not in lines:
                lines[line] = find_tracking_number('', line, companies=[company])
            tracking = lines[line]
            if tracking is None or tracking.user_id is None:
                continue
            live.register_event(
                item['event'], item['call_id'], normalize_phone(item['client_phone']),
                tracking.user_id, company.pk)
            shown += 1
        return Response({'status': 'ok', 'shown': shown})
