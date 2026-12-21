"""
Воронка заявок по таблице заказчика от 20.12.2026.

* на этап не перейти без обязательных полей; дозаполнить и перейти можно
  одним запросом; уже стоящую на этапе заявку можно сохранять и без них;
* варианты меню — своей компании, своего поля и действующие;
* встречи, сделка и первая оплата двигают заявку сами;
* «Недозвон»: одна открытая задача, следующая — по расписанию, уход с этапа
  её отменяет;
* передача заявки уносит открытые задачи и встречи; чужую менеджер не отдаст;
* чужая заявка находится поиском, но не открывается и не выгружается;
* выгрузка и расторжение договора — отдельные права.
"""

import io
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.callbacks import CALL_DAYS, next_call
from apps.crm.models import Application, ApplicationStatus, Client, LeadOption, Meeting, RejectionReason
from apps.deals.models import Deal
from apps.finances.models import BeneficiaryAccount, Payment
from apps.realty.models import Building, Project, Property
from apps.tasks.models import Task
from permissions.models import Company, Department, Permission, Role, UserProfile

User = get_user_model()


def silent(command, *args, **kwargs):
    out = io.StringIO()
    call_command(command, *args, stdout=out, stderr=out, **kwargs)
    return out.getvalue()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class FunnelTestCase(TestCase):
    OWN = ['CLIENT', 'APPLICATION', 'MEETING', 'TASK', 'BOOKING', 'DEAL', 'PAYMENT']

    @classmethod
    def setUpTestData(cls):
        silent('init_permissions')
        silent('setup_sales_funnel', '--apply')
        cls.company = Company.objects.create(name='Альфа', code='FNL_A', deal_currency='UZS',
                                             supported_currencies=['UZS'])
        cls.other = Company.objects.create(name='Бета', code='FNL_B', deal_currency='UZS')
        cls.department = Department.objects.create(company=cls.company, name='Продажи', code='FNL_D')
        realty = Permission.objects.filter(resource__in=['PROPERTY', 'PROJECT', 'BUILDING'], scope='COMPANY')
        cls.head = cls.employee('fnl_head', 'Анна', [
            *Permission.objects.filter(resource__in=cls.OWN, scope='COMPANY'), *realty])
        # Менеджер видит только своё, отдаёт своё, чужое находит поиском
        manager = [
            *Permission.objects.filter(resource__in=cls.OWN, scope='OWN').exclude(
                action__in=['EXPORT', 'CANCEL', 'SEARCH']),
            Permission.objects.get(code='SEARCH_APPLICATION_COMPANY'), *realty,
        ]
        cls.manager = cls.employee('fnl_manager', 'Борис', manager)
        cls.colleague = cls.employee('fnl_colleague', 'Вера', manager)
        cls.stranger = cls.employee('fnl_stranger', 'Чужой', manager, company=cls.other)
        # Паспорт нужен, чтобы оформить сделку
        cls.client_a = Client.objects.create(
            full_name='Каримов Азиз', company=cls.company, created_by=cls.manager, passport_series='AA',
            passport_number='1234567', passport_issued_by='ИИБ', passport_issued_date=date(2020, 1, 1),
            pinfl='12345678901234', registration_address='Андижан')
        cls.client_a.phone_numbers.create(phone_number='+998901112233', is_primary=True)

    @classmethod
    def employee(cls, username, first_name, permissions, company=None):
        role = Role.objects.create(name=username, code=username.upper())
        role.permissions.set(permissions)
        user = User.objects.create_user(username, password='pass-for-tests', first_name=first_name)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company or cls.company
        profile.department = cls.department if company is None else None
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def setUp(self):
        self.application = self.lead(self.manager)
        self.as_manager = self.api(self.manager)
        self.as_head = self.api(self.head)

    def api(self, user):
        client = APIClient()
        client.force_authenticate(User.objects.get(pk=user.pk))
        return client

    def lead(self, author, status='NEW', client=None, company=None):
        return Application.objects.create(client=client or self.client_a, company=company or self.company,
                                          source='CALL', status=status, created_by=author)

    def option(self, field, **extra):
        return LeadOption.objects.filter(field=field, company=None, **extra).first()

    def all_fields(self):
        return {field: self.option(field).pk for field in LeadOption.Field.values}

    def patch(self, api=None, application=None, **payload):
        application = application or self.application
        return (api or self.as_manager).patch(f'/api/applications/{application.pk}/', payload, format='json')

    def status(self, application=None):
        application = application or self.application
        application.refresh_from_db()
        return application.status


