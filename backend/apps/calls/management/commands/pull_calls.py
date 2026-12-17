"""
Загрузка звонков и записей разговоров из облака поставщика.

Запускается по расписанию в контейнере планировщика. Celery в проекте
нет: всё фоновое — management-команды в цикле, и звонки не исключение.

Работа идёт в два прохода, и разделены они намеренно.

1. **Журнал.** Забираем список звонков начиная с того места, где
   остановились в прошлый раз. Позиция хранится в базе (``CallSyncState``),
   а не в памяти процесса: контейнер перезапускается, и иначе загрузчик
   каждый раз начинал бы с начала.
2. **Файлы.** Отдельно скачиваем записи для звонков, у которых они ещё не
   забраны. Если один файл не скачался, журнал всё равно загружен, а
   неудачная запись переживёт перезапуск и будет повторена — у неё
   считается число попыток.

Почему файлы забираем к себе, а не ссылаемся на облако: у поставщика они
живут ограниченное время (30 дней), после чего пропадают навсегда. Ссылка
в карточке сделки годичной давности должна работать и через год.

Повторный запуск безопасен: звонок узнаётся по паре «поставщик +
идентификатор», в базе на неё стоит ограничение уникальности.
"""

import os
import ssl
import urllib.error
import urllib.request

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.calls.models import Call, CallRecording, CallSyncState, TrackingNumber
from apps.calls.providers.moizvonki import (
    USER_AGENT,
    MoizvonkiClient,
    MoizvonkiError,
    parse_call,
)
from apps.crm.phones import normalize_phone, phone_search_variants

PROVIDER = 'moizvonki'
# Больше этого файл записи разговора быть не может даже у часовой беседы.
# Ограничение защищает диск, если по ссылке вдруг отдадут не то
MAX_RECORDING_BYTES = 64 * 1024 * 1024
# После стольких неудач перестаём долбиться: запись либо удалена у
# поставщика, либо ссылка битая, и бесконечные попытки только шумят в логе
MAX_ATTEMPTS = 5


