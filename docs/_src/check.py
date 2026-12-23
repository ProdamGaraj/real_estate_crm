"""
Сверка учебников с приложением:  python docs/_src/check.py

Учебник врёт незаметно: кнопку переименовали, а в тексте осталось прежнее
название. Здесь каждая подпись (``<span class="ui">``) ищется среди строк
интерфейса на языке учебника, каждый путь (``<span class="path">``) — среди
пунктов меню и вкладок настроек, а русский и узбекский тексты сверяются
между собой по составу глав.

Подпись, чей перевод есть в файлах, но код его больше не показывает, — тоже
расхождение: так в тексте оставались кнопки, убранные с экрана.

Чего в переводах нет, но на экране есть (клавиши, составные подписи),
перечислено в ``check_allow.txt`` — с причиной.
Код возврата 1 — есть расхождения.
"""

import html
import json
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
ROOT = SRC.parent.parent
LOCALES = ROOT / 'frontend-new' / 'src' / 'i18n' / 'locales'
TUTORIALS = ('manager', 'head', 'finance', 'docs', 'viewer', 'admin')
LANGS = ('ru', 'uz')


def clean(text):
    text = html.unescape(re.sub(r'<[^>]+>', '', text)).replace('\xa0', ' ')
    text = re.sub(r"[‘’ʻʼ`´]", "'", text)
    text = re.sub(r'[«»“”]', '"', text)
    return re.sub(r'\s+', ' ', text).strip()


def leaves(node, path=''):
    if isinstance(node, dict):
        for name, value in node.items():
            yield from leaves(value, f'{path}{name}.')
    elif isinstance(node, str):
        yield path[:-1], node


def key(text):
    return clean(text).strip(' .:…*').casefold()


def shown_keys():
    """Проверка «ключ перевода встречается в коде»: целиком или началом шаблона `раздел.${…}`."""
    source = '\n'.join(path.read_text(encoding='utf-8') for path in (ROOT / 'frontend-new' / 'src').rglob('*.ts*'))
    # Ключ попадает в t() и напрямую, и через переменную (labelKey: 'nav.calls')
    literals = set(re.findall(r"""['"]([A-Za-z_][\w.]*)['"]""", source))
    prefixes = tuple(found for found in re.findall(r'`([A-Za-z_][\w.]*)\$\{', source) if '.' in found)
    return lambda name: re.sub(r'_(one|few|many|other)$', '', name) in literals or name.startswith(prefixes)


def interface(lang, shown):
    """Строки интерфейса: точные и с подстановками ({{count}} → любое значение)."""
    exact, patterns = set(), []
    for name, value in leaves(json.loads((LOCALES / f'{lang}.json').read_text(encoding='utf-8'))):
        if not shown(name):
            continue
        if '{{' in value:
            parts = [re.escape(key(part)) for part in re.split(r'\{\{[^}]*\}\}', value)]
            if any(parts):
                patterns.append(re.compile(r'\s*.*?\s*'.join(parts) + r'\Z'))
            # «Все сотрудники (12)» в тексте пишут без счётчика
            exact.add(key(re.sub(r'\s*\(\{\{[^}]*\}\}\)', '', value)))
        exact.add(key(value))
    return exact, patterns


def server_strings():
    """Подписи, которые приходят с сервера: названия статусов, столбцов выгрузок, задач."""
    found = set()
    for path in (ROOT / 'backend').rglob('*.py'):
        if '.venv' in path.parts or path.name.startswith('test'):
            continue
        for literal in re.findall(r"'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"", path.read_text(encoding='utf-8')):
            found.add(key((literal[0] or literal[1]).split('{')[0]))
    found.discard('')
    return found


def allowed():
    rows = {}
    path = SRC / 'check_allow.txt'
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip() and not line.startswith('#'):
                label, _, reason = line.partition(' — ')
                rows[key(label)] = reason
    return rows


def menu(lang):
    data = json.loads((LOCALES / f'{lang}.json').read_text(encoding='utf-8'))
    source = (ROOT / 'frontend-new' / 'src' / 'utils' / 'settingsTabs.ts').read_text(encoding='utf-8')

    def lookup(dotted):
        node = data
        for part in dotted.split('.'):
            node = node[part]
        return key(node)

    sections = {key(value) for name, value in data['nav'].items() if isinstance(value, str)}
    tabs = {lookup(dotted) for dotted in re.findall(r"labelKey: '([^']+)'", source)}
    return sections, tabs, lookup('nav.settings')


def main():
    server, allow, shown, problems, checked = server_strings(), allowed(), shown_keys(), [], 0
    used = set()
    for lang in LANGS:
        exact, patterns = interface(lang, shown)
        sections, tabs, settings = menu(lang)
        for name in TUTORIALS:
            text = (SRC / f'body-{name}-{lang}.html').read_text(encoding='utf-8')
            for number, line in enumerate(text.splitlines(), start=1):
                where = f'body-{name}-{lang}.html:{number}'
                for raw in re.findall(r'<span class="ui">(.*?)</span>', line):
                    label, checked = key(raw), checked + 1
                    if label in exact or label in server or any(p.match(label) for p in patterns):
                        continue
                    if label in allow:
                        used.add(label)
                        continue
                    problems.append(f'{where}: нет в интерфейсе — «{clean(raw)}»')
                for raw in re.findall(r'<span class="path">(.*?)</span>', line):
                    parts, checked = [key(part) for part in re.split(r'<i>.*?</i>', raw)], checked + 1
                    if ' › '.join(parts) in allow:
                        used.add(' › '.join(parts))
                    elif parts[0] not in sections or (parts[0] == settings and parts[1:] and parts[1] not in tabs):
                        problems.append(f'{where}: нет такого раздела — «{" › ".join(clean(p) for p in re.split(r"<i>.*?</i>", raw))}»')
    for name in TUTORIALS:
        shapes = [re.findall(r'<section class="ch" id="(c\d+)"([^>]*)>|<(h4|ol class="steps")',
                             (SRC / f'body-{name}-{lang}.html').read_text(encoding='utf-8')) for lang in LANGS]
        if shapes[0] != shapes[1]:
            problems.append(f'body-{name}: главы и подразделы на русском и узбекском не совпадают')
    for label in sorted(set(allow) - used):
        problems.append(f'check_allow.txt: лишняя строка — «{label}»')
    print('\n'.join(problems))
    print(f'Проверено подписей и путей: {checked}, расхождений: {len(problems)}')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
