"""
Обращения к API 1С — **единственное место, которое зависит от его формата**.

API делает интегратор 1С, и описания пока нет. Здесь реализован вариант,
который мы предлагаем сами (файл crm-plans/2026-12-22-1c-api-predlozhenie-ru.html). Если итоговый
будет другим, меняется этот файл, а очередь, раскладка и сверка остаются.
"""

import base64
import ipaddress
import json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = 'CRM-Nedvizhimost/1.0'
TIMEOUT = 30
MAX_RESPONSE = 20 * 1024 * 1024
PAGE_SIZE = 500


class OneCError(RuntimeError):
    """Отказ 1С или недоступность сети."""

    def __init__(self, message, unavailable=False, server_error=False):
        super().__init__(message)
        # Сбой внутри 1С: виноват может быть и один договор, и вся база
        self.server_error = server_error
        # 1С не отвечает или не пускает: остальные запросы закончатся тем же
        self.unavailable = unavailable


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Переадресация увела бы логин и данные клиентов на чужой адрес."""

    def redirect_request(self, *args, **kwargs):
        return None


def check_address(url):
    """Только https и только внешний адрес: иначе через настройку читалась бы внутренняя сеть сервера."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username:
        raise OneCError('Адрес API должен начинаться с https:// и не содержать логина.', unavailable=True)
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        raise OneCError(f'Адрес {parts.hostname} не найден.', unavailable=True) from None
    if any(not ipaddress.ip_address(item[4][0].split('%')[0]).is_global for item in found):
        raise OneCError(f'Адрес {parts.hostname} ведёт во внутреннюю сеть.', unavailable=True)


class OneCClient:
    def __init__(self, base_url, login, password):
        self.base_url = base_url.rstrip('/')
        token = base64.b64encode(f'{login}:{password}'.encode()).decode('ascii')
        self.headers = {'Authorization': f'Basic {token}', 'User-Agent': USER_AGENT,
                        'Accept': 'application/json'}

    def _call(self, method, path, body=None, **params):
        url = f'{self.base_url}/{path}'
        check_address(url)
        if params:
            url = f'{url}?{urllib.parse.urlencode(params)}'
        data = None
        headers = dict(self.headers)
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode('utf-8')
            headers['Content-Type'] = 'application/json; charset=utf-8'
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        opener = urllib.request.build_opener(
            _NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        try:
            with opener.open(request, timeout=TIMEOUT) as response:
                raw = response.read(MAX_RESPONSE + 1)
        except urllib.error.HTTPError as exc:
            raise self._refusal(exc) from None
        except OSError as exc:
            reason = getattr(exc, 'reason', None) or exc
            raise OneCError(f'1С не отвечает: {reason}', unavailable=True) from None
        if len(raw) > MAX_RESPONSE:
            raise OneCError('Ответ 1С слишком большой.', unavailable=True)
        if not raw.strip():
            return {}
        try:
            answer = json.loads(raw.decode('utf-8-sig'))
        except ValueError:
            raise OneCError('1С вернула не JSON.', unavailable=True) from None
        if not isinstance(answer, dict):
            raise OneCError('1С вернула ответ неизвестного вида.', unavailable=True)
        return answer

    @staticmethod
    def _refusal(exc):
        if exc.code in (401, 403):
            return OneCError('1С не приняла логин и пароль.', unavailable=True)
        try:
            message = str(json.loads(exc.read(10_000).decode('utf-8-sig'))['error'])[:500]
        except (ValueError, KeyError, TypeError, OSError):
            message = 'без пояснения'
        return OneCError(f'1С ответила ошибкой {exc.code}: {message}',
                         unavailable=exc.code == 429 or 300 <= exc.code < 400,
                         server_error=exc.code >= 500)

    def ping(self):
        return self._call('GET', 'ping')

    def send_contract(self, payload):
        """Создаёт договор или целиком заменяет его данные и график."""
        return self._call('PUT', f"contracts/{payload['id']}", body=payload)

    def get_payments(self, cursor=''):
        """Страница изменений: ``{'payments': [...], 'cursor': '...', 'has_more': bool}``."""
        return self._call('GET', 'payments', cursor=cursor, limit=PAGE_SIZE)


def client_for(connection):
    try:
        password = connection.password
    except ValueError:
        # Сменился SECRET_KEY сервера
        raise OneCError('Пароль 1С не читается: введите его заново.', unavailable=True) from None
    return OneCClient(connection.base_url, connection.login, password)
