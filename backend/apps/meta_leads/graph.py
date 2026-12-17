"""
Клиент к Graph API Meta: столько, сколько нужно для приёма лидов.

Токен передаётся в заголовке ``Authorization``, а не в адресе: адреса
оседают в журналах и в текстах ошибок. К каждому запросу прикладывается
``appsecret_proof`` — подпись токена секретом приложения. Заодно она сразу
показывает, что токен и секрет взяты из разных приложений: иначе это
всплыло бы только на проверке подписи первого лида.
"""

import hashlib
import hmac
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

GRAPH_URL = 'https://graph.facebook.com'
USER_AGENT = 'CRM-Nedvizhimost/1.0'

# Запрос выполняется, пока Meta ждёт ответа на уведомление, поэтому ждём
# недолго: не успели — лид доберёт планировщик
TIMEOUT = 6

# Документированные поля лида, те, что зависят от прав на рекламу, и площадка
# (Instagram или Facebook), которой в документации Meta нет
BASE_FIELDS = 'created_time,id,ad_id,form_id,field_data'
AD_FIELDS = 'campaign_name,adset_name,ad_name'
PLATFORM_FIELD = 'platform'
# От полного набора к обязательному: на каждый отказ просим меньше
LEAD_FIELD_SETS = (
    f'{BASE_FIELDS},{AD_FIELDS},{PLATFORM_FIELD}',
    f'{BASE_FIELDS},{AD_FIELDS}',
    f'{BASE_FIELDS},{PLATFORM_FIELD}',
)

# 190 — токен недействителен: повторять с меньшим набором полей бесполезно
CODE_BAD_TOKEN = 190


class MetaGraphError(RuntimeError):
    """Отказ Graph API или недоступность сети."""

    def __init__(self, message, code=None, unavailable=False):
        super().__init__(message)
        self.code = code
        # Сервис не ответил вовсе: следующий запрос, скорее всего, тоже зависнет
        self.unavailable = unavailable


class MetaGraphClient:
    def __init__(self, access_token, app_secret, timeout=TIMEOUT):
        self.access_token = access_token
        self.timeout = timeout
        self.proof = hmac.new(
            app_secret.encode('utf-8'), access_token.encode('utf-8'), hashlib.sha256,
        ).hexdigest()

    def _call(self, method, path, **params):
        params['appsecret_proof'] = self.proof
        query = urllib.parse.urlencode(params)
        url = f'{GRAPH_URL}/{settings.META_GRAPH_VERSION}/{path}'
        data = None
        if method == 'GET':
            url = f'{url}?{query}'
        else:
            data = query.encode('utf-8')

        request = urllib.request.Request(url, data=data, method=method, headers={
            'Authorization': f'Bearer {self.access_token}',
            'User-Agent': USER_AGENT,
        })
        try:
            with urllib.request.urlopen(
                request, context=ssl.create_default_context(), timeout=self.timeout,
            ) as response:
                body = response.read()
        except urllib.error.HTTPError as exc:
            raise self._refusal(exc) from None
        except OSError as exc:
            # URLError, таймаут, обрыв соединения
            reason = getattr(exc, 'reason', None) or exc
            raise MetaGraphError(f'Meta не отвечает: {reason}', unavailable=True) from None

        try:
            return json.loads(body.decode('utf-8'))
        except ValueError:
            raise MetaGraphError('Meta вернула не JSON') from None

    @staticmethod
    def _refusal(exc):
        """Отказ Meta словами самой Meta: по ним ищется причина."""
        try:
            error = json.loads(exc.read().decode('utf-8'))['error']
            code = error.get('code')
            message = error.get('error_user_msg') or error.get('message') or 'без пояснения'
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            return MetaGraphError(f'Meta ответила ошибкой {exc.code}', unavailable=exc.code >= 500)
        return MetaGraphError(f'Meta отказала (код {code}): {message}', code=code)

    def get_page(self, page_id):
        """Название страницы и её собственный токен (если токен даёт его получить)."""
        return self._call('GET', page_id, fields='id,name,access_token')

    def subscribe_page(self, page_id):
        """Просит Meta присылать уведомления о лидах этой страницы."""
        return self._call('POST', f'{page_id}/subscribed_apps', subscribed_fields='leadgen')

    def get_lead(self, leadgen_id):
        """
        Данные лида.

        Площадка и названия кампании доступны не каждому токену. Без них
        лид всё равно нужен, поэтому при отказе просим меньше полей.
        """
        for fields in LEAD_FIELD_SETS:
            try:
                return self._call('GET', leadgen_id, fields=fields)
            except MetaGraphError as exc:
                if exc.unavailable or exc.code == CODE_BAD_TOKEN:
                    raise
        return self._call('GET', leadgen_id, fields=BASE_FIELDS)
