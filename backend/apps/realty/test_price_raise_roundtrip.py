"""
Повышение цен через «Скачать шаблон» и «Загрузить Excel» на странице дома.

Заказчик поднимает прайс так: скачивает шаблон, умножает столбец
«Стоимость» и загружает файл обратно. Проверяется именно этот круг — с
настоящим файлом из эндпоинта, а не с вручную собранной таблицей:
в шаблоне есть столбцы «Статус», «Площадь», «Название планировки»,
«Наличие отделки» и «Описание», и загрузка не должна ничего из этого
испортить, пока заказчик правит одну колонку с ценой.

Остальные свойства двух цен (`price` и `pending_price`) проверяет
`test_pending_price.py`.
"""

import io
from decimal import Decimal

import pandas as pd
from django.contrib.auth import get_user_model
from openpyxl import load_workbook
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.realty.models import Building, Layout, Project, Property
from apps.realty.services import release_property
from permissions.models import Company, Permission, Role, UserProfile

User = get_user_model()

RAISE = Decimal('1.15')


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PriceRaiseRoundTripTests(TestCase):
    """Скачать шаблон, поднять цены на 15%, загрузить обратно."""

    def setUp(self):
        user = User.objects.create_user('admin', password='pass-for-tests')
        user.profile.is_system_admin = True
        user.profile.save()
        self.user = User.objects.get(pk=user.pk)
        self.company = Company.objects.create(name='К', code='K')
        # Как на проде: прайс в долларах, договоры в сумах
        self.project = Project.objects.create(name='ЖК', address='А', company=self.company,
                                              price_currency='USD', deal_currency='UZS')
        self.building = Building.objects.create(project=self.project, name='BLOCK_1', floors_count=9)
        self.layout = Layout.objects.create(building=self.building, name='2-комн 54')
        self.api = APIClient()
        self.api.force_authenticate(self.user)

        # Объекты во всех статусах, которые есть на проде, плюс заполненные
        # поля, которые легко потерять при загрузке
        self.free = self.unit('А-1,01', '40500.00', Property.PropertyStatus.SELECTION)
        self.reserved = self.unit('А-1,02', '41000.00', Property.PropertyStatus.RESERVE)
        self.booked = self.unit('А-1,03', '42000.00', Property.PropertyStatus.BOOKING)
        self.in_deal = self.unit('А-1,04', '43000.00', Property.PropertyStatus.IN_DEAL)
        self.sold = self.unit('А-1,05', '129425.00', Property.PropertyStatus.SOLD)
        # На проде есть объект с ценой 1.00 — проверяем, что 15% от мусора
        # остаются мусором, а не ломают загрузку
        self.cheap = self.unit('А-1,06', '1.00', Property.PropertyStatus.SELECTION)

    def unit(self, number, price, status):
        return Property.objects.create(
            building=self.building, property_type=Property.PropertyType.APARTMENT,
            unit_number=number, floor=3, entrance='1', riser='А',
            area=Decimal('54.30'), price=Decimal(price), status=status,
            layout=self.layout, has_finishing=True, description='вид во двор',
        )

    # ─────────────────────────── служебное ───────────────────────────

    def download_template(self):
        response = self.api.get(
            f'/api/projects/{self.project.id}/buildings/{self.building.id}/download-template/')
        self.assertEqual(response.status_code, 200)
        return pd.read_excel(io.BytesIO(response.content), sheet_name='Объекты для загрузки')

    def upload(self, frame):
        buffer = io.BytesIO()
        frame.to_excel(buffer, index=False)
        file = SimpleUploadedFile(
            'price.xlsx', buffer.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response = self.api.post(
            f'/api/projects/{self.project.id}/buildings/{self.building.id}/upload-properties/',
            {'file': file}, format='multipart')
        self.assertEqual(response.status_code, 200, response.data)
        return response

    def raise_prices(self, frame):
        """Ровно то, что сделает заказчик в Excel: столбец цены × 1,15."""
        frame = frame.copy()
        frame['Стоимость'] = frame['Стоимость'].apply(
            lambda value: float(Decimal(str(value)) * RAISE))
        return frame

    def expected(self, old):
        return (Decimal(old) * RAISE).quantize(Decimal('0.01'))

    # ─────────────────────────── тесты ───────────────────────────

    def test_template_has_every_column_the_upload_reads(self):
        frame = self.download_template()
        self.assertEqual(len(frame), 6)
        for column in ('Номер объекта', 'Этаж', 'Подъезд', 'Стояк', 'Площадь (кв.м)',
                       'Стоимость', 'Тип объекта', 'Статус', 'Название планировки',
                       'Наличие отделки (TRUE/FALSE)', 'Описание'):
            self.assertIn(column, frame.columns)

        # Номера объектов — текст: «А-3,01» Excel числом не сделает
        self.assertEqual(frame['Номер объекта'].dtype, object)

    def test_price_cells_are_numbers_not_text(self):
        """
        Ячейка с ценой должна быть числовой.

        Decimal из базы pandas пишет строкой: Excel показывает такую ячейку
        текстом с точкой вместо разделителя по локали, автосумма её не берёт,
        а умножение столбца даёт «#ЗНАЧ!». Проверяется тип ячейки в самом
        файле: чтение через pandas этого не ловит — оно само разбирает
        строки в числа.
        """
        # Сначала загрузка, чтобы у занятых объектов появилась ожидающая цена
        self.upload(self.raise_prices(self.download_template()))

        response = self.api.get(
            f'/api/projects/{self.project.id}/buildings/{self.building.id}/download-template/')
        sheet = load_workbook(io.BytesIO(response.content))['Объекты для загрузки']
        headers = [cell.value for cell in sheet[1]]

        numeric = {'Площадь (кв.м)': 0, 'Стоимость': 0, 'Ожидающая цена': 0}
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                column = headers[cell.column - 1]
                if column in numeric and cell.value is not None:
                    self.assertEqual(
                        cell.data_type, 'n',
                        '«%s» записан как %r (тип %s)' % (column, cell.value, cell.data_type))
                    numeric[column] += 1
        # Каждый из столбцов действительно проверен, а не пуст
        for column, checked in numeric.items():
            self.assertTrue(checked, 'столбец «%s» не содержал значений' % column)

    def test_free_units_get_the_new_price_and_occupied_ones_remember_it(self):
        response = self.upload(self.raise_prices(self.download_template()))

        self.free.refresh_from_db()
        self.reserved.refresh_from_db()
        self.booked.refresh_from_db()
        self.in_deal.refresh_from_db()
        self.sold.refresh_from_db()

        # Свободный и в резерве — цена поднялась сразу
        self.assertEqual(self.free.price, self.expected('40500.00'))
        self.assertIsNone(self.free.pending_price)
        self.assertEqual(self.reserved.price, self.expected('41000.00'))
        self.assertIsNone(self.reserved.pending_price)

        # Занятые — цена та же, новая лежит в ожидающей
        for unit, old in ((self.booked, '42000.00'), (self.in_deal, '43000.00'),
                          (self.sold, '129425.00')):
            self.assertEqual(unit.price, Decimal(old))
            self.assertEqual(unit.pending_price, self.expected(old))

        details = response.data['details']
        self.assertEqual(details['created'], 0)
        self.assertEqual(details['updated'], 3)        # свободный, резерв и дешёвый
        self.assertEqual(details['skipped_in_deal'], 3)
        self.assertEqual(details['price_applied'], 3)
        self.assertEqual(details['price_deferred'], 3)

    def test_nothing_except_the_price_changes(self):
        self.upload(self.raise_prices(self.download_template()))

        for unit in (self.free, self.reserved, self.booked, self.in_deal, self.sold):
            unit.refresh_from_db()
            self.assertEqual(unit.area, Decimal('54.30'), unit.unit_number)
            self.assertEqual(unit.floor, 3, unit.unit_number)
            self.assertEqual(unit.entrance, '1', unit.unit_number)
            self.assertEqual(unit.riser, 'А', unit.unit_number)
            self.assertEqual(unit.layout_id, self.layout.pk, unit.unit_number)
            self.assertTrue(unit.has_finishing, unit.unit_number)
            self.assertEqual(unit.description, 'вид во двор', unit.unit_number)
            self.assertEqual(unit.property_type, Property.PropertyType.APARTMENT)

    def test_statuses_survive_the_round_trip(self):
        """Шаблон отдаёт «SOLD» и «BOOKING» — загрузка не должна их применять."""
        self.upload(self.raise_prices(self.download_template()))

        for unit, status in ((self.free, Property.PropertyStatus.SELECTION),
                             (self.reserved, Property.PropertyStatus.RESERVE),
                             (self.booked, Property.PropertyStatus.BOOKING),
                             (self.in_deal, Property.PropertyStatus.IN_DEAL),
                             (self.sold, Property.PropertyStatus.SOLD)):
            unit.refresh_from_db()
            self.assertEqual(unit.status, status, unit.unit_number)

    def test_no_units_are_created_by_the_round_trip(self):
        self.upload(self.raise_prices(self.download_template()))
        self.assertEqual(Property.objects.filter(building=self.building).count(), 6)
        self.assertEqual(Layout.objects.filter(building=self.building).count(), 1)

    def test_sold_unit_goes_back_to_sale_at_the_raised_price(self):
        """Ради чего всё и делается: отказ по договору возвращает объект дороже."""
        self.upload(self.raise_prices(self.download_template()))

        # Объект перечитывается: после загрузки ожидающая цена есть в базе,
        # но не в экземпляре, который лежал в памяти с начала теста
        self.sold.refresh_from_db()
        release_property(self.sold, actor=self.user, reason='отказ по договору')
        self.sold.refresh_from_db()
        self.assertEqual(self.sold.status, Property.PropertyStatus.SELECTION)
        self.assertEqual(self.sold.price, self.expected('129425.00'))
        self.assertIsNone(self.sold.pending_price)

    def test_raising_twice_does_not_compound_on_occupied_units(self):
        """Вторая загрузка перезаписывает ожидающую цену, а не умножает её снова."""
        self.upload(self.raise_prices(self.download_template()))
        self.sold.refresh_from_db()
        once = self.sold.pending_price

        # Заказчик скачал шаблон заново: у занятого объекта там прежняя цена
        self.upload(self.raise_prices(self.download_template()))
        self.sold.refresh_from_db()
        self.assertEqual(self.sold.pending_price, once)
        self.assertEqual(self.sold.price, Decimal('129425.00'))

    def test_kopeck_level_rounding_is_kept(self):
        self.upload(self.raise_prices(self.download_template()))
        self.sold.refresh_from_db()
        self.cheap.refresh_from_db()
        # 129425.00 * 1.15 = 148838.75 — ровно, без потери копеек
        self.assertEqual(self.sold.pending_price, Decimal('148838.75'))
        # 1.00 * 1.15 = 1.15: мусорная цена остаётся мусорной
        self.assertEqual(self.cheap.price, Decimal('1.15'))

    def test_upload_needs_the_add_right_not_just_edit(self):
        """Руководитель с правом «изменять объекты» загрузить прайс не может."""
        call_command('init_permissions', stdout=io.StringIO())

        # Права как у роли «Руководитель» на проде: объекты видит и изменяет,
        # но не добавляет
        role = Role.objects.create(name='Руководитель', code='BOSS')
        role.permissions.set(
            Permission.objects.filter(resource='PROPERTY', action__in=['VIEW', 'EDIT'],
                                      scope='COMPANY')
            | Permission.objects.filter(resource__in=['PROJECT', 'BUILDING'], action='VIEW',
                                        scope='COMPANY'))
        boss = User.objects.create_user('boss', password='pass-for-tests')
        profile, _ = UserProfile.objects.get_or_create(user=boss)
        profile.company = self.company
        profile.save()
        profile.roles.set([role])
        boss = User.objects.get(pk=boss.pk)

        api = APIClient()
        api.force_authenticate(boss)

        # Шаблон скачивается: для GET достаточно права «просматривать»
        template = api.get(
            f'/api/projects/{self.project.id}/buildings/{self.building.id}/download-template/')
        self.assertEqual(template.status_code, 200)

        buffer = io.BytesIO()
        pd.DataFrame([{'Номер объекта': 'А-1,01', 'Стоимость': 46575.00}]).to_excel(
            buffer, index=False)
        upload = api.post(
            f'/api/projects/{self.project.id}/buildings/{self.building.id}/upload-properties/',
            {'file': SimpleUploadedFile('p.xlsx', buffer.getvalue())}, format='multipart')
        self.assertEqual(upload.status_code, 403)

        self.free.refresh_from_db()
        self.assertEqual(self.free.price, Decimal('40500.00'))


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PendingPriceColumnTests(PriceRaiseRoundTripTests):
    """
    Столбец «Ожидающая цена» в шаблоне.

    Он нужен, чтобы повторный подъём прайса можно было посчитать: у занятого
    объекта повышение копится в ожидающей цене, а «Стоимость» показывает ту,
    что видна в каталоге. Новую цену считают от ожидающей, если она есть,
    и записывают в «Стоимость» — цену объекту назначает только она.

    Сам столбец при загрузке не читается. Короткое время загрузка применяла
    «ту колонку, которую изменили», и это вышло боком: правило сравнивает
    файл с базой, а не с выгруженным файлом, поэтому после удачной загрузки
    столбец совпадал с базой, правило переключалось на «Стоимость» со старой
    ценой, и повторная загрузка того же файла откатывала повышение.
    """

    def raise_in_price_column(self, frame):
        """Новая цена = (ожидающая, иначе текущая) x 1,15 — в «Стоимость»."""
        frame = frame.copy()
        values = []
        for _, row in frame.iterrows():
            pending = row['Ожидающая цена']
            base = Decimal(str(row['Стоимость'])) if pd.isna(pending) else Decimal(str(pending))
            values.append(float(base * RAISE))
        frame['Стоимость'] = values
        return frame

    def test_template_shows_the_pending_price(self):
        frame = self.download_template()
        self.assertIn('Ожидающая цена', frame.columns)

        self.upload(self.raise_prices(self.download_template()))
        frame = self.download_template()
        row = frame[frame['Номер объекта'] == 'А-1,05'].iloc[0]
        # У проданного объекта цена прежняя, а новая видна отдельной колонкой
        self.assertEqual(Decimal(str(row['Стоимость'])), Decimal('129425.00'))
        self.assertEqual(Decimal(str(row['Ожидающая цена'])), self.expected('129425.00'))
        # У свободного ожидающей цены нет — ячейка пустая
        free_row = frame[frame['Номер объекта'] == 'А-1,01'].iloc[0]
        self.assertTrue(pd.isna(free_row['Ожидающая цена']))

    def test_uploading_the_same_file_twice_changes_nothing(self):
        """
        Так 04.12.2026 откатились цены всего дома.

        Человек загружает файл повторно — потому что не увидел результата,
        или по ошибке. Это не должно ничего менять.
        """
        prepared = self.raise_in_price_column(self.download_template())
        self.upload(prepared)

        self.free.refresh_from_db()
        self.booked.refresh_from_db()
        after_first = (self.free.price, self.booked.price, self.booked.pending_price)

        response = self.upload(prepared)

        self.free.refresh_from_db()
        self.booked.refresh_from_db()
        self.assertEqual((self.free.price, self.booked.price, self.booked.pending_price),
                         after_first)
        self.assertEqual(response.data['details']['price_applied'], 0)
        self.assertEqual(response.data['details']['price_deferred'], 0)

    def test_raise_through_the_file_works_for_free_and_occupied(self):
        self.upload(self.raise_in_price_column(self.download_template()))

        self.free.refresh_from_db()
        self.booked.refresh_from_db()
        self.assertEqual(self.free.price, self.expected('40500.00'))
        self.assertEqual(self.booked.price, Decimal('42000.00'))
        self.assertEqual(self.booked.pending_price, self.expected('42000.00'))

    def test_second_raise_counts_from_the_pending_price(self):
        self.upload(self.raise_in_price_column(self.download_template()))
        # Шаблон скачивается заново: у занятого объекта в нём уже есть ожидающая
        self.upload(self.raise_in_price_column(self.download_template()))

        self.booked.refresh_from_db()
        self.assertEqual(self.booked.price, Decimal('42000.00'))
        self.assertEqual(self.booked.pending_price,
                         (Decimal('42000.00') * RAISE * RAISE).quantize(Decimal('0.01')))

    def test_second_raise_reaches_the_buyer_after_release(self):
        self.upload(self.raise_in_price_column(self.download_template()))
        self.upload(self.raise_in_price_column(self.download_template()))

        self.booked.refresh_from_db()
        release_property(self.booked, actor=self.user, reason='бронь снята')
        self.booked.refresh_from_db()
        self.assertEqual(self.booked.price,
                         (Decimal('42000.00') * RAISE * RAISE).quantize(Decimal('0.01')))

    def test_pending_column_is_not_read_on_upload(self):
        """Правка одного этого столбца ничего не меняет: цену назначает «Стоимость»."""
        self.upload(self.raise_prices(self.download_template()))
        self.sold.refresh_from_db()
        before = self.sold.pending_price

        frame = self.download_template()
        frame.loc[frame['Номер объекта'] == 'А-1,05', 'Ожидающая цена'] = 999999
        self.upload(frame)

        self.sold.refresh_from_db()
        self.assertEqual(self.sold.pending_price, before)
        self.assertEqual(self.sold.price, Decimal('129425.00'))

    def test_unchanged_template_does_not_wipe_a_pending_raise(self):
        """
        Скачать шаблон и загрузить его без правок — не должно ничего менять.

        «Стоимость» выгружается равной текущей цене объекта. У занятого
        объекта это цена до подъёма, а повышение ждёт в ожидающей цене:
        приняв такое значение, система стёрла бы повышение.
        """
        self.upload(self.raise_prices(self.download_template()))
        self.sold.refresh_from_db()
        self.booked.refresh_from_db()
        before = (self.sold.pending_price, self.booked.pending_price)

        self.upload(self.download_template())

        self.sold.refresh_from_db()
        self.booked.refresh_from_db()
        self.assertEqual((self.sold.pending_price, self.booked.pending_price), before)

    def test_zeros_in_the_pending_column_are_harmless(self):
        """«Специальная вставка -> умножить» делает из пустых ячеек нули."""
        frame = self.raise_in_price_column(self.download_template())
        frame['Ожидающая цена'] = frame['Ожидающая цена'].fillna(0) * float(RAISE)
        self.upload(frame)

        self.free.refresh_from_db()
        self.assertEqual(self.free.price, self.expected('40500.00'))
        self.assertIsNone(self.free.pending_price)

    def test_file_without_the_column_still_loads(self):
        """Файлы, скачанные до появления столбца, работают по-прежнему."""
        frame = self.raise_prices(self.download_template()).drop(columns=['Ожидающая цена'])
        self.upload(frame)

        self.free.refresh_from_db()
        self.booked.refresh_from_db()
        self.assertEqual(self.free.price, self.expected('40500.00'))
        self.assertEqual(self.booked.pending_price, self.expected('42000.00'))

    def test_zero_price_is_rejected_and_reported(self):
        frame = self.download_template()
        frame.loc[frame['Номер объекта'] == 'А-1,01', 'Стоимость'] = 0
        response = self.upload(frame)

        self.free.refresh_from_db()
        self.assertEqual(self.free.price, Decimal('40500.00'))
        self.assertTrue(
            any('больше нуля' in error for error in response.data['details']['errors']),
            response.data['details']['errors'])

    def test_negative_price_is_rejected(self):
        frame = self.download_template()
        frame.loc[frame['Номер объекта'] == 'А-1,01', 'Стоимость'] = -5000
        self.upload(frame)
        self.free.refresh_from_db()
        self.assertEqual(self.free.price, Decimal('40500.00'))

    def test_unreadable_price_is_reported(self):
        frame = self.raise_in_price_column(self.download_template())
        frame['Стоимость'] = frame['Стоимость'].astype(object)
        frame.loc[frame['Номер объекта'] == 'А-1,01', 'Стоимость'] = 'не число'
        response = self.upload(frame)

        self.free.refresh_from_db()
        self.assertEqual(self.free.price, Decimal('40500.00'))
        self.assertTrue(
            any('Стоимость' in error for error in response.data['details']['errors']),
            response.data['details']['errors'])
