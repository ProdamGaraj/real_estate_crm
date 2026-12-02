"""
Загрузка лидов с рекламы в «Заявки» (команда `import_leads`).

Выгрузка из рекламного кабинета приходит на узбекском, с именем из одного
слова и телефоном в произвольном написании. Проверяется главное: повторный
номер не плодит карточки, уточнённое менеджером ФИО не затирается, а
повторный запуск того же файла не дублирует заявки.
"""

import io
import os
import tempfile
from decimal import Decimal

import pandas as pd
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.crm.models import (
    Application, ApplicationLog, ApplicationStatus, Client, ClientPhoneNumber, PreciseSource,
)
from permissions.models import Company

User = get_user_model()


class ImportLeadsTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name='Andijan', code='AND')
        self.other = Company.objects.create(name='Другая', code='OTH')
        self.files = []

    def tearDown(self):
        for path in self.files:
            try:
                os.unlink(path)
            except OSError:
                pass

    # ─────────────────────────── служебное ───────────────────────────

    def make_file(self, rows, columns=None):
        """Файл в том же виде, в каком приходит выгрузка с таргета."""
        columns = columns or ['Ism', 'Telefon', 'Formada yozilgani',
                              'Birinchi yozilgan vaqt', 'Necha marta yozilgan']
        frame = pd.DataFrame(rows, columns=columns)
        handle, path = tempfile.mkstemp(suffix='.xlsx')
        os.close(handle)
        frame.to_excel(path, index=False)
        self.files.append(path)
        return path

    def run_import(self, path, apply=True, **kwargs):
        buffer = io.StringIO()
        options = {'company': self.company.pk, 'stdout': buffer}
        if apply:
            options['apply'] = True
        options.update(kwargs)
        call_command('import_leads', path, **options)
        return buffer.getvalue()

    def lead(self, name, phone, raw=None, when='30.11.2026 21:02:55', times=1):
        return [name, phone, raw if raw is not None else phone, when, times]

    # ─────────────────────────── тесты ───────────────────────────

    def test_new_leads_become_clients_and_applications_in_the_new_column(self):
        path = self.make_file([
            self.lead('Rustambek', '+998 94 036 08 08'),
            self.lead('Maftuna', '+998 94 138 13 80'),
        ])
        self.run_import(path)

        self.assertEqual(Client.objects.filter(company=self.company).count(), 2)
        self.assertEqual(Application.objects.count(), 2)

        application = Application.objects.get(client__full_name='Rustambek')
        self.assertEqual(application.status, 'NEW')
        self.assertEqual(application.company, self.company)
        self.assertEqual(application.source, Application.ApplicationSource.SOCIAL_MEDIA)
        self.assertFalse(application.is_deleted)
        self.assertIn('Имя в форме: Rustambek', application.notes)
        self.assertIn('Оставил заявку: 30.11.2026 21:02:55', application.notes)

    def test_phone_is_stored_in_one_shape(self):
        path = self.make_file([self.lead('Odiljon', '94 036 08 08')])
        self.run_import(path)
        self.assertEqual(
            ClientPhoneNumber.objects.get().phone_number, '+998940360808')

    def test_known_phone_in_any_shape_does_not_create_a_second_card(self):
        client = Client.objects.create(full_name='Турғунова Марғуба Эркиновна',
                                       company=self.company)
        ClientPhoneNumber.objects.create(client=client, phone_number='+998940360808')

        # В файле тот же номер, но записан иначе и с другим именем
        path = self.make_file([self.lead('Feruza', '94-036-08-08')])
        self.run_import(path)

        self.assertEqual(Client.objects.count(), 1)
        self.assertEqual(Application.objects.count(), 1)
        application = Application.objects.get()
        self.assertEqual(application.client, client)
        # ФИО, уточнённое менеджером, не затирается именем из рекламной формы
        client.refresh_from_db()
        self.assertEqual(client.full_name, 'Турғунова Марғуба Эркиновна')
        # Но имя из формы видно в заявке — оператору есть с чем звонить
        self.assertIn('Имя в форме: Feruza', application.notes)

    def test_client_of_another_company_is_not_reused(self):
        stranger = Client.objects.create(full_name='Чужой', company=self.other)
        ClientPhoneNumber.objects.create(client=stranger, phone_number='+998940360808')

        path = self.make_file([self.lead('Rustambek', '+998940360808')])
        self.run_import(path)

        self.assertEqual(Client.objects.filter(company=self.company).count(), 1)
        self.assertEqual(Application.objects.get().client.company, self.company)

    def test_empty_name_in_the_file_does_not_leave_a_nameless_card(self):
        path = self.make_file([self.lead('', '+998940360808')])
        self.run_import(path)
        self.assertEqual(Client.objects.get().full_name, 'Без имени')

    def test_running_the_same_file_twice_adds_nothing(self):
        path = self.make_file([
            self.lead('Rustambek', '+998940360808'),
            self.lead('Maftuna', '+998941381380'),
        ])
        self.run_import(path)
        output = self.run_import(path)

        self.assertEqual(Client.objects.count(), 2)
        self.assertEqual(Application.objects.count(), 2)
        self.assertIn('уже загружены этим файлом: 2', output)

    def test_repeated_phone_inside_the_file_is_taken_once(self):
        path = self.make_file([
            self.lead('Rustambek', '+998940360808'),
            self.lead('Rustambek aka', '998940360808'),
        ])
        output = self.run_import(path)

        self.assertEqual(Client.objects.count(), 1)
        self.assertEqual(Application.objects.count(), 1)
        self.assertIn('повтор телефона внутри файла: 1', output)

    def test_unreadable_phone_is_reported_and_skipped(self):
        path = self.make_file([
            self.lead('Rustambek', '+998940360808'),
            self.lead('Битый', '123'),
        ])
        output = self.run_import(path)

        self.assertEqual(Application.objects.count(), 1)
        self.assertIn('телефон не разобрать: 1', output)

    def test_dry_run_changes_nothing(self):
        path = self.make_file([self.lead('Rustambek', '+998940360808')])
        output = self.run_import(path, apply=False)

        self.assertEqual(Client.objects.count(), 0)
        self.assertEqual(Application.objects.count(), 0)
        self.assertIn('Всего создано заявок: 1', output)
        self.assertIn('Ничего не изменено', output)

    def test_limit_takes_only_the_first_rows(self):
        path = self.make_file([
            self.lead('Rustambek', '+998940360808'),
            self.lead('Maftuna', '+998941381380'),
            self.lead('Odiljon', '+998887343833'),
        ])
        self.run_import(path, limit=2)
        self.assertEqual(Application.objects.count(), 2)

    def test_precise_source_and_author_are_filled(self):
        user = User.objects.create_user('rop_1', password='pass-for-tests')
        path = self.make_file([self.lead('Rustambek', '+998940360808')])
        self.run_import(path, author='rop_1', **{'precise_source': 'Таргет ноябрь'})

        application = Application.objects.get()
        self.assertEqual(application.created_by, user)
        self.assertEqual(application.precise_source.name, 'Таргет ноябрь')
        self.assertEqual(application.precise_source.company, self.company)
        self.assertEqual(PreciseSource.objects.count(), 1)

        log = ApplicationLog.objects.get(application=application)
        self.assertIn('загрузкой лидов из файла', log.action)

    def test_renamed_new_status_still_works(self):
        """На проде «Новая» переименована в «Новый лид» — ищем по коду."""
        status = ApplicationStatus.objects.get(code='NEW', company=None)
        status.name = 'Новый лид'
        status.save(update_fields=['name'])

        path = self.make_file([self.lead('Rustambek', '+998940360808')])
        output = self.run_import(path)

        self.assertEqual(Application.objects.get().status, 'NEW')
        self.assertIn('Новый лид', output)

    def test_missing_new_status_stops_the_import(self):
        ApplicationStatus.objects.filter(code='NEW').delete()
        path = self.make_file([self.lead('Rustambek', '+998940360808')])
        with self.assertRaises(CommandError):
            self.run_import(path)
        self.assertEqual(Application.objects.count(), 0)

    def test_unknown_company_stops_the_import(self):
        path = self.make_file([self.lead('Rustambek', '+998940360808')])
        with self.assertRaises(CommandError):
            self.run_import(path, company=99999)

    def test_file_without_a_phone_column_stops_the_import(self):
        path = self.make_file([['Rustambek', '30.11.2026']], columns=['Ism', 'Sana'])
        with self.assertRaises(CommandError):
            self.run_import(path)


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ApplicationAuthorLabelTests(TestCase):
    """
    Подпись «Кем создана» у заявки без сотрудника.

    Лид, загруженный из рекламного кабинета, не должен выглядеть как
    пришедший с сайта: у него нет сотрудника, но и к сайту он отношения
    не имеет.
    """

    def setUp(self):
        self.company = Company.objects.create(name='Andijan', code='AND')
        self.client_obj = Client.objects.create(full_name='Лид', company=self.company)
        self.user = User.objects.create_user('rop_1', password='pass-for-tests',
                                             first_name='Nigora', last_name='Tolibova')
        self.api = APIClient()
        self.api.force_authenticate(
            self._as_system_admin(User.objects.create_user('root', password='pass-for-tests')))

    @staticmethod
    def _as_system_admin(user):
        user.profile.is_system_admin = True
        user.profile.save()
        return User.objects.get(pk=user.pk)

    def author_of(self, application):
        response = self.api.get('/api/applications/')
        self.assertEqual(response.status_code, 200, response.data)
        rows = response.data['results'] if isinstance(response.data, dict) else response.data
        row = next(r for r in rows if r['id'] == application.pk)
        return row['created_by']

    def make(self, source, created_by=None):
        return Application.objects.create(
            client=self.client_obj, company=self.company, status='NEW',
            source=source, created_by=created_by)

    def test_lead_without_an_employee_is_signed_by_the_system(self):
        application = self.make(Application.ApplicationSource.SOCIAL_MEDIA)
        self.assertEqual(self.author_of(application), 'Система')

    def test_site_application_keeps_its_own_label(self):
        application = self.make(Application.ApplicationSource.INTERNET)
        self.assertEqual(self.author_of(application), 'Заявка с сайта')

    def test_employee_is_shown_by_name(self):
        application = self.make(Application.ApplicationSource.OFFICE, created_by=self.user)
        self.assertEqual(self.author_of(application), 'Nigora Tolibova')

    def test_imported_leads_are_signed_by_the_system(self):
        import tempfile

        frame = pd.DataFrame([['Rustambek', '+998940360808', '+998940360808', '30.11.2026', 1]],
                             columns=['Ism', 'Telefon', 'Formada yozilgani',
                                      'Birinchi yozilgan vaqt', 'Necha marta yozilgan'])
        handle, path = tempfile.mkstemp(suffix='.xlsx')
        os.close(handle)
        frame.to_excel(path, index=False)
        try:
            call_command('import_leads', path, company=self.company.pk, apply=True,
                         stdout=io.StringIO())
        finally:
            os.unlink(path)

        application = Application.objects.get(client__full_name='Rustambek')
        self.assertEqual(self.author_of(application), 'Система')