class StageRequirementTests(FunnelTestCase):
    def test_stage_needs_its_fields(self):
        response = self.patch(status='THINKING')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.data['missing_fields']), {
            'desired_area', 'payment_method', 'region', 'lead_quality', 'purchase_term', 'client_type'})
        self.assertIn('качество лида', str(response.data['detail']))
        self.assertEqual(self.status(), 'NEW')

    def test_fields_and_stage_in_one_request(self):
        fields = self.all_fields()
        fields.pop('initial_payment')
        response = self.patch(status='THINKING', **fields)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['missing_fields'], [])
        self.assertEqual(self.status(), 'THINKING')
        action = self.application.logs.first().action
        # В журнале — слова, а не номера вариантов и не коды этапов
        self.assertIn("'Статус заявки' изменено с 'Новый лид' на 'Думают'", action)
        self.assertIn("'Тип клиента' изменено с 'пусто' на 'A'", action)
        self.assertNotIn('missing_fields', action)
        # Для «Пришёл» не хватает только взноса
        response = self.patch(status='VISITED')
        self.assertEqual(response.data['missing_fields'], ['initial_payment'])

    def test_free_stages(self):
        for code in ('IN_PROGRESS', 'NO_ANSWER', 'NO_SHOW'):
            self.assertEqual(self.patch(status=code).status_code, 200, code)

    def test_saving_does_not_require_stage_fields(self):
        stuck = self.lead(self.manager, 'VISITED')
        response = self.patch(application=stuck, notes='Перезвонить завтра')
        self.assertEqual(response.status_code, 200)
        self.assertIn('initial_payment', response.data['missing_fields'])

    def test_unsuccessful_needs_quality_and_reason(self):
        quality = self.option('lead_quality', is_qualified=False).pk
        self.assertIn('rejection_reason_id', self.patch(status='JUNK', lead_quality=quality).data)
        reason = RejectionReason.objects.get(name='Передумал покупать')
        self.assertEqual(self.patch(status='JUNK', rejection_reason_id=reason.pk).data['missing_fields'],
                         ['lead_quality'])
        self.assertEqual(self.patch(status='JUNK', lead_quality=quality,
                                    rejection_reason_id=reason.pk).status_code, 200)

    def test_manager_reads_reasons_without_settings_permission(self):
        names = {row['name'] for row in self.as_manager.get('/api/rejection-reasons/').data}
        self.assertIn('Неверный номер', names)
        self.assertEqual(self.as_manager.post('/api/rejection-reasons/', {'name': 'x'}).status_code, 403)

    def test_foreign_or_wrong_option_is_refused(self):
        alien = LeadOption.objects.create(company=self.other, field='region', name='Чужой регион')
        off = LeadOption.objects.create(company=self.company, field='region', name='Старый', is_active=False)
        for pk in (alien.pk, off.pk, self.option('client_type').pk):
            self.assertEqual(self.patch(region=pk).status_code, 400)

    def test_responsible_is_required_and_assigned_in_the_same_request(self):
        unassigned = self.lead(None)
        response = self.patch(self.as_head, unassigned, status='IN_PROGRESS')
        self.assertEqual(response.data['missing_fields'], ['responsible'])
        response = self.patch(self.as_head, unassigned, status='IN_PROGRESS', responsible_id=self.colleague.pk)
        self.assertEqual(response.status_code, 200, response.data)
        unassigned.refresh_from_db()
        self.assertEqual((unassigned.created_by, unassigned.status), (self.colleague, 'IN_PROGRESS'))
        self.assertTrue(unassigned.logs.filter(action__contains='без ответственного → Вера').exists())

    def test_list_carries_option_ids(self):
        self.patch(client_type=self.option('client_type').pk)
        row = self.as_manager.get('/api/applications/').data[0]
        self.assertEqual(row['client_type'], self.option('client_type').pk)
        self.assertFalse(row['is_foreign'])

    def test_filter_by_option(self):
        self.patch(client_type=self.option('client_type').pk)
        self.lead(self.manager)
        rows = self.as_manager.get('/api/applications/', {'client_type': self.option('client_type').pk}).data
        self.assertEqual([row['id'] for row in rows], [self.application.pk])


