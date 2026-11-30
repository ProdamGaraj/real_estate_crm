"""
Проверка формата паспортных данных клиента.

Заказчик нашёл в базе записи «Шахабжанова Январкхон ХХХ» и «Риненбакир
рамаджон рат», а ПИНФЛ и серию паспорта заполняли произвольными символами.
Эти данные идут в договор, поэтому формат проверяется при вводе: ПИНФЛ —
14 цифр, серия паспорта — две буквы, номер — 7 цифр.

Отдельное требование: уже сохранённые «грязные» записи не должны мешать
работе. Формат проверяется только у того, что сейчас вводят или меняют,
иначе менеджер не смог бы поправить телефон такому клиенту.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from permissions.models import Company

from .models import Client

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ClientIdentityValidationTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name='Андижан', code='AND')
        self.user = User.objects.create_user('manager', password='pass-for-tests')
        self.user.profile.is_system_admin = True
        self.user.profile.company = self.company
        self.user.profile.save()
        self.api = APIClient()
        self.api.force_authenticate(User.objects.get(pk=self.user.pk))

    def create(self, **payload):
        payload.setdefault('full_name', 'Кодиров Кобилжон')
        return self.api.post('/api/clients/', payload, format='json')

    # --- ПИНФЛ ---

    def test_pinfl_shorter_than_fourteen_digits_is_rejected(self):
        response = self.create(pinfl='1234567890123')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('pinfl', response.data)

    def test_pinfl_with_letters_is_rejected(self):
        response = self.create(pinfl='1234567890123X')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('pinfl', response.data)

    def test_valid_pinfl_is_accepted_and_spaces_are_stripped(self):
        response = self.create(pinfl='1234 5678 9012 34')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Client.objects.get(pk=response.data['id']).pinfl, '12345678901234')

    # --- Паспорт ---

    def test_passport_series_is_normalized_to_upper_case(self):
        response = self.create(passport_series='aa', passport_number='1234567')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Client.objects.get(pk=response.data['id']).passport_series, 'AA')

    def test_passport_series_with_digits_is_rejected(self):
        response = self.create(passport_series='A1', passport_number='1234567')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('passport_series', response.data)

    def test_passport_number_must_be_seven_digits(self):
        response = self.create(passport_series='AA', passport_number='12345')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('passport_number', response.data)

    def test_cyrillic_passport_series_is_accepted(self):
        """В узбекских паспортах серия печатается и кириллицей."""
        response = self.create(passport_series='АА', passport_number='1234567')
        self.assertEqual(response.status_code, 201, response.data)

    # --- ИНН (СТИР) ---

    def test_inn_must_be_nine_digits(self):
        response = self.create(inn='12345')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('inn', response.data)

    def test_valid_inn_is_accepted(self):
        self.assertEqual(self.create(inn='123456789').status_code, 201)

    # --- ФИО ---

    def test_placeholder_in_full_name_is_rejected(self):
        response = self.create(full_name='Шахабжанова Январкхон ХХХ')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('full_name', response.data)

    def test_digits_in_full_name_are_rejected(self):
        response = self.create(full_name='Клиент 2')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('full_name', response.data)

    def test_single_word_name_is_rejected(self):
        """«Азам» — так приходили спам-заявки, карточка из них непригодна."""
        response = self.create(full_name='Азам')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('full_name', response.data)

    def test_double_surname_with_hyphen_is_accepted(self):
        self.assertEqual(self.create(full_name='Абдулла-Заде Нигора').status_code, 201)

    # --- Уже сохранённые «грязные» данные ---

    def test_existing_bad_record_can_still_be_edited(self):
        """Правка телефона клиента с ПИНФЛ из трёх цифр не должна блокироваться."""
        dirty = Client.objects.create(full_name='Риненбакир рамаджон рат',
                                      company=self.company, pinfl='123', passport_series='Q1')
        response = self.api.patch(f'/api/clients/{dirty.pk}/',
                                  {'comment': 'Перезвонить'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_sending_the_same_bad_value_back_is_not_blocked(self):
        """Карточку целиком сохраняет форма — старое значение приходит как есть."""
        dirty = Client.objects.create(full_name='Риненбакир рамаджон рат',
                                      company=self.company, pinfl='123')
        response = self.api.patch(f'/api/clients/{dirty.pk}/',
                                  {'full_name': 'Риненбакир рамаджон рат', 'pinfl': '123',
                                   'comment': 'Перезвонить'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_changing_a_bad_value_to_another_bad_value_is_rejected(self):
        dirty = Client.objects.create(full_name='Риненбакир рамаджон рат',
                                      company=self.company, pinfl='123')
        response = self.api.patch(f'/api/clients/{dirty.pk}/', {'pinfl': '124'}, format='json')
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn('pinfl', response.data)

    def test_fixing_a_bad_value_is_accepted(self):
        dirty = Client.objects.create(full_name='Риненбакир рамаджон рат',
                                      company=self.company, pinfl='123')
        response = self.api.patch(f'/api/clients/{dirty.pk}/',
                                  {'pinfl': '12345678901234'}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        dirty.refresh_from_db()
        self.assertEqual(dirty.pinfl, '12345678901234')

    def test_empty_values_are_not_validated(self):
        """Паспорт заполняют позже, к моменту сделки: пустое поле — не ошибка."""
        response = self.create(pinfl='', passport_series='', passport_number='', inn='')
        self.assertEqual(response.status_code, 201, response.data)
