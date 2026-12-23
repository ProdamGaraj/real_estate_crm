"""
Отчёты «Конверсия» и «Звонки по сотрудникам» (по образцу MemorCRM).

Заказчик 20.12.2026: сколько времени говорил каждый сотрудник и со
сколькими людьми; отдельно — разговор состоялся и все звонки; таблица
конверсии по менеджерам, где число открывает список записей. Проверяется:

* лиды делятся без остатка на качественные, нецелевые и необработанные;
* звонки: состоявшиеся, собеседники (номер — один раз), время разговора;
* визит и повторный визит; продажа — по дате договора;
* конверсии; итог «собеседников» не равен сумме строк;
* список за числом, права разделов и области «только свои», Excel.
"""

import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.calls.models import Call
from apps.crm.models import Application, ApplicationStatus, Client, LeadOption, Meeting
from apps.deals.models import Deal
from apps.realty.models import Building, Project, Property
from apps.dashboards.conversion import compare_range
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()
URL = '/api/reports/conversion/'
ALL = ['CLIENT', 'APPLICATION', 'CALL', 'MEETING', 'DEAL', 'PROPERTY', 'PROJECT', 'BUILDING']


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class ConversionReportTests(TestCase):
    def setUp(self):
        call_command('init_permissions', stdout=io.StringIO())
        self.today = timezone.localdate()
        self.yesterday = self.today - timedelta(days=1)
        self.company = Company.objects.create(name='Альфа', code='CNV_A', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.department = Department.objects.create(company=self.company, name='Продажи', code='CNV_D')
        self.head = self.employee('cnv_head', 'Анна', ALL + ['REPORT'])
        self.second = self.employee('cnv_second', 'Борис', ALL)
        self.client_a = Client.objects.create(full_name='Каримов', company=self.company, created_by=self.head)
        self.client_a.phone_numbers.create(phone_number='+998901112233', is_primary=True)
        self.client_b = Client.objects.create(full_name='Юсупова', company=self.company, created_by=self.second)

        # Лиды: у Анны по одному каждого вида, у Бориса один в работе, один без ответственного
        for status in ('NEW', 'IN_PROGRESS', 'JUNK', 'CLOSED_WON'):
            self.lead(self.head, status)
        self.lead(self.second, 'IN_PROGRESS', self.client_b)
        self.unassigned = self.lead(None, 'NEW')

        # Звонки: Анна дважды говорила с одним номером и раз не дозвонилась; Борис — один разговор
        self.call(self.head, 'out', 'answered', '+998901112233', 60, client=self.client_a)
        self.call(self.head, 'out', 'answered', '+998901112233', 120, client=self.client_a)
        self.call(self.head, 'in', 'no_answer', '+998905556677', 0)
        self.call(self.second, 'out', 'answered', '+998907778899', 30)

        # Визиты: Каримов приходил вчера и сегодня — второй визит повторный
        self.meeting(self.head, self.client_a, self.yesterday)
        self.meeting(self.head, self.client_a, self.today)
        self.meeting(self.head, self.client_b, self.today, status='NEW')

        # Продажа Анны сегодня и отменённая — не в счёт
        self.project = Project.objects.create(name='ЖК Север', address='А', company=self.company,
                                              price_currency='UZS')
        self.building = Building.objects.create(project=self.project, name='1', floors_count=9)
        self.deal(self.head, 'IN_PROGRESS', '1')
        self.deal(self.head, 'CANCELLED', '2')

        self.api = APIClient()
        self.api.force_authenticate(self.head)

    # ─────────────────────────── данные ───────────────────────────

    def employee(self, username, first_name, resources, scope=('COMPANY', 'OWN')):
        role = Role.objects.create(name=username, code=username.upper())
        role.permissions.set(Permission.objects.filter(resource__in=resources, scope__in=scope))
        user = User.objects.create_user(username, password='pass-for-tests', first_name=first_name)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company, profile.department = self.company, self.department
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def lead(self, author, status, client=None):
        return Application.objects.create(client=client or self.client_a, company=self.company, source='CALL',
                                          status=status, created_by=author)

    def call(self, user, direction, status, phone, talk, client=None):
        return Call.objects.create(company=self.company, user=user, direction=direction, status=status,
                                   client_phone=phone, started_at=timezone.now(), talk_sec=talk,
                                   duration_sec=talk, client=client)

    def meeting(self, executor, client, day, status='COMPLETED'):
        at = timezone.make_aware(datetime.combine(day, time(11, 0)))
        return Meeting.objects.create(company=self.company, client=client, executor=executor, creator=executor,
                                      status=status, planned_date=at,
                                      actual_date=at if status == 'COMPLETED' else None)

    def deal(self, author, status, number):
        unit = Property.objects.create(building=self.building, property_type='APARTMENT', status='IN_DEAL',
                                       unit_number=number, floor=1, area=Decimal('50'), price=Decimal('1'))
        return Deal.objects.create(company=self.company, client=self.client_a, property=unit, status=status,
                                   created_by=author, currency='UZS', initial_price=Decimal('100'),
                                   initial_price_per_sqm=Decimal('1'), contract_price=Decimal('100'),
                                   contract_date=self.today)

    def report(self, **params):
        query = {'period': 'custom', 'from': self.yesterday.isoformat(), 'to': self.today.isoformat(), **params}
        response = self.api.get(URL, query)
        self.assertEqual(response.status_code, 200, getattr(response, 'data', None))
        return response.data

    def row(self, data, user):
        return next(r for r in data['rows'] if r['user'] == (user.pk if user else None))

    # ─────────────────────────── таблица ───────────────────────────

    def test_manager_row(self):
        values = self.row(self.report(), self.head)['values']
        self.assertEqual((values['leads'], values['qualified'], values['junk'], values['unprocessed']), (4, 1, 1, 2))
        self.assertEqual((values['calls'], values['incoming'], values['outgoing']), (3, 1, 2))
        self.assertEqual((values['contact'], values['missed'], values['people']), (2, 1, 1))
        self.assertEqual((values['dialed'], values['dialed_contact']), (2, 2))
        self.assertEqual((values['talk_sec'], values['talk_minutes'], values['avg_talk_sec']), (180, 3, 90))
        self.assertEqual((values['visits'], values['repeat_visits'], values['sales']), (2, 1, 1))

    def test_ratios(self):
        ratios = self.row(self.report(), self.head)['ratios']
        self.assertEqual(ratios['qualified_share'], 25.0)
        # Дозвон: оба исходящих Анны приняты, входящий без ответа не в счёт
        self.assertEqual(ratios['contact_share'], 100.0)
        self.assertEqual(ratios['visit_from_lead'], 50.0)
        self.assertEqual(ratios['sale_from_visit'], 50.0)
        self.assertEqual(ratios['sale_from_lead'], 25.0)

    def test_totals_and_unassigned_row(self):
        data = self.report()
        totals = data['totals']
        self.assertEqual(totals['leads'], 6)
        self.assertEqual(totals['leads'], totals['qualified'] + totals['junk'] + totals['unprocessed'])
        # Собеседники в итоге — разные номера на всех, а не сумма по строкам
        self.assertEqual(totals['people'], 2)
        self.assertEqual(data['rows'][-1]['user'], None)
        self.assertEqual(data['rows'][-1]['name'], 'Ответственный не назначен')
        self.assertEqual(self.row(data, None)['values']['unprocessed'], 1)

    def test_conversion_counts_outgoing_calls_only(self):
        self.call(self.head, 'in', 'answered', '+998901112233', 60)
        self.call(self.head, 'out', 'no_answer', '+998901112233', 0)
        data = self.report()
        values = self.row(data, self.head)['values']
        self.assertEqual((values['dialed'], values['dialed_contact'], values['calls'], values['contact']), (3, 2, 5, 3))
        # Время разговора — по всем звонкам, список за числом совпадает с числом
        self.assertEqual(values['talk_minutes'], 4)
        self.assertEqual(self.items('dialed', self.head)['total'], 3)
        self.assertEqual(self.items('dialed_contact', self.head)['total'], 2)
        self.assertIn('dialed', data['conversion_columns'])
        self.assertNotIn('calls', data['conversion_columns'])

    # ─────────────────────────── сравнение ───────────────────────────

    def test_compare_with_previous_period(self):
        ago = timezone.now() - timedelta(days=2)
        Application.objects.filter(pk=self.unassigned.pk).update(created_at=ago)
        former = self.employee('cnv_former', 'Дина', ALL)
        gone = self.lead(former, 'NEW')
        Application.objects.filter(pk=gone.pk).update(created_at=ago)
        self.assertIsNone(self.report()['compare'])
        data = self.report(compare='prev')
        self.assertEqual(data['compare']['to'], (self.today - timedelta(days=2)).isoformat())
        self.assertEqual((data['totals']['leads'], data['compare']['values']['leads']), (5, 2))
        # Дина была только в прошлом отрезке, но в таблице есть
        dina = self.row(data, former)
        self.assertEqual((dina['values']['leads'], dina['previous']['values']['leads']), (0, 1))
        self.assertEqual(sum(r['previous']['values']['leads'] for r in data['rows']), 2)
        chosen = self.report(compare='prev', people=str(former.pk))
        self.assertEqual(chosen['compare']['values']['leads'], 1)

    def test_compare_range(self):
        month = (date(2026, 12, 1), date(2026, 12, 31))
        today = date(2026, 12, 23)
        self.assertEqual(compare_range('prev', *month, today), (date(2026, 11, 1), date(2026, 11, 23)))
        self.assertEqual(compare_range('year', *month, today), (date(2025, 12, 1), date(2025, 12, 23)))
        # Завершённый период — целиком; короткий февраль не вылезает в март
        self.assertEqual(compare_range('prev', *month, date(2027, 1, 5)), (date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual(compare_range('prev', date(2027, 3, 1), date(2027, 3, 31), date(2027, 3, 30)),
                         (date(2027, 2, 1), date(2027, 2, 28)))
        self.assertEqual(compare_range('year', date(2028, 2, 1), date(2028, 2, 29), date(2028, 3, 5)),
                         (date(2027, 2, 1), date(2027, 2, 28)))
        self.assertIsNone(compare_range('prev', None, None, today))
        self.assertIsNone(compare_range('none', *month, today))

    # ─────────────────────────── пороги цветов ───────────────────────────

    def test_thresholds(self):
        def shown(user):
            self.api.force_authenticate(user)
            data = self.report()
            return next(r['thresholds'] for r in data['ratios'] if r['key'] == 'sale_from_lead'), data

        url = URL + 'settings/'
        payload = {'thresholds': {'sale_from_lead': {'warn': 2, 'good': 6.5}}}
        self.assertEqual(shown(self.head)[0], {'warn': 1, 'good': 3})
        self.assertTrue(shown(self.head)[1]['can_edit_thresholds'])
        self.assertEqual(self.api.put(url, payload, format='json').status_code, 200)
        self.assertEqual(shown(self.head)[0], {'warn': 2.0, 'good': 6.5})
        # Остальные пороги при частичном сохранении остаются
        self.api.put(url, {'thresholds': {'contact_share': {'warn': 10, 'good': 20}}}, format='json')
        self.assertEqual(shown(self.head)[0], {'warn': 2.0, 'good': 6.5})
        for bad in ({}, {'nope': {'warn': 1, 'good': 2}}, {'sale_from_lead': {'warn': 9, 'good': 2}},
                    {'sale_from_lead': {'warn': 'nan', 'good': 'nan'}}, {'sale_from_lead': {'warn': 1}}):
            self.assertEqual(self.api.put(url, {'thresholds': bad}, format='json').status_code, 400, bad)

        # Только просмотр отчётов — пороги видны, но не меняются
        viewer = self.employee('cnv_viewer', 'Ева', ALL)
        role = viewer.profile.roles.first()
        role.permissions.add(*Permission.objects.filter(resource='REPORT', action='VIEW', scope='COMPANY'))
        viewer = User.objects.get(pk=viewer.pk)
        value, data = shown(viewer)
        self.assertEqual(value, {'warn': 2.0, 'good': 6.5})
        self.assertFalse(data['can_edit_thresholds'])
        self.assertEqual(self.api.put(url, payload, format='json').status_code, 403)

        # Чужая компания своих порогов не получает
        other = self.employee('cnv_other', 'Зоя', ALL + ['REPORT'])
        other.profile.company = Company.objects.create(name='Бета', code='CNV_B')
        other.profile.save()
        self.assertEqual(shown(User.objects.get(pk=other.pk))[0], {'warn': 1, 'good': 3})

    def test_people_filter(self):
        data = self.report(people=str(self.second.pk))
        self.assertEqual([r['user'] for r in data['rows']], [self.second.pk])
        self.assertEqual(data['totals']['leads'], 1)
        # Варианты кнопки — все сотрудники периода, а не только выбранные
        self.assertEqual({p['key'] for p in data['people']},
                         {str(self.head.pk), str(self.second.pk), 'none'})
        with_none = self.report(people=f'{self.second.pk},none')
        self.assertEqual({r['user'] for r in with_none['rows']}, {self.second.pk, None})

    def test_period_excludes_older_records(self):
        old = timezone.now() - timedelta(days=60)
        Application.objects.filter(pk=self.unassigned.pk).update(created_at=old)
        data = self.report()
        self.assertEqual(data['totals']['leads'], 5)
        # Визит только сегодняшний — повторный, вчерашний остаётся «раньше»
        today = self.report(**{'from': self.today.isoformat()})
        values = self.row(today, self.head)['values']
        self.assertEqual((values['visits'], values['repeat_visits']), (1, 1))

    # ─────────────────────────── список за числом ───────────────────────────

    def items(self, metric, user, **params):
        query = {'metric': metric, 'user': 'none' if user is None else user.pk, 'period': 'custom',
                 'from': self.yesterday.isoformat(), 'to': self.today.isoformat(), **params}
        response = self.api.get(URL + 'items/', query)
        self.assertEqual(response.status_code, 200, getattr(response, 'data', None))
        return response.data

    def test_items_behind_numbers(self):
        visits = self.items('visits', self.head)
        self.assertEqual(visits['total'], 2)
        self.assertEqual(visits['rows'][0]['client'], 'Каримов')
        self.assertEqual(visits['rows'][0]['phone'], '+998901112233')
        self.assertEqual(self.items('repeat_visits', self.head)['total'], 1)

        people = self.items('people', self.head)
        self.assertEqual(people['total'], 1)
        self.assertEqual(people['rows'][0]['link'], f'/clients/{self.client_a.pk}')

        unprocessed = self.items('unprocessed', None)
        self.assertEqual([r['id'] for r in unprocessed['rows']], [self.unassigned.pk])
        self.assertEqual(unprocessed['rows'][0]['link'], f'/applications/{self.unassigned.pk}')

        sales = self.items('sales', self.head)
        self.assertEqual(sales['total'], 1)
        self.assertTrue(sales['rows'][0]['link'].startswith('/deals/'))

    def test_quality_field_decides(self):
        """Качество лида важнее этапа: его ставит менеджер, а этап — только догадка."""
        good = LeadOption.objects.get(field='lead_quality', is_qualified=True)
        bad = LeadOption.objects.filter(field='lead_quality', is_qualified=False).first()
        early = self.lead(self.second, 'IN_PROGRESS')
        early.lead_quality = good
        early.save()
        late = self.lead(self.second, 'CLOSED_WON')
        late.lead_quality = bad
        late.save()
        values = self.row(self.report(), self.second)['values']
        # Третий лид Бориса — «В работе» без отметки: ещё не обработан
        self.assertEqual((values['leads'], values['qualified'], values['junk'], values['unprocessed']), (3, 1, 1, 1))
        self.assertEqual([r['id'] for r in self.items('qualified', self.second)['rows']], [early.pk])

    def test_company_status_names(self):
        # «Думают» — свой код статуса: в списке он называется как у компании
        ApplicationStatus.objects.create(company=self.company, code='THINKING', name='Думают', order=5)
        ApplicationStatus.objects.create(company=self.company, code='IN_PROGRESS', name='Квалификация', order=2)
        self.lead(self.second, 'THINKING')
        hints = {m['key']: m['hint'] for m in self.report()['metrics']}
        self.assertIn('«Качественный»', hints['qualified'])
        self.assertIn('«Квалификация»', hints['unprocessed'])
        self.assertEqual({r['status'] for r in self.items('qualified', self.second)['rows']}, {'Думают'})

    def test_unknown_metric(self):
        response = self.api.get(URL + 'items/', {'metric': 'nope'})
        self.assertEqual(response.status_code, 400)

    # ─────────────────────────── права ───────────────────────────

    def test_needs_report_permission(self):
        self.api.force_authenticate(self.second)
        self.assertEqual(self.api.get(URL).status_code, 403)

    def test_section_without_view_permission_is_hidden(self):
        no_calls = self.employee('cnv_nocalls', 'Вера', ['CLIENT', 'APPLICATION', 'MEETING', 'DEAL', 'REPORT'])
        self.api.force_authenticate(no_calls)
        data = self.report()
        self.assertFalse(data['sources']['calls'])
        self.assertNotIn('calls', {m['key'] for m in data['metrics']})
        self.assertNotIn('contact_share', {r['key'] for r in data['ratios']})
        self.assertEqual(self.api.get(URL + 'items/', {'metric': 'calls'}).status_code, 403)

    def test_own_scope_sees_only_own_records(self):
        own = self.employee('cnv_own', 'Глеб', ALL + ['REPORT'], scope=('OWN',))
        self.lead(own, 'IN_PROGRESS')
        self.api.force_authenticate(own)
        data = self.report()
        self.assertEqual(data['totals']['leads'], 1)
        self.assertEqual([r['user'] for r in data['rows']], [own.pk])

    # ─────────────────────────── Excel ───────────────────────────

    def test_excel_files(self):
        query = {'period': 'custom', 'from': self.yesterday.isoformat(), 'to': self.today.isoformat(),
                 'export': 'excel'}
        calls = self.api.get(URL, {**query, 'kind': 'calls'})
        self.assertEqual(calls.status_code, 200)
        sheet = load_workbook(io.BytesIO(calls.content)).worksheets[0]
        header = [cell.value for cell in sheet[1]]
        self.assertIn('Собеседников', header)
        anna = next(row for row in sheet.iter_rows(min_row=2, values_only=True) if row[0] == 'Анна')
        self.assertEqual(anna[header.index('Время разговора')], '00:03:00')

        conversion = self.api.get(URL, {**query, 'kind': 'conversion'})
        sheet = load_workbook(io.BytesIO(conversion.content)).worksheets[0]
        header = [cell.value for cell in sheet[1]]
        self.assertIn('Продажа из лида, %', header)
        self.assertEqual(sheet.cell(row=sheet.max_row, column=1).value, 'Итого')
        self.assertEqual(len(header), len(set(header)))

        compared = self.api.get(URL, {**query, 'kind': 'conversion', 'compare': 'prev'})
        book = load_workbook(io.BytesIO(compared.content))
        header = [cell.value for cell in book.worksheets[0][1]]
        self.assertEqual(header[1:3], ['Лид', 'Лид — было'])
        self.assertIn('Сравнение с периодом', [row[0] for row in book.worksheets[1].iter_rows(values_only=True)])
