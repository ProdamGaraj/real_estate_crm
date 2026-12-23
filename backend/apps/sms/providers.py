"""
Клиенты SMS-провайдеров: Eskiz и SMS Xabar (Play Mobile).

- Eskiz — по официальной документации
  (https://documenter.getpostman.com/view/663428/RzfmES4z). Вход по почте и
  паролю даёт токен на 30 дней; текст SMS должен пройти модерацию, а
  тестовый аккаунт отправляет только «Bu Eskiz dan test» и ещё два текста.
- Play Mobile — по открытым клиентам с GitHub, официальной документации у
  нас нет: absolutionsuz/playmobile-client, khakimjanovich/smsxabar,
  professor93/laravel-playmobile-client. Один запрос с HTTP Basic; адрес
  сервера Play Mobile выдаёт клиенту при заключении договора. Отчёты о
  доставке у Play Mobile настраиваются по договору, их формат неизвестен.

Чужой код не подключается пакетами: нужно два запроса на провайдера, а
зависимость от небольшой библиотеки стоит дороже, чем этот файл.
"""

import base64
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

USER_AGENT = 'CRM-Nedvizhimost/1.0'
# Отправка идёт, пока человек ждёт ответа в окне или пока работает планировщик:
# долго ждать незачем, при отказе есть запасной провайдер
TIMEOUT = 15


class SmsProviderError(RuntimeError):
    """Провайдер отказал или не ответил."""


@dataclass
class SendResult:
    # Номер сообщения у провайдера: по нему придёт отчёт о доставке
    provider_message_id: str
    # Ответ провайдера словами провайдера
    provider_status: str = ''


def http_request(method, url, *, form=None, json_body=None, headers=None, timeout=TIMEOUT):
    """
    Запрос к провайдеру. Возвращает код ответа и тело.

    Код 4xx — тоже ответ: в нём провайдер объясняет отказ. Исключение только
    когда ответа нет вовсе.
    """
    body = None
    request_headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json'}
    if json_body is not None:
        body = json.dumps(json_body, ensure_ascii=False).encode('utf-8')
        request_headers['Content-Type'] = 'application/json'
    elif form is not None:
        body = urllib.parse.urlencode(form).encode('utf-8')
        request_headers['Content-Type'] = 'application/x-www-form-urlencoded'
    request_headers.update(headers or {})

    request = urllib.request.Request(url, data=body, method=method, headers=request_headers)
    try:
        with urllib.request.urlopen(
            request, context=ssl.create_default_context(), timeout=timeout,
        ) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read()
        except OSError:
            return exc.code, b''
    except OSError as exc:
        # URLError, таймаут, обрыв соединения
        reason = getattr(exc, 'reason', None) or exc
        host = urllib.parse.urlsplit(url).hostname or url
        raise SmsProviderError(f'{host} не отвечает: {reason}') from None


def _json(raw):
    try:
        return json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError, AttributeError):
        return None


def _text(raw, limit=200):
    try:
        return raw.decode('utf-8', 'replace').strip()[:limit]
    except AttributeError:
        return ''


def phone_digits(phone):
    """Провайдеры ждут номер одними цифрами: 998901234567."""
    return ''.join(ch for ch in phone if ch.isdigit())


