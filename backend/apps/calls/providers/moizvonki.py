"""
Клиент к API «Мои Звонки» (moizvonki.ru).

Как это работает у них. На телефон менеджера ставится приложение, оно
отправляет журнал звонков и записи разговоров в их облако. Наружу облако
отдаёт их по HTTP-API. Своё приложение под Android писать не нужно —
и не получится: начиная с Android 10 запись разговора доступна только
системным приложениям, поэтому любой сторонний клиент упирается в то же
ограничение, что и мы.

Записи в их облаке живут ограниченное время (по их условиям — 30 дней).
Это не срок хранения, а окно, за которое файл нужно успеть забрать:
дальше мы держим запись у себя столько, сколько нужно компании.

Протокол: один POST на ``https://<кабинет>.moizvonki.ru/api/v1``, тело —
JSON, метод указывается полем ``action``. Ключи доступа идут в том же
теле, заголовков авторизации нет.

Важная особенность: при ошибке сервис отвечает HTTP 200 и кладёт описание
в поле ``error``. Проверять код ответа бесполезно — проверяем поле, иначе
неудачный запрос выглядит как пустая выгрузка, и загрузчик молча сдвинет
позицию, потеряв звонки.

Состав полей в ответе ``calls.list`` в открытой документации не описан —
он восстановлен по сторонним интеграциям. Поэтому разбор ниже терпим к
именам: каждое поле ищется среди нескольких вариантов написания, а
незнакомые игнорируются. Перед первым запуском на боевом кабинете состав
полей надо сверить командой ``pull_calls --probe``: она показывает одну
запись как есть, ничего не сохраняя.
"""

import json
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timezone as dt_timezone

# Тот же User-Agent, что у загрузчика курсов валют: наружу не уходит
# ничего, что указывало бы на конкретную компанию или сотрудника
USER_AGENT = 'CRM-Nedvizhimost/1.0'

DEFAULT_TIMEOUT = 30
# Больше за раз сервис всё равно не отдаёт, а меньше — лишние заходы
PAGE_SIZE = 100


class MoizvonkiError(RuntimeError):
    """Ошибка на стороне сервиса или в настройках доступа."""


class MoizvonkiClient:
    """Минимальный клиент: столько, сколько нужно загрузчику."""

    def __init__(self, account, user_name, api_key, timeout=DEFAULT_TIMEOUT):
        if not account or not user_name or not api_key:
            raise MoizvonkiError(
                'Не заданы доступы к «Моим Звонкам»: нужны кабинет, пользователь и ключ API.'
            )
        self.account = account
        self.user_name = user_name
        self.api_key = api_key
        self.timeout = timeout

    @property
    def url(self):
        return f'https://{self.account}.moizvonki.ru/api/v1'

    def _call(self, action, **params):
        payload = {
            'action': action,
            'user_name': self.user_name,
            'api_key': self.api_key,
            **params,
        }
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'User-Agent': USER_AGENT,
            },
            method='POST',
        )
        try:
            with urllib.request.urlopen(
                request, context=ssl.create_default_context(), timeout=self.timeout
            ) as response:
                body = json.loads(response.read().decode('utf-8'))
        except urllib.error.URLError as exc:
            raise MoizvonkiError(f'Сервис недоступен: {exc}') from exc
        except json.JSONDecodeError as exc:
            raise MoizvonkiError('Сервис вернул не JSON') from exc

        # Ошибку сервис кладёт в тело при коде 200 — см. примечание выше
        if isinstance(body, dict) and body.get('error'):
            raise MoizvonkiError(str(body['error']))
        return body

    def list_calls(self, from_id=None, max_results=PAGE_SIZE):
        """
        Страница журнала звонков, начиная с указанного идентификатора.

        Возвращает кортеж ``(записи, остаток)``. Остаток — сколько звонков
        сервис ещё готов отдать после этой страницы; по нему загрузчик
        понимает, нужен ли следующий заход.
        """
        params = {'max_results': max_results}
        if from_id:
            params['from_id'] = from_id

        body = self._call('calls.list', **params)
        records = body.get('calls') or body.get('results') or body.get('data') or []
        remains = body.get('results_remains') or 0
        return records, int(remains or 0)


def _first(record, *names, default=None):
    """Первое непустое значение среди нескольких вариантов имени поля."""
    for name in names:
        value = record.get(name)
        if value not in (None, ''):
            return value
    return default


def _as_datetime(value):
    """
    Время звонка в виде ``datetime`` с часовым поясом.

    Сервис отдаёт его то меткой Unix, то строкой — встречались оба вида,
    поэтому разбираем оба и не падаем на третьем.
    """
    if value in (None, ''):
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=dt_timezone.utc)
    text = str(value).strip()
    if text.isdigit():
        return datetime.fromtimestamp(int(text), tz=dt_timezone.utc)
    for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M:%S%z'):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_timezone.utc)
    return None


def _as_int(value):
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0


def parse_call(record):
    """
    Запись сервиса — в понятные нам поля.

    Возвращает словарь; ``external_id`` обязателен, без него звонок не
    сохраняем: не будет защиты от повторной загрузки.
    """
    external_id = _first(record, 'db_call_id', 'call_id', 'id')
    if external_id in (None, ''):
        return None

    raw_direction = str(_first(record, 'direction', 'call_type', default='')).lower()
    direction = 'in' if raw_direction.startswith(('in', 'вх')) else 'out'

    raw_status = str(_first(record, 'disposition', 'status', 'result', default='')).lower()
    started_at = _as_datetime(_first(record, 'start_time', 'date', 'created', 'timestamp'))
    talk_sec = _as_int(_first(record, 'talk_duration', 'talk_time', 'billsec', default=0))
    duration_sec = _as_int(_first(record, 'duration', 'call_duration', default=0)) or talk_sec

    if raw_status.startswith(('answer', 'отвеч', 'success')) or talk_sec > 0:
        status = 'answered'
    elif raw_status.startswith(('busy', 'занят')):
        status = 'busy'
    elif raw_status.startswith(('cancel', 'отмен')):
        status = 'canceled'
    elif raw_status.startswith(('noanswer', 'no_answer', 'missed', 'недоз', 'пропущ')):
        status = 'no_answer'
    else:
        status = 'failed'

    return {
        'external_id': str(external_id),
        'direction': direction,
        'status': status,
        'client_phone': str(_first(record, 'client_phone', 'remote_number', 'contact_phone', default='') or ''),
        'company_phone': str(_first(record, 'user_phone', 'local_number', 'line', default='') or ''),
        'device_id': str(_first(record, 'device_id', 'user_id', 'line_id', default='') or ''),
        'started_at': started_at,
        'duration_sec': duration_sec,
        'talk_sec': min(talk_sec, duration_sec) if duration_sec else talk_sec,
        'recording_url': _first(record, 'record_url', 'recording_url', 'file_url', default='') or '',
    }
