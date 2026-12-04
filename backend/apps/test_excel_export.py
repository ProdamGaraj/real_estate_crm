"""
Числа в выгрузках Excel.

Денежные поля и площади Django отдаёт как `Decimal`, а pandas пишет
`Decimal` в ячейку строкой. Excel считает такую ячейку текстом: разделитель
дробной части показывается точкой независимо от языка системы, автосумма
столбец не берёт, а формула по нему даёт «#ЗНАЧ!». Через это проходят все
выгрузки — шаблон объектов, сводки по сделкам и финансам, планы продаж, —
поэтому приведение к числу вынесено в `apps.common.excel_ready`.
"""

import io
from decimal import Decimal

import pandas as pd
from django.test import SimpleTestCase
from openpyxl import load_workbook

from apps.common import excel_ready


class ExcelReadyTests(SimpleTestCase):
    @staticmethod
    def cells(frame):
        """Пишет таблицу в Excel и возвращает типы ячеек по столбцам."""
        buffer = io.BytesIO()
        frame.to_excel(buffer, index=False)
        sheet = load_workbook(io.BytesIO(buffer.getvalue())).active
        headers = [cell.value for cell in sheet[1]]
        result = {header: [] for header in headers}
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                result[headers[cell.column - 1]].append((cell.value, cell.data_type))
        return result

    def test_decimal_column_is_written_as_numbers(self):
        frame = pd.DataFrame({'Сумма': [Decimal('129425.00'), Decimal('1.15')]})
        cells = self.cells(excel_ready(frame))
        self.assertEqual([t for _, t in cells['Сумма']], ['n', 'n'])
        self.assertEqual([v for v, _ in cells['Сумма']], [129425.0, 1.15])

    def test_without_the_helper_the_same_column_becomes_text(self):
        """Проверка самой причины: иначе Excel получает текст."""
        frame = pd.DataFrame({'Сумма': [Decimal('129425.00')]})
        cells = self.cells(frame)
        self.assertEqual(cells['Сумма'][0], ('129425.00', 's'))

    def test_kopecks_survive(self):
        frame = pd.DataFrame({'Сумма': [Decimal('148838.75')]})
        cells = self.cells(excel_ready(frame))
        self.assertEqual(cells['Сумма'][0], (148838.75, 'n'))

    def test_empty_values_stay_empty(self):
        frame = pd.DataFrame({'Сумма': [Decimal('100.00'), None]})
        cells = self.cells(excel_ready(frame))
        self.assertEqual(cells['Сумма'][0], (100.0, 'n'))
        self.assertIsNone(cells['Сумма'][1][0])

    def test_text_column_is_left_alone(self):
        """Номер объекта «А-3,01» числом не станет."""
        frame = pd.DataFrame({'Номер': ['А-3,01', 'Б-1,02']})
        cells = self.cells(excel_ready(frame))
        self.assertEqual([v for v, _ in cells['Номер']], ['А-3,01', 'Б-1,02'])

    def test_mixed_column_is_left_alone(self):
        """Где число перемешано с текстом, оно и не подразумевалось."""
        frame = pd.DataFrame({'Значение': [Decimal('10.00'), 'нет данных']})
        cells = self.cells(excel_ready(frame))
        self.assertEqual([v for v, _ in cells['Значение']], ['10.00', 'нет данных'])

    def test_column_of_only_empty_values_is_left_alone(self):
        frame = pd.DataFrame({'Ожидающая цена': [None, None]})
        excel_ready(frame)  # не падает и ничего не ломает
        self.assertTrue(frame['Ожидающая цена'].isna().all())

    def test_empty_table_is_handled(self):
        frame = pd.DataFrame(columns=['Сумма', 'Номер'])
        self.assertIs(excel_ready(frame), frame)

    def test_already_numeric_column_is_untouched(self):
        frame = pd.DataFrame({'Этаж': [3, 9]})
        cells = self.cells(excel_ready(frame))
        self.assertEqual([t for _, t in cells['Этаж']], ['n', 'n'])
