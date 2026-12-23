"""
Что есть в разделе «Учебник».

Раздел не хранит своих текстов: он показывает те же файлы из каталога
``docs``, из которых собираются инструкции для печати и комплект по ГОСТ.
Поправили инструкцию — обновился и раздел, второго экземпляра нет.

Список составлен поимённо. Имена файлов из запроса сюда не попадают, поэтому
прочитать через раздел что-то ещё (в ``docs`` лежат и рабочие материалы)
нельзя: незнакомое обозначение просто не найдётся.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings

TUTORIAL_LANGUAGES = ('ru', 'uz')

# Учебник → собранные файлы для печати, по языкам
TUTORIALS = {
    'manager': {'ru': 'Инструкция-Менеджер-RU.html', 'uz': 'Yoriqnoma-Menejer-UZ.html'},
    'head': {'ru': 'Инструкция-Руководитель-RU.html', 'uz': 'Yoriqnoma-Boshliq-UZ.html'},
    'docs': {'ru': 'Инструкция-Оформление-RU.html', 'uz': 'Yoriqnoma-Rasmiylashtirish-UZ.html'},
    'finance': {'ru': 'Инструкция-Финансист-RU.html', 'uz': 'Yoriqnoma-Moliyachi-UZ.html'},
    'viewer': {'ru': 'Инструкция-Наблюдатель-RU.html', 'uz': 'Yoriqnoma-Kuzatuvchi-UZ.html'},
    'admin': {'ru': 'Инструкция-Администратор-RU.html', 'uz': 'Yoriqnoma-Administrator-UZ.html'},
}


@dataclass(frozen=True)
class Document:
    id: str
    group: str  # gost | tech | project
    title: str
    # Обозначение документа и стандарт либо одна строка о содержании
    note: str
    # Расширение → путь внутри docs. Первый — для просмотра на странице
    files: dict[str, str]


def _gost(number, name, title, code, standard):
    path = f'gost/out/{number}_{name}'
    return Document(f'gost-{number}', 'gost', title, f'{code} · {standard}',
                    {'pdf': f'{path}.pdf', 'docx': f'{path}.docx'})


DOCUMENTS = {document.id: document for document in (
    _gost('01', 'ТЗ_Техническое_задание', 'Техническое задание', 'ТЗ', 'ГОСТ 34.602-2020'),
    _gost('02', 'П2_Пояснительная_записка', 'Пояснительная записка к техническому проекту',
          'П2', 'ГОСТ Р 59795-2021'),
    _gost('03', 'П3_Описание_автоматизированных_функций', 'Описание автоматизированных функций',
          'П3', 'ГОСТ Р 59795-2021'),
    _gost('04', 'П5_Описание_информационного_обеспечения', 'Описание информационного обеспечения системы',
          'П5', 'ГОСТ Р 59795-2021'),
    _gost('05', 'ПА_Описание_программного_обеспечения', 'Описание программного обеспечения',
          'ПА', 'ГОСТ Р 59795-2021'),
    _gost('06', 'ПМ_Программа_и_методика_испытаний', 'Программа и методика испытаний',
          'ПМ', 'ГОСТ Р 59795-2021'),
    _gost('07', 'И3_Руководство_пользователя', 'Руководство пользователя', 'И3', 'ГОСТ Р 59795-2021'),
    _gost('08', '32_Руководство_системного_программиста', 'Руководство системного программиста',
          '32', 'ГОСТ 19.503-79'),
    _gost('09', '33_Руководство_программиста', 'Руководство программиста', '33', 'ГОСТ 19.504-79'),
    _gost('10', '12_Текст_программы', 'Текст программы (опись исходных текстов)', '12', 'ГОСТ 19.401-78'),
    _gost('11', '20_Ведомость_эксплуатационных_документов', 'Ведомость эксплуатационных документов',
          '20', 'ГОСТ 19.507-79'),
    Document('tech-calls', 'tech', 'Звонки колл-центра',
             'Приём звонков, записи разговоров, обмен с офисной АТС', {'md': 'tech/calls.md'}),
    Document('tech-pbx', 'tech', 'Сервер АТС',
             'Установка Asterisk, внутренние номера, отправка записей в CRM', {'md': 'tech/pbx.md'}),
    Document('tech-nginx', 'tech', 'Веб-сервер nginx',
             'Режимы HTTP и HTTPS, сертификаты, проверка состояния', {'md': 'tech/nginx.md'}),
    Document('tech-gost', 'tech', 'Сборка комплекта по ГОСТ',
             'Состав, реквизиты, как пересобрать документы', {'md': 'tech/gost.md'}),
    Document('project-requirements', 'project', 'Требования к CRM',
             'Исходные требования заказчика', {'docx': 'Требования к CRM_ТА.docx'}),
)}


def root() -> Path:
    return Path(settings.HANDBOOK_DIR)


def tutorial_source(tutorial: str, language: str) -> Path | None:
    """Текст учебника, из которого собирается файл для печати."""
    if tutorial not in TUTORIALS or language not in TUTORIAL_LANGUAGES:
        return None
    path = root() / '_src' / f'body-{tutorial}-{language}.html'
    return path if path.is_file() else None


def tutorial_print_file(tutorial: str, language: str) -> Path | None:
    name = TUTORIALS.get(tutorial, {}).get(language)
    path = root() / name if name else None
    return path if path and path.is_file() else None


def document_file(document: str, extension: str) -> Path | None:
    known = DOCUMENTS.get(document)
    name = known.files.get(extension) if known else None
    path = root() / name if name else None
    return path if path and path.is_file() else None


SECTION = re.compile(r'<section class="ch" id="(?P<id>c\d+)"(?: data-route="(?P<routes>[^"]*)")?>\s*'
                     r'<h3><em>\d+</em>(?P<title>.*?)</h3>', re.S)


@lru_cache(maxsize=32)
def _chapters(path: str, _changed: float) -> tuple:
    text = Path(path).read_text(encoding='utf-8')
    return tuple({
        'id': match['id'],
        # Заголовок отдаётся как есть, с HTML-сущностями: их раскрывает страница
        'title': re.sub(r'<[^>]+>', '', match['title']).strip(),
        'routes': (match['routes'] or '').split(),
    } for match in SECTION.finditer(text))


def chapters(path: Path) -> list[dict]:
    """
    Главы учебника и разделы CRM, о которых они рассказывают.

    По ним кнопка «?» в шапке открывает главу о текущем разделе. Файл
    перечитывается, только если изменился.
    """
    return list(_chapters(str(path), path.stat().st_mtime))


def tutorial_list() -> list[dict]:
    result = []
    for tutorial in TUTORIALS:
        languages = {language: chapters(path) for language in TUTORIAL_LANGUAGES
                     if (path := tutorial_source(tutorial, language))}
        if languages:
            result.append({'id': tutorial, 'languages': languages})
    return result
