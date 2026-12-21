"""
Загрузка лидов из Excel в «Заявки» — колонка «Новый лид».

Лиды с таргета приходят выгрузкой из рекламного кабинета: имя, телефон,
когда человек оставил заявку. В CRM их надо обзвонить, поэтому каждая
строка становится заявкой в статусе «Новый лид», а человек — карточкой
клиента.

Повторный номер новой карточки не создаёт: клиент ищется по телефону в
любом написании — тем же способом, что и заявка с сайта партнёра
(`apps/crm/views.py`), иначе на одного человека заводилась бы вторая
карточка. Имя в существующей карточке не затирается: менеджер мог уточнить
ФИО, а в рекламной форме человек пишет одно слово.

Повторный запуск того же файла ничего не дублирует: в заметках заявки
остаётся метка импорта, и клиенты с такой меткой пропускаются.

    python manage.py import_leads leads.xlsx --company 5             # проба
    python manage.py import_leads leads.xlsx --company 5 --limit 5 --apply
    python manage.py import_leads leads.xlsx --company 5 --apply

Пробный запуск выполняет ту же работу в транзакции и откатывает её,
поэтому числа в нём совпадают с настоящим запуском.
"""

import re
from collections import OrderedDict

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import F, Q

from apps.crm.models import (
    Application, ApplicationLog, ApplicationStatus, Client, ClientPhoneNumber, PreciseSource,
)
from apps.crm.phones import normalize_phone
from permissions.models import Company

# Статус, в котором лид попадает на доску. Код берётся из справочника
# «Статусы заявок»; «Новый лид» — первая колонка канбана
NEW_LEAD_CODE = 'NEW'

# Названия столбцов в выгрузке рекламного кабинета. Файл приходит на
# узбекском, поэтому у каждого поля несколько допустимых написаний
COLUMNS = {
    'name': ('Ism', 'Имя', 'Name', 'ФИО'),
    'phone': ('Telefon', 'Телефон', 'Phone'),
    'phone_raw': ('Formada yozilgani', 'Как введено', 'Raw'),
    'when': ('Birinchi yozilgan vaqt', 'Когда записался', 'Время'),
    'times': ('Necha marta yozilgan', 'Сколько раз', 'Обращений'),
}


