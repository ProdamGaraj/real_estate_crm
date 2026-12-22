"""
Настраивает роли по таблице заказчика «Dostup xodimlarga» (20.12.2026).

    python manage.py setup_access_matrix                    # показать разницу
    python manage.py setup_access_matrix --apply            # изменить роли
    python manage.py setup_access_matrix --create-missing   # ещё и завести
                                                            # «РОП» и «Финансист» (в таблице — «Бухгалтер»)

Команда трогает только права, о которых говорит таблица: заявки, брони, сделки,
объекты, платежи и выгрузку списков. Остальное (задачи, встречи, дашборд,
отчёты, настройки) у ролей не меняется.

Чего в таблице нет и что решено за заказчика:

* право «скачивать лиды» распространено на клиентов, встречи, звонки и задачи:
  иначе та же база выгружалась бы из соседнего раздела. Договоры, брони,
  платежи и прайс кроме руководителей выгружает бухгалтер;
* менеджер правит и расторгает по-прежнему только свои договоры и платежи —
  если роли раньше дали больше, команда этого не отнимает.
"""

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from permissions.models import Permission, Role

SCOPES = ['SYSTEM', 'COMPANY', 'DEPARTMENT', 'OWN']
COMPANY, OWN, NO = 'COMPANY', 'OWN', None


class Keep:
    """Право нужно, область — какая есть; если права нет, выдаётся эта."""

    def __init__(self, default):
        self.default = default


ANY = Keep(COMPANY)
ANY_OWN = Keep(OWN)

# Роль → по каким кодам и названиям её узнать
ROLES = {
    'head': ('Руководитель', ('RUKOVODITEL', 'HEAD', 'DIRECTOR'), ('руководитель', 'директор')),
    'rop': ('РОП', ('ROP',), ('роп', 'руководитель отдела продаж')),
    'accountant': ('Финансист', ('BUXGALTER', 'BUHGALTER', 'ACCOUNTANT'), ('бухгалтер', 'финансист')),
    'manager': ('Менеджер', ('MANAGER',), ('менеджер',)),
    'operator': ('Оператор', ('OPERATOR',), ('оператор',)),
    'collector': ('Коллектор', ('COLLECTOR', 'KOLLEKTOR'), ('коллектор',)),
}
COLUMNS = tuple(ROLES)
LEADERS = (COMPANY, COMPANY, NO, NO, NO, NO)
OFFICE = (COMPANY, COMPANY, COMPANY, NO, NO, NO)

#                           head     rop      accountant manager  operator collector
MATRIX = {
    ('APPLICATION', 'VIEW'):   (COMPANY, COMPANY, NO,      OWN,     OWN,     OWN),
    ('APPLICATION', 'ADD'):    (ANY,     ANY,     NO,      ANY,     ANY,     ANY),
    ('APPLICATION', 'EDIT'):   (COMPANY, COMPANY, NO,      OWN,     OWN,     OWN),
    ('APPLICATION', 'DELETE'): (COMPANY, NO,      NO,      NO,      NO,      NO),
    ('APPLICATION', 'EXPORT'): LEADERS,
    ('APPLICATION', 'ASSIGN'): (COMPANY, COMPANY, NO,      OWN,     OWN,     NO),
    ('APPLICATION', 'SEARCH'): (COMPANY, COMPANY, NO,      COMPANY, COMPANY, COMPANY),
    ('CLIENT', 'EXPORT'):  LEADERS,
    ('MEETING', 'EXPORT'): LEADERS,
    ('CALL', 'EXPORT'):    LEADERS,
    ('TASK', 'EXPORT'):    LEADERS,
    ('BOOKING', 'EXPORT'): OFFICE,
    ('DEAL', 'VIEW'):   (COMPANY, COMPANY, COMPANY, ANY,     NO,      ANY),
    ('DEAL', 'ADD'):    (ANY,     ANY,     NO,      ANY,     NO,      NO),
    ('DEAL', 'EDIT'):   (COMPANY, COMPANY, NO,      ANY_OWN, NO,      NO),
    ('DEAL', 'CANCEL'): LEADERS,
    ('DEAL', 'EXPORT'): OFFICE,
    ('PROPERTY', 'VIEW'):   (ANY, ANY, ANY, ANY, ANY, NO),
    ('PROPERTY', 'EXPORT'): OFFICE,
    ('PAYMENT', 'VIEW'):   (COMPANY, COMPANY, COMPANY, ANY, ANY, ANY),
    ('PAYMENT', 'ADD'):    (ANY,     ANY,     ANY,     ANY,     NO, NO),
    ('PAYMENT', 'EDIT'):   (COMPANY, COMPANY, COMPANY, ANY_OWN, NO, NO),
    ('PAYMENT', 'EXPORT'): OFFICE,
}
# «Отмена заказа» (брони) — у руководителя, РОПа и менеджера. Про остальных
# таблица говорит только, что отменять они не могут; просмотр не трогаем
BOOKING_ROWS = {
    ('BOOKING', 'VIEW'): (COMPANY, COMPANY, ANY, ANY, None, None),
    ('BOOKING', 'ADD'):  (ANY, ANY, NO, ANY, NO, NO),
    ('BOOKING', 'EDIT'): (COMPANY, COMPANY, NO, ANY_OWN, NO, NO),
}
# Что ещё нужно бухгалтеру, чтобы его разделы открывались
ACCOUNTANT_EXTRA = [
    ('VIEW', resource) for resource in (
        'CLIENT', 'PROJECT', 'BUILDING', 'PAYMENT_TYPE', 'BENEFICIARY_ACCOUNT', 'EXCHANGE_RATE',
        'DASHBOARD', 'REPORT', 'DISCOUNT')
]