class EskizProvider:
    BASE_URL = 'https://notify.eskiz.uz/api'
    # Отправитель по умолчанию — общий короткий номер Eskiz
    DEFAULT_SENDER = '4546'
    # Токен действует 30 дней; обновляем заранее, чтобы не упереться в отказ
    TOKEN_MAX_AGE = timedelta(days=25)

    # Итоги доставки, после которых состояние уже не изменится
    DELIVERED = {'DELIVRD', 'DELIVERED'}
    UNDELIVERED = {'UNDELIV', 'UNDELIVERABLE', 'UNDELIVERED', 'EXPIRED', 'REJECTD', 'REJECTED',
                   'DELETED', 'NACK', 'FAILED', 'ERROR'}

    name = 'Eskiz'

    def __init__(self, gateway):
        self.gateway = gateway

    # --- вход ---

    def _login(self):
        status, raw = http_request('POST', f'{self.BASE_URL}/auth/login', form={
            'email': self.gateway.login, 'password': self.gateway.password,
        })
        payload = _json(raw) or {}
        token = (payload.get('data') or {}).get('token') if isinstance(payload, dict) else None
        if status >= 400 or not token:
            if status in (401, 403) or status == 200:
                raise SmsProviderError('Eskiz не принял почту или пароль')
            raise SmsProviderError(self._refusal(status, raw, 'вход'))
        self.gateway.token = token
        self.gateway.token_obtained_at = timezone.now()
        if self.gateway.pk:
            self.gateway.save(update_fields=['token_encrypted', 'token_obtained_at'])
        return token

    def _token(self):
        obtained = self.gateway.token_obtained_at
        if self.gateway.token and obtained and timezone.now() - obtained < self.TOKEN_MAX_AGE:
            return self.gateway.token
        return self._login()

    def _call(self, method, path, form=None):
        """Запрос с токеном. На отказ в доступе входим заново и повторяем один раз."""
        url = f'{self.BASE_URL}{path}'
        token = self._token()
        status, raw = http_request(method, url, form=form, headers={'Authorization': f'Bearer {token}'})
        if status == 401:
            token = self._login()
            status, raw = http_request(method, url, form=form, headers={'Authorization': f'Bearer {token}'})
        return status, raw

    @staticmethod
    def _refusal(status, raw, action):
        """Отказ словами самого Eskiz: по ним ищется причина."""
        payload = _json(raw)
        message = None
        if isinstance(payload, dict):
            message = payload.get('message') or payload.get('errors') or payload.get('error')
            if isinstance(message, dict):
                # {"mobile_phone": ["…"], "message": ["…"]}
                message = '; '.join(
                    ' '.join(v) if isinstance(v, list) else str(v) for v in message.values()
                )
            elif isinstance(message, list):
                message = '; '.join(str(v) for v in message)
        message = message or _text(raw) or 'без пояснения'
        return f'Eskiz отказал ({action}, код {status}): {message}'

    # --- операции ---

    def check(self):
        """Проверить вход и узнать баланс. Ничего не отправляет."""
        self._login()
        status, raw = self._call('GET', '/user/get-limit')
        payload = _json(raw)
        if status >= 400 or not isinstance(payload, dict):
            raise SmsProviderError(self._refusal(status, raw, 'баланс'))
        info = 'Вход выполнен'
        balance = (payload.get('data') or {}).get('balance')
        if balance is not None:
            try:
                balance = f'{float(balance):,.0f}'.replace(',', ' ')
            except (TypeError, ValueError):
                pass
            info += f', баланс: {balance}'
        return info + self._sender_note()

    def _sender_note(self):
        """
        Есть ли у аккаунта указанное имя отправителя.

        С чужим именем SMS не доставляются, а отказ приходит позже и
        непонятный (DELETED). Не удалось спросить — молчим: вход-то верный.
        """
        sender = self.gateway.sender
        if not sender or sender == self.DEFAULT_SENDER:
            return ''
        status, raw = self._call('GET', '/nick/me')
        names = _json(raw)
        if status >= 400 or not isinstance(names, list) or sender in names:
            return ''
        return f'. Отправителя «{sender}» у аккаунта нет' + (f', есть: {", ".join(map(str, names))}' if names else '')

    # --- модерация текстов ---

    def templates(self):
        """Тексты аккаунта и что решила модерация."""
        status, raw = self._call('GET', '/user/templates')
        payload = _json(raw)
        rows = payload.get('result') if isinstance(payload, dict) else None
        if status >= 400 or not isinstance(rows, list):
            raise SmsProviderError(self._refusal(status, raw, 'список шаблонов'))
        return [
            {'id': row.get('id'), 'text': row.get('original_text') or row.get('template') or '',
             'status': str(row.get('status') or '')}
            for row in rows if isinstance(row, dict)
        ]

    def submit_template(self, text):
        """Отдать текст на модерацию."""
        status, raw = self._call('POST', '/user/template', form={'template': text})
        payload = _json(raw)
        if status >= 400 or (isinstance(payload, dict) and payload.get('status') == 'error'):
            raise SmsProviderError(self._refusal(status, raw, 'модерация'))

    def send(self, message, callback_url=''):
        form = {
            'mobile_phone': phone_digits(message.phone),
            'message': message.text,
            'from': self.gateway.sender or self.DEFAULT_SENDER,
        }
        # Eskiz ходит только на публичный адрес; локальный адрес отчётов ему бесполезен
        if callback_url.startswith('https://'):
            form['callback_url'] = callback_url
        status, raw = self._call('POST', '/message/sms/send', form=form)
        payload = _json(raw)
        if status >= 400 or not isinstance(payload, dict) or payload.get('status') == 'error':
            raise SmsProviderError(self._refusal(status, raw, 'отправка'))
        message_id = payload.get('id') or (payload.get('data') or {}).get('id')
        if not message_id:
            raise SmsProviderError(self._refusal(status, raw, 'отправка'))
        return SendResult(provider_message_id=str(message_id), provider_status=str(payload.get('status') or ''))

    @classmethod
    def parse_report(cls, payload):
        """
        Отчёт о доставке: номера, по которым искать сообщение, и статус.

        С ``id`` из ответа на отправку совпадает ``request_id``;
        ``message_id`` — внутренний номер Eskiz, на всякий случай ищем и по нему.
        """
        ids = [str(payload[key]) for key in ('message_id', 'request_id', 'id', 'user_sms_id')
               if payload.get(key) not in (None, '')]
        status = str(payload.get('status') or '').strip().upper()
        return ids, status

    @classmethod
    def outcome(cls, status):
        """DELIVERED, UNDELIVERED или None, если доставка ещё идёт."""
        if status in cls.DELIVERED:
            return 'DELIVERED'
        if status in cls.UNDELIVERED:
            return 'UNDELIVERED'
        return None