class LeadOptionTests(FunnelTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.api(self.employee('fnl_settings', 'Настройщик', list(
            Permission.objects.filter(resource='APPLICATION_STATUS', scope='COMPANY'))))

    def test_everyone_reads_only_settings_write(self):
        rows = self.as_manager.get('/api/lead-options/').data
        self.assertEqual({row['field'] for row in rows}, set(LeadOption.Field.values))
        payload = {'field': 'region', 'name': 'Казахстан'}
        self.assertEqual(self.as_manager.post('/api/lead-options/', payload).status_code, 403)
        created = self.admin.post('/api/lead-options/', payload)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(LeadOption.objects.get(pk=created.data['id']).company, self.company)
        self.assertEqual(self.admin.post('/api/lead-options/', payload).status_code, 400)

    def test_shared_option_is_for_system_admin(self):
        shared = self.option('region')
        self.assertEqual(self.admin.patch(f'/api/lead-options/{shared.pk}/', {'name': 'x'}).status_code, 403)

    def test_used_option_is_switched_off_not_deleted(self):
        option = LeadOption.objects.create(company=self.company, field='region', name='Казахстан')
        self.patch(region=option.pk)
        self.assertEqual(self.admin.delete(f'/api/lead-options/{option.pk}/').status_code, 400)
        self.assertEqual(self.admin.patch(f'/api/lead-options/{option.pk}/', {'is_active': False}).status_code, 200)
        # Отключённый вариант в заявке остаётся и сохранению не мешает
        self.assertEqual(self.patch(region=option.pk, notes='ок').status_code, 200)

    def test_required_fields_are_validated(self):
        status = ApplicationStatus.objects.create(company=self.company, code='SPECIAL', name='Особый')
        url = f'/api/application-statuses/{status.pk}/'
        self.assertEqual(self.admin.patch(url, {'required_fields': ['nope']}, format='json').status_code, 400)
        response = self.admin.patch(url, {'required_fields': ['region', 'responsible', 'region']}, format='json')
        self.assertEqual(response.data['required_fields'], ['responsible', 'region'])
        self.assertEqual(self.patch(status='SPECIAL').data['missing_fields'], ['region'])


class AutomaticMoveTests(FunnelTestCase):
    def meeting(self, days=1):
        response = self.as_manager.post('/api/meetings/', {
            'client_id': self.client_a.pk, 'application_id': self.application.pk, 'executor_id': self.manager.pk,
            'planned_date': (timezone.now() + timedelta(days=days)).isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data['id']

    def finish(self, pk, status):
        response = self.as_manager.patch(f'/api/meetings/{pk}/', {
            'status': status, 'result_comment': 'итог', 'actual_date': timezone.now().isoformat(),
        }, format='json')
        self.assertEqual(response.status_code, 200, response.data)

    def test_meeting_moves_the_lead(self):
        first = self.meeting()
        self.assertEqual(self.status(), 'MEETING_SCHEDULED')
        self.finish(first, 'CANCELLED')
        self.assertEqual(self.status(), 'NO_SHOW')
        second = self.meeting(2)
        self.assertEqual(self.status(), 'MEETING_SCHEDULED')
        self.finish(second, 'COMPLETED')
        self.assertEqual(self.status(), 'VISITED')
        # Клиент пришёл, хотя данных нет: карточка показывает, чего не хватает
        self.assertIn('initial_payment', self.as_manager.get(
            f'/api/applications/{self.application.pk}/').data['missing_fields'])
        self.assertTrue(self.application.logs.filter(action__contains='«Пришёл»: встреча').exists())

    def test_cancelled_meeting_with_another_planned(self):
        first, _second = self.meeting(1), self.meeting(2)
        self.finish(first, 'CANCELLED')
        self.assertEqual(self.status(), 'MEETING_SCHEDULED')

    def test_meeting_does_not_pull_a_buyer_back(self):
        Application.objects.filter(pk=self.application.pk).update(status='DEAL')
        self.finish(self.meeting(), 'COMPLETED')
        self.assertEqual(self.status(), 'DEAL')

    def test_company_without_the_stage_is_untouched(self):
        ApplicationStatus.objects.filter(code__in=['MEETING_SCHEDULED', 'VISITED']).update(is_active=False)
        self.finish(self.meeting(), 'COMPLETED')
        self.assertEqual(self.status(), 'NEW')

    def make_deal(self):
        project = Project.objects.create(name='ЖК', address='А', company=self.company, price_currency='UZS')
        building = Building.objects.create(project=project, name='1', floors_count=9)
        unit = Property.objects.create(building=building, property_type='APARTMENT',
                                       status=Property.PropertyStatus.values[0],
                                       unit_number='1', floor=1, area=Decimal('50'), price=Decimal('1000'))
        response = self.as_manager.post('/api/deals/', {
            'client_id': self.client_a.pk, 'client': self.client_a.pk, 'property': unit.pk,
            'property_id': unit.pk, 'application': self.application.pk, 'application_id': self.application.pk,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return Deal.objects.get()

    def test_deal_and_first_payment(self):
        deal = self.make_deal()
        self.assertEqual(deal.application_id, self.application.pk)
        self.assertEqual(self.status(), 'DEAL')
        account = BeneficiaryAccount.objects.create(name='Счёт', company=self.company)
        payment = Payment.objects.create(
            deal=deal, client=self.client_a, company=self.company, amount=Decimal('100'), currency='UZS',
            due_date=date.today(), beneficiary_account=account, created_by=self.manager)
        url = f'/api/finances/payments/{payment.pk}/'
        paid = self.as_manager.patch(url, {'payment_date': date.today().isoformat()}, format='json')
        self.assertEqual(paid.status_code, 200, paid.data)
        self.assertEqual(self.status(), 'CLOSED_WON')
        self.as_manager.patch(url, {'payment_date': None}, format='json')
        self.assertEqual(self.status(), 'DEAL')

    def test_cancelling_a_contract_is_a_separate_right(self):
        deal = self.make_deal()
        url = f'/api/deals/{deal.pk}/cancel/'
        self.assertEqual(self.as_manager.post(url, {'cancellation_reason': 'x'}).status_code, 403)
        self.assertEqual(self.as_head.post(url, {'cancellation_reason': 'x'}).status_code, 200)
        self.assertEqual(self.status(), 'IN_PROGRESS')


class CallbackTests(FunnelTestCase):
    def tasks(self, **filters):
        return Task.objects.filter(application=self.application, auto_kind='CALLBACK', **filters)

    def test_schedule(self):
        start = date(2027, 1, 1)
        days, after = [], start
        while (found := next_call(start, after)) is not None:
            after = found[0]
            days.append((after - start).days)
        self.assertEqual(days[:11], [1, 2, 3, 5, 7, 9, 13, 17, 21, 28, 35])
        self.assertEqual(tuple(days), CALL_DAYS)
        self.assertLessEqual(days[-1], 90)

    def test_one_task_and_next_after_completion(self):
        self.patch(status='NO_ANSWER')
        task = self.tasks().get()
        tomorrow = timezone.localdate() + timedelta(days=1)
        self.assertEqual(timezone.localtime(task.deadline).date(), tomorrow)
        self.assertEqual((task.assignee, task.client), (self.manager, self.client_a))
        self.assertIn('+998901112233', task.description)
        silent('plan_callbacks')
        self.assertEqual(self.tasks().count(), 1)

        response = self.as_manager.post(f'/api/tasks/{task.pk}/complete/')
        self.assertEqual(response.status_code, 200, response.data)
        # Позвонили сегодня, раньше срока: следующий звонок — завтра
        following = self.tasks(status='NEW').get()
        self.assertEqual(timezone.localtime(following.deadline).date(), tomorrow)

    def test_leaving_the_stage_cancels_the_task(self):
        self.patch(status='NO_ANSWER')
        self.patch(status='IN_PROGRESS')
        self.assertEqual(self.tasks().get().status, 'CANCELLED')

    def test_missed_days_are_not_piled_up(self):
        long_ago = timezone.now() - timedelta(days=6)
        Application.objects.filter(pk=self.application.pk).update(status='NO_ANSWER', status_changed_at=long_ago)
        self.assertIn('1', silent('plan_callbacks', '--dry-run'))
        silent('plan_callbacks')
        # Шестой день: пропущены 1, 2, 3 и 5-й, ближайший — седьмой
        self.assertEqual(timezone.localtime(self.tasks().get().deadline).date(),
                         timezone.localdate() + timedelta(days=1))

    def test_without_responsible_waits_for_transfer(self):
        lead = self.lead(None, 'NO_ANSWER')
        silent('plan_callbacks')
        self.assertFalse(Task.objects.filter(application=lead).exists())
        self.as_head.post('/api/applications/transfer/', {'ids': [lead.pk], 'user': self.colleague.pk}, format='json')
        self.assertEqual(Task.objects.get(application=lead).assignee, self.colleague)

    def test_switched_off_rule(self):
        ApplicationStatus.objects.filter(code='NO_ANSWER').update(auto_callbacks=False)
        self.patch(status='NO_ANSWER')
        silent('plan_callbacks')
        self.assertFalse(self.tasks().exists())


class TransferTests(FunnelTestCase):
    URL = '/api/applications/transfer/'

    def test_manager_gives_own_lead_with_tasks_and_meetings(self):
        deadline = timezone.now() + timedelta(days=1)
        common = dict(title='t', description='d', creator=self.manager, assignee=self.manager,
                      company=self.company, application=self.application, deadline=deadline)
        opened = Task.objects.create(**common)
        done = Task.objects.create(**common, status='COMPLETED')
        meeting = Meeting.objects.create(company=self.company, client=self.client_a, application=self.application,
                                         creator=self.manager, executor=self.manager, planned_date=deadline)
        response = self.as_manager.post(self.URL, {'ids': [self.application.pk], 'user': self.colleague.pk},
                                        format='json')
        self.assertEqual((response.status_code, response.data), (200, {'moved': 1, 'denied': []}))
        for row in (opened, done, meeting):
            row.refresh_from_db()
        self.assertEqual((opened.assignee, done.assignee, meeting.executor),
                         (self.colleague, self.manager, self.colleague))
        # Новый лид, попавший к менеджеру, — на «Квалификации»
        self.assertEqual(self.status(), 'IN_PROGRESS')
        self.assertEqual(self.application.created_by, self.colleague)
        # Отдал — больше не видит
        self.assertEqual(self.as_manager.get(f'/api/applications/{self.application.pk}/').status_code, 404)

    def test_manager_cannot_take_a_colleagues_lead(self):
        foreign = self.lead(self.colleague)
        response = self.as_manager.post(self.URL, {'ids': [foreign.pk], 'user': self.manager.pk}, format='json')
        self.assertEqual(response.data['moved'], 0)
        foreign.refresh_from_db()
        self.assertEqual(foreign.created_by, self.colleague)
        self.assertEqual(self.patch(responsible_id=self.stranger.pk).status_code, 400)

    def test_head_distributes_new_leads(self):
        leads = [self.lead(None) for _ in range(3)]
        response = self.as_head.post(self.URL, {'ids': [lead.pk for lead in leads], 'user': self.manager.pk},
                                     format='json')
        self.assertEqual(response.data['moved'], 3)
        self.assertEqual({self.status(lead) for lead in leads}, {'IN_PROGRESS'})

    def test_assignees_are_own_company(self):
        names = {row['name'] for row in self.as_manager.get('/api/applications/assignees/').data}
        self.assertEqual(names, {'Анна', 'Борис', 'Вера'})
        response = self.as_head.post(self.URL, {'ids': [self.application.pk], 'user': self.stranger.pk}, format='json')
        self.assertEqual(response.status_code, 400)


class ForeignSearchTests(FunnelTestCase):
    def setUp(self):
        super().setUp()
        self.foreign = self.lead(self.colleague)

    def rows(self, **params):
        return {row['id']: row for row in self.as_manager.get('/api/applications/', params).data}

    def test_found_by_search_but_closed(self):
        self.assertEqual(set(self.rows()), {self.application.pk})
        for query in ('901112233', 'Каримов'):
            rows = self.rows(search=query)
            self.assertEqual(set(rows), {self.application.pk, self.foreign.pk}, query)
            self.assertTrue(rows[self.foreign.pk]['is_foreign'])
            self.assertFalse(rows[self.application.pk]['is_foreign'])
            self.assertEqual(rows[self.foreign.pk]['created_by'], 'Вера')
        self.assertEqual(self.as_manager.get(f'/api/applications/{self.foreign.pk}/').status_code, 404)
        self.assertEqual(self.patch(application=self.foreign, notes='x').status_code, 404)

    def test_short_query_other_company_and_people(self):
        self.assertEqual(set(self.rows(search='Ка')), {self.application.pk})
        client = Client.objects.create(full_name='Каримов Бета', company=self.other)
        alien = self.lead(self.stranger, client=client, company=self.other)
        self.assertNotIn(alien.pk, self.rows(search='Каримов'))
        people = self.as_manager.get('/api/applications/', {'people': 'options', 'search': 'Каримов'}).data
        self.assertNotIn('Вера', str(people))

    def test_export_right(self):
        url = '/api/applications/'
        for mode in ('columns', 'excel'):
            self.assertEqual(self.as_manager.get(url, {'export': mode}).status_code, 403)
        self.assertEqual(self.as_head.get(url, {'export': 'excel'}).status_code, 200)
        columns = {row['key'] for row in self.as_head.get(url, {'export': 'columns'}).data['columns']}
        self.assertLessEqual(set(LeadOption.Field.values), columns)


class FunnelCommandTests(TestCase):
    def test_dry_run_changes_nothing_and_second_run_is_clean(self):
        before = list(ApplicationStatus.objects.values_list('code', 'name'))
        self.assertIn('--apply', silent('setup_sales_funnel'))
        self.assertEqual(before, list(ApplicationStatus.objects.values_list('code', 'name')))
        silent('setup_sales_funnel', '--apply')
        self.assertIn('Всё уже настроено', silent('setup_sales_funnel'))
        self.assertFalse(ApplicationStatus.objects.get(code='CLOSED_LOST').is_active)

    def test_stage_with_leads_is_not_switched_off(self):
        company = Company.objects.create(name='А', code='CMD_A')
        client = Client.objects.create(full_name='К', company=company)
        Application.objects.create(client=client, company=company, source='CALL', status='CLOSED_LOST')
        self.assertIn('оставлен', silent('setup_sales_funnel', '--apply'))
        self.assertTrue(ApplicationStatus.objects.get(code='CLOSED_LOST').is_active)

    def test_status_change_moment(self):
        company = Company.objects.create(name='А', code='CMD_B')
        client = Client.objects.create(full_name='К', company=company)
        lead = Application.objects.create(client=client, company=company, source='CALL')
        old = timezone.make_aware(datetime(2026, 1, 1))
        Application.objects.filter(pk=lead.pk).update(status_changed_at=old)
        lead = Application.objects.get(pk=lead.pk)
        lead.notes = 'x'
        lead.save()
        self.assertEqual(lead.status_changed_at, old)
        lead.status = 'IN_PROGRESS'
        lead.save(update_fields=['status'])
        lead.refresh_from_db()
        self.assertGreater(lead.status_changed_at, old)
