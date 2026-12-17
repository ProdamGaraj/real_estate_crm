"""
Разбор ответов формы Meta.

Ответ приходит списком ``[{"name": "phone_number", "values": ["+998…"]}]``.
У стандартных вопросов имена известны, а у своих Meta составляет имя из
текста вопроса: «Telefon raqamingiz?» превращается в
``telefon_raqamingiz?``. Поэтому телефон и имя ищутся сначала по
стандартным именам, а затем по смыслу вопроса.
"""

import re
from datetime import datetime

from django.utils import timezone

from apps.crm.attribution import UTM_FIELDS
from apps.crm.phones import normalize_phone

PHONE_FIELDS = ('phone_number', 'phone', 'work_phone_number')
PHONE_HINT = re.compile(r'phone|telefon|телефон|raqam|рақам|номер', re.I)
NAME_FIELDS = ('full_name', 'name')
NAME_HINT = re.compile(r'^(ism|имя|исм|фио|ф\.и\.о|f\.?i\.?sh|your_name|ismingiz|исмингиз|как_вас_зовут)', re.I)

# Короче местного номера или длиннее международного (E.164) — не телефон
MIN_PHONE_DIGITS = 9
MAX_PHONE_DIGITS = 15


def as_phone(value):
    """
    Номер в едином виде или None, если это не номер.

    В поле со своим вопросом люди пишут и два номера подряд — берём первый
    разборчивый.
    """
    text = str(value or '')
    for part in [text, *re.split(r'[,;/]', text)]:
        digits = re.sub(r'\D', '', part)
        if MIN_PHONE_DIGITS <= len(digits) <= MAX_PHONE_DIGITS:
            return normalize_phone(digits)
    return None


def parse_answers(field_data):
    """
    Делит ответы формы на телефон, имя, UTM-метки и остальное.

    Метки приходят вместе с ответами, если в форме заданы скрытые поля
    («Параметры отслеживания»): человек их не видит и не заполняет.

    Возвращает ``(телефон | None, имя, метки, [(вопрос, ответ), …])``.
    """
    answers = []
    for item in field_data or []:
        values = [str(v).strip() for v in item.get('values') or [] if str(v).strip()]
        if item.get('name') and values:
            answers.append((str(item['name']), ', '.join(values)))
    by_name = dict(answers)
    utm = {name.lower(): value for name, value in answers if name.lower() in UTM_FIELDS}
    used = {name for name in by_name if name.lower() in UTM_FIELDS}

    phone = None
    candidates = [n for n in PHONE_FIELDS if n in by_name]
    candidates += [n for n, _ in answers if n not in candidates and n not in used and PHONE_HINT.search(n)]
    for name in candidates:
        phone = as_phone(by_name[name])
        if phone:
            used.add(name)
            break

    full_name = ''
    for name in NAME_FIELDS:
        if by_name.get(name):
            full_name = by_name[name]
            used.add(name)
            break
    if not full_name:
        parts = [n for n in ('first_name', 'last_name') if by_name.get(n)]
        full_name = ' '.join(by_name[n] for n in parts)
        used.update(parts)
    if not full_name:
        for name, value in answers:
            if name not in used and NAME_HINT.search(name):
                full_name = value
                used.add(name)
                break

    rest = [(n.replace('_', ' ').strip(), v) for n, v in answers if n not in used]
    return phone, full_name[:255], utm, rest


def parse_time(value):
    """Время Meta («2026-12-15T08:49:14+0000») или None."""
    try:
        return datetime.strptime(str(value), '%Y-%m-%dT%H:%M:%S%z')
    except ValueError:
        return None


def build_notes(lead, rest):
    """Комментарий к заявке: откуда лид и что человек ответил в форме."""
    lines = ['Лид из рекламы Meta.']
    for key, label in (
        ('campaign_name', 'Кампания'), ('adset_name', 'Группа объявлений'), ('ad_name', 'Объявление'),
    ):
        if lead.get(key):
            lines.append(f'{label}: {lead[key]}')
    created = parse_time(lead.get('created_time'))
    if created:
        lines.append(f'Оставил заявку: {timezone.localtime(created):%d.%m.%Y %H:%M}')
    lines += [f'{question}: {answer}' for question, answer in rest]
    return '\n'.join(lines)