class Command(BaseCommand):
    help = ('Загружает лидов из Excel в «Заявки» со статусом «Новый лид». '
            'Без --apply только показывает, что будет создано')

    def add_arguments(self, parser):
        parser.add_argument('path', help='Путь к файлу .xlsx')
        parser.add_argument('--company', type=int, required=True,
                            help='ID компании, которой принадлежат лиды')
        parser.add_argument('--sheet', default=None,
                            help='Лист книги (по умолчанию первый)')
        parser.add_argument('--source', default=Application.ApplicationSource.SOCIAL_MEDIA,
                            choices=[c[0] for c in Application.ApplicationSource.choices],
                            help='Источник заявки (по умолчанию SOCIAL_MEDIA — «Соц.сети»)')
        parser.add_argument('--precise-source', default='Таргет',
                            help='Точный источник; пустая строка — не заполнять')
        parser.add_argument('--author', default=None,
                            help='Логин сотрудника в поле «Кем создана»; без него '
                                 'в списке будет пометка «Система»')
        parser.add_argument('--tag', default=None,
                            help='Метка импорта (по умолчанию имя файла)')
        parser.add_argument('--limit', type=int, default=None,
                            help='Взять только первые N строк — для пробной загрузки')
        parser.add_argument('--apply', action='store_true',
                            help='Создать записи (без ключа — пробный запуск)')

    def handle(self, *args, path, company, sheet, source, precise_source, author, tag,
               limit, apply, **options):
        out = self.stdout
        rows = self._read(path, sheet, limit)
        tag = tag or re.sub(r'\.xlsx?$', '', path.replace('\\', '/').split('/')[-1])
        marker = f'Метка импорта: {tag}'

        company_obj = Company.objects.filter(pk=company).first()
        if company_obj is None:
            raise CommandError(f'Компания {company} не найдена.')

        # Статус проверяем по справочнику: если «Новый лид» переименовали или
        # удалили, заявки осели бы в колонке, которой нет на доске
        # Статус компании важнее общесистемного, поэтому своя запись идёт
        # первой. Условие пишется через Q: `company__in=[obj, None]` дало бы
        # SQL `IN (5, NULL)`, а NULL так не сравнивается, и общесистемный
        # статус не находился вовсе
        status_row = ApplicationStatus.objects.filter(
            Q(company=company_obj) | Q(company__isnull=True),
            code=NEW_LEAD_CODE, is_active=True,
        ).order_by(F('company_id').desc(nulls_last=True)).first()
        if status_row is None:
            raise CommandError(
                f'В справочнике «Статусы заявок» нет активного статуса с кодом {NEW_LEAD_CODE}. '
                'Заявки некуда положить — проверьте «Настройки → Статусы заявок».')

        author_obj = None
        if author:
            from django.contrib.auth import get_user_model
            author_obj = get_user_model().objects.filter(username=author).first()
            if author_obj is None:
                raise CommandError(f'Пользователь «{author}» не найден.')

        out.write(self.style.WARNING('ЗАГРУЗКА' if apply else 'ПРОБНЫЙ ЗАПУСК — ничего не изменится'))
        out.write(f'Файл: {path}')
        out.write(f'Строк в файле: {len(rows)}')
        out.write(f'Компания: №{company_obj.pk} «{company_obj.name}»')
        out.write(f'Статус заявки: «{status_row.name}» (код {status_row.code})')
        out.write(f'Источник: {dict(Application.ApplicationSource.choices)[source]}')
        out.write(f'Метка импорта: {tag}')

        # Телефоны компании одним запросом: по строке на лида база бы не
        # выдержала — в выгрузке сотни номеров
        known = {}
        for client_id, number in ClientPhoneNumber.objects.filter(
            client__company=company_obj,
        ).values_list('client_id', 'phone_number'):
            for key in self._keys(number):
                known.setdefault(key, client_id)

        # Клиенты, уже загруженные этим же файлом
        already = set(Application.objects.filter(
            company=company_obj, notes__contains=marker, is_deleted=False,
        ).values_list('client_id', flat=True))

        counters = OrderedDict([
            ('Создано клиентов', 0),
            ('Заявок на существующих клиентов', 0),
            ('Всего создано заявок', 0),
            ('Пропущено: уже загружены этим файлом', 0),
            ('Пропущено: повтор телефона внутри файла', 0),
            ('Пропущено: телефон не разобрать', 0),
        ])
        problems = []
        seen_in_file = {}

        with transaction.atomic():
            precise_obj = None
            if precise_source:
                precise_obj, _ = PreciseSource.objects.get_or_create(
                    company=company_obj, name=precise_source,
                    defaults={'created_by': author_obj},
                )

            for number, row in enumerate(rows, start=2):
                phone = self._pick_phone(row)
                if not phone:
                    counters['Пропущено: телефон не разобрать'] += 1
                    problems.append(f'строка {number}: телефон «{row.get("phone")}» не разобрать')
                    continue

                keys = self._keys(phone)
                hit = next((seen_in_file[k] for k in keys if k in seen_in_file), None)
                if hit:
                    counters['Пропущено: повтор телефона внутри файла'] += 1
                    problems.append(f'строка {number}: тот же номер, что в строке {hit}')
                    continue
                for key in keys:
                    seen_in_file[key] = number

                client_id = next((known[k] for k in keys if k in known), None)
                if client_id is None:
                    client = Client.objects.create(
                        full_name=(row.get('name') or '').strip() or 'Без имени',
                        company=company_obj, created_by=author_obj,
                    )
                    ClientPhoneNumber.objects.create(
                        client=client, phone_number=phone, is_primary=True)
                    for key in keys:
                        known[key] = client.pk
                    counters['Создано клиентов'] += 1
                else:
                    client = Client.objects.get(pk=client_id)
                    if client.pk in already:
                        counters['Пропущено: уже загружены этим файлом'] += 1
                        continue
                    # Имя из рекламной формы (часто одно слово) не затирает ФИО,
                    # уточнённое менеджером
                    if not client.full_name and row.get('name'):
                        client.full_name = row['name'].strip()
                        client.save(update_fields=['full_name', 'updated_at'])
                    counters['Заявок на существующих клиентов'] += 1

                application = Application.objects.create(
                    client=client, company=company_obj, status=status_row.code,
                    source=source, precise_source=precise_obj,
                    notes=self._notes(row, marker), created_by=author_obj,
                )
                ApplicationLog.objects.create(
                    application=application, user=author_obj,
                    action=f'Заявка заведена загрузкой лидов из файла. {marker}.',
                )
                counters['Всего создано заявок'] += 1

            if not apply:
                transaction.set_rollback(True)

        out.write('')
        out.write('Результат:' if apply else 'Будет сделано:')
        for label, value in counters.items():
            out.write(f'  {label}: {value}')

        if problems:
            out.write(self.style.WARNING(f'Строк с замечаниями: {len(problems)}'))
            for line in problems[:20]:
                out.write(f'  {line}')
            if len(problems) > 20:
                out.write(f'  ... и ещё {len(problems) - 20}')

        if apply:
            out.write(self.style.SUCCESS(
                f'Готово. Заявки видны в разделе «Заявки», колонка «{status_row.name}».'))
        else:
            out.write(self.style.WARNING(
                'Ничего не изменено. Чтобы загрузить, повторите команду с --apply'))

    # ─────────────────────────── служебное ───────────────────────────

    @staticmethod
    def _keys(number):
        """Ключи поиска телефона: единый вид и последние 9 цифр.

        Номера, записанные до нормализации, хранятся как введены, поэтому
        одного приведённого вида мало.
        """
        digits = re.sub(r'\D', '', str(number or ''))
        keys = set()
        if digits:
            keys.add(normalize_phone(digits))
            if len(digits) >= 9:
                keys.add(digits[-9:])
        return keys

    @staticmethod
    def _pick_phone(row):
        """Телефон из основного столбца, иначе из того, что человек ввёл сам."""
        for field in ('phone', 'phone_raw'):
            digits = re.sub(r'\D', '', str(row.get(field) or ''))
            if len(digits) >= 9:
                return normalize_phone(digits)
        return None

    @staticmethod
    def _notes(row, marker):
        lines = ['Лид с рекламы.']
        if row.get('name'):
            lines.append(f'Имя в форме: {row["name"]}')
        if row.get('when'):
            lines.append(f'Оставил заявку: {row["when"]}')
        if row.get('times'):
            lines.append(f'Обращений: {row["times"]}')
        lines.append(marker)
        return '\n'.join(lines)

    def _read(self, path, sheet, limit):
        try:
            import pandas as pd
        except ImportError as error:  # pragma: no cover
            raise CommandError(f'Нужна библиотека pandas: {error}') from error
        try:
            frame = pd.read_excel(path, sheet_name=sheet if sheet else 0)
        except FileNotFoundError:
            raise CommandError(f'Файл не найден: {path}') from None
        except Exception as error:
            raise CommandError(f'Не удалось прочитать файл: {error}') from error

        frame.columns = [str(c).strip() for c in frame.columns]
        found = {}
        for field, names in COLUMNS.items():
            for name in names:
                if name in frame.columns:
                    found[field] = name
                    break
        if 'phone' not in found and 'phone_raw' not in found:
            raise CommandError(
                'В файле нет столбца с телефоном. Ожидается один из: '
                + ', '.join(COLUMNS['phone'] + COLUMNS['phone_raw'])
                + f'. Есть столбцы: {", ".join(frame.columns)}')

        import pandas as pd
        rows = []
        for _, line in frame.iterrows():
            row = {}
            for field, column in found.items():
                value = line.get(column)
                row[field] = '' if pd.isna(value) else str(value).strip()
            if any(row.values()):
                rows.append(row)
        return rows[:limit] if limit else rows