class PlayMobileProvider:
    # Адрес из открытых клиентов; у конкретного договора он может быть другим
    DEFAULT_URL = 'https://send.smsxabar.uz/broker-api/send'
    SEND_PATH = '/broker-api/send'

    name = 'SMS Xabar'

    # Коды ошибок из открытых клиентов (absolutionsuz/playmobile-client)
    ERRORS = {
        100: 'внутренняя ошибка сервера',
        101: 'синтаксическая ошибка в запросе',
        102: 'аккаунт заблокирован',
        103: 'не задан канал отправки',
        104: 'некорректный приоритет',
        105: 'слишком много номеров сообщений',
        202: 'не указан получатель',
        205: 'не указан номер сообщения',
        401: 'не указан отправитель',
        404: 'пустой текст',
        405: 'неверный формат текста',
        406: 'недопустимый текст',
    }

    def __init__(self, gateway):
        self.gateway = gateway

    def _url(self):
        """Принимаем и полный адрес, и только сервер: путь у всех клиентов один."""
        url = (self.gateway.api_url or self.DEFAULT_URL).strip().rstrip('/')
        if urllib.parse.urlsplit(url).path in ('', '/'):
            url += self.SEND_PATH
        return url

    def _post(self, payload):
        credentials = f'{self.gateway.login}:{self.gateway.password}'.encode('utf-8')
        return http_request('POST', self._url(), json_body=payload, headers={
            'Authorization': 'Basic ' + base64.b64encode(credentials).decode('ascii'),
        })

    def _refusal(self, status, raw):
        if status in (401, 403):
            return 'SMS Xabar не принял логин или пароль'
        if status == 404:
            return 'SMS Xabar: адрес API не найден, проверьте его в договоре'
        payload = _json(raw)
        if isinstance(payload, dict) and payload.get('error-code') is not None:
            code = payload.get('error-code')
            try:
                known = self.ERRORS.get(int(code))
            except (TypeError, ValueError):
                known = None
            description = payload.get('error-description') or known or 'без пояснения'
            return f'SMS Xabar отказал (код {code}): {description}'
        return f'SMS Xabar ответил ошибкой {status}: {_text(raw) or "без пояснения"}'

    @staticmethod
    def message_id(message):
        """Номер сообщения для Play Mobile: буквы и цифры, уникален на весь аккаунт."""
        return f'crm{message.pk:010d}'

    def check(self):
        """
        Проверить логин и пароль, ничего не отправляя.

        Отдельного запроса для проверки у Play Mobile нет. Пустой список
        сообщений сервер отклоняет как ошибку запроса, но только после
        проверки логина — по коду отказа и видно, приняты ли данные входа.
        """
        status, raw = self._post({'messages': []})
        if status in (401, 403, 404) or status >= 500:
            raise SmsProviderError(self._refusal(status, raw))
        return 'Логин и пароль приняты (без отправки SMS)'

    def send(self, message, callback_url=''):
        if not self.gateway.sender:
            raise SmsProviderError('SMS Xabar: не указан отправитель из договора')
        message_id = self.message_id(message)
        status, raw = self._post({'messages': [{
            'recipient': phone_digits(message.phone),
            'message-id': message_id,
            'sms': {
                'originator': self.gateway.sender,
                'content': {'text': message.text},
            },
        }]})
        if status >= 400:
            raise SmsProviderError(self._refusal(status, raw))
        # Успех — 200 с текстом «Request is received»
        return SendResult(provider_message_id=message_id, provider_status=_text(raw, 32))


PROVIDERS = {
    'ESKIZ': EskizProvider,
    'PLAYMOBILE': PlayMobileProvider,
}


def provider_for(gateway):
    return PROVIDERS[gateway.provider](gateway)