class Command(BaseCommand):
    help = 'Загружает звонки и записи разговоров из облака «Мои Звонки»'

    def add_arguments(self, parser):
        parser.add_argument(
            '--probe',
            action='store_true',
            help=(
                'Показать одну запись журнала как её отдаёт сервис, ничего не '
                'сохраняя. Нужно при первом подключении кабинета: состав полей '
                'в их документации не описан и может отличаться.'
            ),
        )
        parser.add_argument(
            '--pages',
            type=int,
            default=20,
            help='Сколько страниц журнала забрать за один запуск (по умолчанию 20).',
        )
        parser.add_argument(
            '--skip-recordings',
            action='store_true',
            help='Только журнал, без скачивания файлов.',
        )
        parser.add_argument(
            '--recordings-limit',
            type=int,
            default=200,
            help='Сколько файлов скачивать за один запуск (по умолчанию 200).',
        )

    # ------------------------------------------------------------------

    def handle(self, *args, **options):
        account = getattr(settings, 'MOIZVONKI_ACCOUNT', '')
        if not account:
            # Не ошибка: раздел может работать на ручных звонках, пока
            # кабинет не подключён. Планировщик не должен падать из-за этого
            self.stdout.write('Кабинет «Моих Звонков» не настроен — пропускаю.')
            return

        try:
            client = MoizvonkiClient(
                account=account,
                user_name=getattr(settings, 'MOIZVONKI_USER', ''),
                api_key=getattr(settings, 'MOIZVONKI_API_KEY', ''),
            )
        except MoizvonkiError as exc:
            self.stderr.write(str(exc))
            return

        if options['probe']:
            self._probe(client)
            return

        state, _ = CallSyncState.objects.get_or_create(provider=PROVIDER, account=account)

        try:
            created = self._pull_journal(client, state, options['pages'])
        except MoizvonkiError as exc:
            state.last_error = str(exc)
            state.last_run_at = timezone.now()
            state.save(update_fields=['last_error', 'last_run_at'])
            self.stderr.write(f'Журнал не загружен: {exc}')
            return

        state.last_error = ''
        state.last_run_at = timezone.now()
        state.save(update_fields=['last_error', 'last_run_at'])
        self.stdout.write(f'Новых звонков: {created}')

        if not options['skip_recordings']:
            downloaded, failed = self._pull_recordings(options['recordings_limit'])
            self.stdout.write(f'Записей загружено: {downloaded}, с ошибкой: {failed}')

    # ------------------------------------------------------------------

    def _probe(self, client):
        """Одна запись журнала как есть — для сверки состава полей."""
        import json

        records, remains = client.list_calls(max_results=1)
        if not records:
            self.stdout.write('Журнал пуст.')
            return
        self.stdout.write(f'Всего доступно ещё: {remains}')
        self.stdout.write(json.dumps(records[0], ensure_ascii=False, indent=2))
        self.stdout.write('Разобрано нашим кодом:')
        self.stdout.write(json.dumps(parse_call(records[0]), ensure_ascii=False, indent=2, default=str))

    def _pull_journal(self, client, state, pages):
        created = 0
        from_id = state.last_external_id or None

        for _ in range(max(1, pages)):
            records, remains = client.list_calls(from_id=from_id)
            if not records:
                break

            for record in records:
                parsed = parse_call(record)
                if parsed is None:
                    continue
                if self._store_call(parsed):
                    created += 1
                from_id = parsed['external_id']

            # Позиция сохраняется после каждой страницы: если следующий
            # заход упадёт, уже разобранное не будет загружаться заново
            state.last_external_id = from_id or ''
            state.save(update_fields=['last_external_id'])

            if remains <= 0:
                break

        return created

    @transaction.atomic
    def _store_call(self, parsed):
        """
        Сохраняет звонок. Возвращает True, если запись новая.

        Звонок без времени начала пропускаем: по нему нельзя ни
        отсортировать список, ни построить отчёт, а исправить неоткуда.
        """
        if not parsed['started_at']:
            return False

        if Call.objects.filter(provider=PROVIDER, external_id=parsed['external_id']).exists():
            return False

        company_phone = normalize_phone(parsed['company_phone'])
        tracking = self._find_tracking_number(company_phone, parsed['device_id'])
        user = tracking.user if tracking else None
        profile = getattr(user, 'profile', None)

        try:
            call = Call.objects.create(
                provider=PROVIDER,
                external_id=parsed['external_id'],
                source=Call.Source.MOBILE,
                direction=parsed['direction'],
                status=parsed['status'],
                client_phone=parsed['client_phone'],
                company_phone=company_phone or '',
                started_at=parsed['started_at'],
                duration_sec=parsed['duration_sec'],
                talk_sec=parsed['talk_sec'],
                tracking_number=tracking,
                user=user,
                # Компания и отдел снимаются с сотрудника один раз, при
                # загрузке, и дальше не меняются: перевод менеджера не
                # должен уносить его прошлые разговоры в другой отдел
                company=getattr(profile, 'company', None) or (tracking.company if tracking else None),
                department=getattr(profile, 'department', None),
                client=self._find_client(parsed['client_phone']),
            )
        except IntegrityError:
            # Второй экземпляр загрузчика успел раньше — это нормально
            return False

        if parsed['recording_url']:
            CallRecording.objects.create(
                call=call,
                remote_url=parsed['recording_url'],
                status=CallRecording.Status.PENDING,
                duration_sec=parsed['talk_sec'],
            )

        return True

    @staticmethod
    def _find_tracking_number(company_phone, device_id):
        """
        Чей это аппарат.

        Сначала по идентификатору устройства — он точнее: номер в выгрузке
        может быть записан иначе или вовсе отсутствовать. Затем по номеру.
        """
        if device_id:
            found = TrackingNumber.objects.filter(
                external_id=device_id, is_active=True
            ).select_related('user', 'user__profile', 'company').first()
            if found:
                return found
        if company_phone:
            return TrackingNumber.objects.filter(
                number=company_phone, is_active=True
            ).select_related('user', 'user__profile', 'company').first()
        return None

    @staticmethod
    def _find_client(client_phone):
        """
        Клиент по номеру, если он один.

        Если номер нашёлся у нескольких карточек, не привязываем ни к
        какой: ошибочная привязка разговора к чужому клиенту хуже, чем её
        отсутствие — менеджер поправит вручную, а неверную связь никто не
        заметит.
        """
        from apps.crm.models import ClientPhoneNumber

        variants = phone_search_variants(client_phone)
        if not variants:
            return None

        from django.db.models import Q

        condition = Q()
        for variant in variants:
            condition |= Q(phone_number__contains=variant)

        client_ids = list(
            ClientPhoneNumber.objects.filter(condition)
            .values_list('client_id', flat=True)
            .distinct()[:2]
        )
        if len(client_ids) != 1:
            return None

        from apps.crm.models import Client

        return Client.objects.filter(pk=client_ids[0]).first()

    # ------------------------------------------------------------------

    def _pull_recordings(self, limit):
        """Скачивает файлы для звонков, где записи ещё нет."""
        pending = (
            CallRecording.objects
            .filter(status=CallRecording.Status.PENDING, attempts__lt=MAX_ATTEMPTS)
            .exclude(remote_url='')
            .select_related('call')
            .order_by('created_at')[:max(1, limit)]
        )

        downloaded = failed = 0
        for recording in pending:
            if self._download(recording):
                downloaded += 1
            else:
                failed += 1
        return downloaded, failed

    def _download(self, recording):
        recording.attempts += 1
        try:
            content, content_type = self._fetch(recording.remote_url)
        except urllib.error.HTTPError as exc:
            # 404/410 — файл у поставщика уже удалён. Повторять бессмысленно
            if exc.code in (404, 410):
                recording.status = CallRecording.Status.EXPIRED
                recording.error = f'Файл удалён у поставщика (HTTP {exc.code})'
                recording.save(update_fields=['status', 'error', 'attempts', 'updated_at'])
                return False
            return self._fail(recording, f'HTTP {exc.code}')
        except Exception as exc:  # noqa: BLE001 - причина уходит в поле error
            return self._fail(recording, str(exc))

        if not content:
            return self._fail(recording, 'Пустой файл')

        extension = self._extension(content_type, recording.remote_url)
        name = f'call_{recording.call_id}{extension}'

        recording.file.save(name, ContentFile(content), save=False)
        recording.size_bytes = len(content)
        recording.content_type = content_type or ''
        recording.status = CallRecording.Status.READY
        recording.error = ''
        recording.downloaded_at = timezone.now()
        recording.save()
        return True

    @staticmethod
    def _fetch(url):
        request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
        with urllib.request.urlopen(
            request, context=ssl.create_default_context(), timeout=60
        ) as response:
            # Читаем на байт больше предела: так отличаем ровно предельный
            # файл от обрезанного
            content = response.read(MAX_RECORDING_BYTES + 1)
            if len(content) > MAX_RECORDING_BYTES:
                raise ValueError('Файл больше допустимого размера')
            return content, response.headers.get_content_type()

    @staticmethod
    def _extension(content_type, url):
        by_type = {
            'audio/mpeg': '.mp3',
            'audio/mp3': '.mp3',
            'audio/wav': '.wav',
            'audio/x-wav': '.wav',
            'audio/ogg': '.ogg',
            'audio/mp4': '.m4a',
            'audio/aac': '.aac',
        }
        if content_type in by_type:
            return by_type[content_type]
        guessed = os.path.splitext(url.split('?')[0])[1].lower()
        return guessed if guessed in ('.mp3', '.wav', '.ogg', '.m4a', '.aac') else '.mp3'

    @staticmethod
    def _fail(recording, message):
        recording.error = message[:500]
        if recording.attempts >= MAX_ATTEMPTS:
            recording.status = CallRecording.Status.FAILED
        recording.save(update_fields=['error', 'attempts', 'status', 'updated_at'])
        return False