class Command(BaseCommand):
    help = 'Приводит роли к таблице доступа заказчика'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Записать изменения (без ключа — только показать)')
        parser.add_argument('--create-missing', action='store_true',
                            help='Завести роли из таблицы, которых в системе нет (РОП, Финансист)')

    @transaction.atomic
    def handle(self, *args, **options):
        self.permissions = {(p.resource, p.action, p.scope): p for p in Permission.objects.all()}
        if ('APPLICATION', 'SEARCH', 'COMPANY') not in self.permissions:
            self.stderr.write('Новых прав ещё нет в базе: сначала выполните migrate и init_permissions.')
            return
        changed = 0
        roles = {key: self.find(key) for key in COLUMNS}
        for index, key in enumerate(COLUMNS):
            role, title = roles[key], ROLES[key][0]
            current = set(role.permissions.all()) if role else None
            if role is None:
                if not options['create_missing']:
                    self.stdout.write(self.style.WARNING(
                        f'\n{title}: такой роли нет. Завести — ключ --create-missing'))
                    continue
                current = self.starting_set(key, roles['head'])
            wanted = self.wanted(current, index)
            added = sorted(p.code for p in wanted - current)
            removed = sorted(p.code for p in current - wanted)
            head = f'{role.name} ({role.code})' if role else f'{title} — новая роль, прав: {len(wanted)}'
            self.stdout.write(f'\n{head}')
            if role and not added and not removed:
                self.stdout.write('  без изменений')
                continue
            changed += 1
            for code in added if role else ():
                self.stdout.write(self.style.SUCCESS(f'  + {code}'))
            for code in removed if role else ():
                self.stdout.write(self.style.ERROR(f'  - {code}'))
            if options['apply']:
                role = role or self.create(key, title, roles['head'])
                role.permissions.set(wanted)

        if not changed:
            self.stdout.write('\nРоли уже соответствуют таблице.')
        elif options['apply']:
            self.stdout.write(self.style.SUCCESS(f'\nГотово, ролей изменено: {changed}.'))
        else:
            self.stdout.write(self.style.WARNING('\nНичего не записано — повторите с ключом --apply.'))

    def find(self, key):
        _title, codes, names = ROLES[key]
        # Шаблонные роли системы не в счёт: заказчик работает со своими
        roles = Role.objects.filter(is_active=True).order_by('is_system', 'id')
        by_name = Q()
        for name in names:
            by_name |= Q(name__iexact=name)
        return roles.filter(code__in=codes).first() or roles.filter(by_name).first()

    def wanted(self, current, index):
        result = set(current)
        for (resource, action), row in {**MATRIX, **BOOKING_ROWS}.items():
            rule = row[index]
            if rule is None and (resource, action) == ('BOOKING', 'VIEW'):
                continue
            have = {p for p in result if p.resource == resource and p.action == action}
            if isinstance(rule, Keep):
                if have:
                    continue
                rule = rule.default
            if rule is None:
                result -= have
                continue
            # Область шире нужной убираем, более узкая ничего не добавляет
            allowed = SCOPES[SCOPES.index(rule):]
            result -= {p for p in have if p.scope not in allowed}
            result.add(self.permissions[(resource, action, rule)])
        return result

    def starting_set(self, key, head):
        if key == 'rop' and head is not None:
            return set(head.permissions.all())
        if key == 'accountant':
            return {self.permissions[(resource, action, COMPANY)] for action, resource in ACCOUNTANT_EXTRA
                    if (resource, action, COMPANY) in self.permissions}
        return set()

    @staticmethod
    def create(key, title, head):
        role = Role.objects.create(
            name=title, code={'rop': 'ROP', 'accountant': 'ACCOUNTANT'}.get(key, ROLES[key][1][0]),
            description='Заведена по таблице доступа заказчика',
            scope=Role.RoleScope.COMPANY, category=Role.RoleCategory.CUSTOM,
        )
        if head is not None:
            role.companies.set(head.companies.all())
        return role
