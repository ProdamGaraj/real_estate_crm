"""
Строки списка «Финансы» без создания объектов моделей.

Обычный путь DRF на каждый платёж строит объекты `Payment`, `Client`, `Deal`,
`PaymentType` и двух `User` — шесть объектов модели на строку. На выдаче в
5400 платежей это около 27 тысяч объектов и примерно 1,7 секунды, из которых
на саму базу уходит 40 мс: всё остальное — сборка объектов и поля сериализатора.

Списку нужны только значения, а не объекты, поэтому он собирается из `values()`:
один запрос с JOIN-ами возвращает готовые колонки, а строки складываются
словарями. Форматы значений повторяют прежний ответ поле в поле — это
закреплено тестом `test_payment_rows.py`, который сравнивает обе сборки.

Полный `PaymentSerializer` остаётся у карточки платежа, у графика в карточке
сделки и у сохранения графика: там нужны все поля и там их правят.
"""

from decimal import Decimal

from rest_framework.fields import DateTimeField

# Сумма отдаётся строкой с двумя знаками — как DecimalField в DRF
# (COERCE_DECIMAL_TO_STRING включён по умолчанию)
CENTS = Decimal('0.01')
# Время — тем же полем, что у сериализатора: ISO с часовым поясом компании
_DATETIME = DateTimeField()

# Колонки, которых достаточно строке списка
ROW_FIELDS = (
    'id', 'amount', 'currency', 'due_date', 'payment_date', 'created_at', 'status',
    'client_id', 'client__full_name',
    'deal_id', 'deal__status',
    'payment_type__name',
    'created_by__first_name', 'created_by__last_name', 'created_by__username',
    'responsible_employee__first_name', 'responsible_employee__last_name',
    'responsible_employee__username',
)


def payment_row_values(queryset):
    """Queryset из словарей — его же передают в постраничную выдачу."""
    return queryset.values(*ROW_FIELDS)


def _employee(row, prefix):
    """ФИО сотрудника, иначе логин, иначе None — как EmployeeNameField."""
    username = row[f'{prefix}__username']
    if username is None:
        return None
    full_name = (f"{row[f'{prefix}__first_name'] or ''} "
                 f"{row[f'{prefix}__last_name'] or ''}").strip()
    return full_name or username


def format_payment_row(row):
    """Один словарь `values()` — в строку ответа."""
    amount = row['amount']
    client_id = row['client_id']
    deal_id = row['deal_id']
    return {
        'id': row['id'],
        'client': ({'id': client_id, 'full_name': row['client__full_name']}
                   if client_id is not None else None),
        'deal': ({'id': deal_id, 'status': row['deal__status']}
                 if deal_id is not None else None),
        'amount': str(amount.quantize(CENTS)) if amount is not None else None,
        'currency': row['currency'],
        # Строка, а не date: DateField в DRF отдаёт ISO-8601. По HTTP разницы
        # не видно (её сгладил бы JSON-кодировщик), но ответ не должен
        # зависеть от того, чем его потом отрисуют
        'due_date': row['due_date'].isoformat() if row['due_date'] is not None else None,
        'payment_date': row['payment_date'].isoformat() if row['payment_date'] is not None else None,
        'created_at': _DATETIME.to_representation(row['created_at']) if row['created_at'] else None,
        'status': row['status'],
        'payment_type': row['payment_type__name'],
        'created_by': _employee(row, 'created_by'),
        'responsible_employee': _employee(row, 'responsible_employee'),
    }


def format_payment_rows(rows):
    return [format_payment_row(row) for row in rows]
