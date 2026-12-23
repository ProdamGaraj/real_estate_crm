"""
Очередь заявок компании.

Проверяется то, на что заказчик будет смотреть глазами: кому досталась
заявка, почему, что стало, когда её не взяли вовремя, и что настройки
нельзя поменять чужой компании.
"""

import io
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Application, Client, ClientPhoneNumber, LeadSource, PreciseSource
from apps.meta_leads.models import MetaLeadSource
from apps.realty.models import Project
from apps.tasks.models import Task
from permissions.models import Company, PartnerAPIKey, Permission, Role, UserProfile

from .models import DistributionGroup, DistributionSettings, QueueEntry, Shift
from .services import pass_on_overdue, route_new, set_shift, tick

User = get_user_model()
LOCAL_CACHE = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
State = QueueEntry.State


@override_settings(CACHES=LOCAL_CACHE)
class QueueBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.company = Company.objects.create(name='Андижан', code='DIST_A')
        cls.other = Company.objects.create(name='Ташкент', code='DIST_B')
        cls.manager_role = Role.objects.get(code='MANAGER')
        cls.anna = cls.make_user('anna', cls.company, cls.manager_role)
        cls.bek = cls.make_user('bek', cls.company, cls.manager_role)
        cls.vera = cls.make_user('vera', cls.company, cls.manager_role)
        # РОП: ведёт настройки заявок и вправе передавать любые заявки компании
        cls.rop_role = Role.objects.create(name='РОП', code='DIST_ROP', scope='COMPANY')
        cls.rop_role.permissions.set(Permission.objects.filter(
            resource__in=('APPLICATION_STATUS', 'APPLICATION'), scope='COMPANY'))
        cls.rop = cls.make_user('rop', cls.company, cls.rop_role)
        cls.foreign_rop = cls.make_user('foreign', cls.other, cls.rop_role)

    @staticmethod
    def make_user(username, company, role):
        user = User.objects.create_user(username, password='x', first_name=username.title())
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company
        profile.is_active = True
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def setUp(self):
        self.group = DistributionGroup.objects.create(company=self.company, name='Все заявки', order=1)
        self.group.participants.set([self.anna, self.bek, self.vera])
        DistributionSettings.objects.update_or_create(company=self.company, defaults={'take_minutes': 10})
        self.phones = 0

    def shift(self, *users, day=None):
        for user in users:
            Shift.objects.update_or_create(
                user=user, defaults={'date': day or timezone.localdate(), 'started_at': timezone.now()})

    def application(self, source='INTERNET', phone=None, **fields):
        self.phones += 1
        client = Client.objects.create(full_name=f'Клиент {self.phones}', company=self.company)
        ClientPhoneNumber.objects.create(client=client, phone_number=phone or f'+99890000{self.phones:04d}')
        return Application.objects.create(client=client, company=self.company, source=source, **fields)

    def routed(self, application=None, **kwargs):
        application = application or self.application()
        route_new(application, **kwargs)
        application.refresh_from_db()
        return application

    def entry(self, application):
        return QueueEntry.objects.select_related('task').get(application=application)


class RoutingTests(QueueBase):
    def test_round_robin_only_among_those_on_shift(self):
        self.shift(self.anna, self.vera)
        authors = [self.routed().created_by for _ in range(4)]
        self.assertEqual(authors, [self.anna, self.vera, self.anna, self.vera])

    def test_assignment_gives_a_take_task_with_a_deadline(self):
        self.shift(self.bek)
        before = timezone.now()
        application = self.routed()
        entry = self.entry(application)
        self.assertEqual((entry.state, entry.assignee), (State.ASSIGNED, self.bek))
        task = entry.task
        self.assertEqual((task.auto_kind, task.assignee, task.application), (Task.AutoKind.TAKE, self.bek, application))
        self.assertTrue(before + timedelta(minutes=10) <= task.deadline <= timezone.now() + timedelta(minutes=10))
        self.assertEqual(entry.deadline, task.deadline)
        # Этап не трогаем: «Новая», пока менеджер её не взял
        self.assertEqual(application.status, 'NEW')
        self.assertTrue(application.logs.filter(action__startswith='Распределение (группа «Все заявки»)').exists())

    def test_nobody_on_shift_the_application_waits_for_the_first_to_come(self):
        first, second = self.routed(), self.routed()
        self.assertIsNone(first.created_by)
        self.assertEqual(self.entry(first).state, State.WAITING)

        set_shift(self.vera, True)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.created_by, second.created_by), (self.vera, self.vera))
        self.assertEqual(self.entry(second).state, State.ASSIGNED)

    def test_shift_closes_itself_at_midnight(self):
        self.shift(self.anna, day=timezone.localdate() - timedelta(days=1))
        self.assertIsNone(self.routed().created_by)

    def test_leaving_the_shift_stops_new_applications(self):
        self.shift(self.anna, self.bek)
        set_shift(self.anna, False)
        self.assertEqual([self.routed().created_by for _ in range(2)], [self.bek, self.bek])

    def test_dismissed_participant_is_skipped(self):
        self.shift(self.anna, self.bek)
        UserProfile.objects.filter(user=self.anna).update(is_active=False)
        self.assertEqual(self.routed().created_by, self.bek)

    def test_known_client_goes_to_his_manager_if_on_shift(self):
        self.shift(self.anna, self.bek)
        earlier = self.routed()
        self.assertEqual(earlier.created_by, self.anna)
        again = self.routed(Application.objects.create(client=earlier.client, company=self.company, source='CALL'))
        self.assertEqual(again.created_by, self.anna)
        # Очередь при этом не сдвинулась: следующий новый — второму
        self.assertEqual(self.routed().created_by, self.bek)

    def test_known_client_of_someone_off_shift_goes_by_queue(self):
        self.shift(self.anna)
        old = self.application(created_by=self.vera)
        again = self.routed(Application.objects.create(client=old.client, company=self.company, source='CALL'))
        self.assertEqual(again.created_by, self.anna)

    def test_without_a_matching_group_the_rop_distributes(self):
        self.group.delete()
        application = self.routed()
        self.assertIsNone(application.created_by)
        self.assertFalse(QueueEntry.objects.exists())
        self.assertTrue(application.logs.filter(action__contains='подходящей группы нет').exists())

    def test_manual_application_is_not_queued(self):
        self.shift(self.bek)
        application = self.application(created_by=self.anna)
        self.assertIsNone(route_new(application))


class RuleTests(QueueBase):
    def setUp(self):
        super().setUp()
        self.shift(self.anna, self.bek, self.vera)
        # Группа «Jahon» проверяется первой, «Все заявки» — после неё
        self.jahon = DistributionGroup.objects.create(company=self.company, name='Jahon', order=0)
        self.jahon.participants.set([self.vera])
        self.group.participants.set([self.anna, self.bek])

    def test_first_matching_group_wins_and_catch_all_takes_the_rest(self):
        self.jahon.source_types = ['SOCIAL_MEDIA']
        self.jahon.campaign_keywords = 'jahon, бозор'
        self.jahon.save()
        campaign = PreciseSource.objects.create(name='Yangi Jahon — декабрь', company=self.company)
        matched = self.routed(self.application(source='SOCIAL_MEDIA', precise_source=campaign))
        self.assertEqual(matched.created_by, self.vera)
        # Одного условия мало: нужны все заданные
        wrong_type = self.routed(self.application(source='INTERNET', precise_source=campaign))
        self.assertIn(wrong_type.created_by, (self.anna, self.bek))
        by_utm = self.routed(self.application(source='SOCIAL_MEDIA', utm_campaign='JAHON_ads'))
        self.assertEqual(by_utm.created_by, self.vera)
        # Латиница и кириллица — разные слова: «bozor» не совпадает с «бозор»
        latin = self.routed(self.application(source='SOCIAL_MEDIA', utm_campaign='bozor_ads'))
        self.assertNotEqual(latin.created_by, self.vera)

    def test_lead_source_project_and_meta_connection_rules(self):
        instagram = LeadSource.objects.create(name='Instagram', source_type='SOCIAL_MEDIA', company=self.company)
        project = Project.objects.create(name='ЖК Нур', address='А', company=self.company)
        page = MetaLeadSource(company=self.company, name='Страница', page_id='42')
        page.app_secret = page.access_token = 'x'
        page.save()

        self.jahon.lead_sources.set([instagram])
        self.assertEqual(self.routed(self.application(lead_source=instagram)).created_by, self.vera)
        self.assertNotEqual(self.routed(self.application()).created_by, self.vera)

        self.jahon.lead_sources.clear()
        self.jahon.projects.set([project])
        with_project = self.application()
        with_project.interested_projects.set([project])
        self.assertEqual(self.routed(with_project).created_by, self.vera)

        self.jahon.projects.clear()
        self.jahon.meta_sources.set([page])
        self.assertEqual(self.routed(meta_source=page).created_by, self.vera)
        self.assertNotEqual(self.routed().created_by, self.vera)

    def test_inactive_group_is_skipped(self):
        self.jahon.is_active = False
        self.jahon.save()
        self.assertNotEqual(self.routed().created_by, self.vera)

    def test_matching_group_with_nobody_on_shift_waits_and_does_not_fall_through(self):
        self.jahon.source_types = ['SOCIAL_MEDIA']
        self.jahon.save()
        Shift.objects.filter(user=self.vera).delete()
        application = self.routed(self.application(source='SOCIAL_MEDIA'))
        self.assertIsNone(application.created_by)
        self.assertEqual(self.entry(application).group, self.jahon)


class TakeInTimeTests(QueueBase):
    def setUp(self):
        super().setUp()
        self.shift(self.anna, self.bek)
        self.app = self.routed()
        self.assertEqual(self.app.created_by, self.anna)
        self.later = timezone.now() + timedelta(minutes=11)

    def test_not_started_in_time_passes_to_the_next_on_shift(self):
        old_task = self.entry(self.app).task
        self.assertEqual(pass_on_overdue(self.later), (1, 0))
        self.app.refresh_from_db()
        entry = self.entry(self.app)
        self.assertEqual((self.app.created_by, entry.assignee, entry.state), (self.bek, self.bek, State.ASSIGNED))
        self.assertEqual(entry.tried, [self.anna.pk, self.bek.pk])
        old_task.refresh_from_db()
        self.assertEqual(old_task.status, Task.TaskStatus.CANCELLED)
        self.assertEqual((entry.task.assignee, entry.task.status), (self.bek, Task.TaskStatus.NEW))
        self.assertTrue(self.app.logs.filter(action__contains='Anna не взял(а) её за 10 мин').exists())

    def test_started_task_means_taken(self):
        task = self.entry(self.app).task
        task.status = Task.TaskStatus.IN_PROGRESS
        task.save()
        # Проход планировщика отмечает взятую сразу, не дожидаясь срока
        tick()
        self.assertEqual(self.entry(self.app).state, State.TAKEN)
        self.assertEqual(pass_on_overdue(self.later), (0, 0))
        self.app.refresh_from_db()
        self.assertEqual((self.app.created_by, self.entry(self.app).state), (self.anna, State.TAKEN))

    def test_before_the_deadline_nothing_moves(self):
        self.assertEqual(pass_on_overdue(timezone.now() + timedelta(minutes=5)), (0, 0))

    def test_nobody_left_the_rop_gets_a_task_and_the_holder_keeps_it(self):
        pass_on_overdue(self.later)   # anna → bek
        self.assertEqual(pass_on_overdue(self.later + timedelta(minutes=11)), (0, 1))
        self.app.refresh_from_db()
        entry = self.entry(self.app)
        self.assertEqual((self.app.created_by, entry.state), (self.bek, State.ESCALATED))
        # В настройках никто не указан — сообщают тому, кто вправе передавать заявки компании
        untaken = Task.objects.get(auto_kind=Task.AutoKind.UNTAKEN)
        self.assertEqual((untaken.assignee, untaken.application), (self.rop, self.app))
        # Взять заявку держатель всё ещё может: его задача открыта
        self.assertEqual(entry.task.status, Task.TaskStatus.NEW)

    def test_notify_list_from_settings_overrides_the_default(self):
        DistributionSettings.objects.get(company=self.company).notify.set([self.vera])
        pass_on_overdue(self.later)
        pass_on_overdue(self.later + timedelta(minutes=11))
        self.assertEqual(list(Task.objects.filter(auto_kind=Task.AutoKind.UNTAKEN)
                              .values_list('assignee__username', flat=True)), ['vera'])

    def test_manual_transfer_stops_the_queue(self):
        from apps.crm.transfer import transfer
        transfer(self.app, self.vera, user=self.rop)
        self.assertEqual(pass_on_overdue(self.later), (0, 0))
        self.assertEqual(self.entry(self.app).state, State.MANUAL)

    def test_closed_application_leaves_the_queue(self):
        Application.objects.filter(pk=self.app.pk).update(status='CLOSED_LOST')
        self.assertEqual(pass_on_overdue(self.later), (0, 0))
        self.assertEqual(self.entry(self.app).state, State.CLOSED)

    def test_scheduler_command_runs_the_queue(self):
        Shift.objects.filter(user=self.anna).delete()
        waiting_app = self.routed()
        self.assertEqual(waiting_app.created_by, self.bek)
        self.assertEqual(tick(), (0, 0, 0))
        out = io.StringIO()
        call_command('distribute_applications', stdout=out)
        self.assertEqual(out.getvalue(), '')


class SourcesTests(QueueBase):
    def test_website_application_goes_into_the_queue(self):
        self.shift(self.bek)
        key = PartnerAPIKey(name='Сайт', allowed_scopes=['CREATE_APPLICATION'])
        key.set_key('dist-key')
        key.save()
        key.companies.add(self.company)
        response = APIClient().post('/api/public/applications/', {
            'full_name': 'Aziz', 'phone_number': '+998901234567', 'source': 'INTERNET',
        }, format='json', secure=True, headers={'X-API-Key': 'dist-key'})
        self.assertEqual(response.status_code, 201, getattr(response, 'data', response))
        self.assertEqual(Application.objects.get().created_by, self.bek)


class ApiTests(QueueBase):
    groups_url = '/api/distribution/groups/'

    def api(self, user):
        client = APIClient()
        client.force_authenticate(user)
        return client

    def test_manager_cannot_change_settings(self):
        api = self.api(self.anna)
        self.assertEqual(api.get(self.groups_url).status_code, 403)
        self.assertEqual(api.patch('/api/distribution/settings/', {'take_minutes': 5}, format='json').status_code, 403)

    def test_rop_edits_settings_and_groups_of_own_company_only(self):
        api = self.api(self.rop)
        response = api.patch('/api/distribution/settings/', {'take_minutes': 20, 'notify': [self.rop.pk]}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['notify_data'][0]['name'], 'Rop')

        created = api.post(self.groups_url, {
            'name': 'Jahon', 'participants': [self.vera.pk], 'source_types': ['SOCIAL_MEDIA'],
            'campaign_keywords': ' jahon ,, бозор ',
        }, format='json')
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['campaign_keywords'], 'jahon, бозор')
        self.assertEqual(created.data['order'], 2)
        self.assertTrue(created.data['has_conditions'])

        names = [row['name'] for row in api.get(self.groups_url).data]
        self.assertEqual(names, ['Все заявки', 'Jahon'])
        reordered = api.post(f'{self.groups_url}reorder/', {'ids': [created.data['id'], self.group.pk]}, format='json')
        self.assertEqual([row['name'] for row in reordered.data], ['Jahon', 'Все заявки'])

        foreign = self.api(self.foreign_rop)
        self.assertEqual(foreign.get(self.groups_url).data, [])
        self.assertEqual(foreign.patch(f'{self.groups_url}{self.group.pk}/', {'name': 'x'}, format='json').status_code, 404)

    def test_participants_must_be_employees_of_the_company(self):
        response = self.api(self.rop).patch(
            f'{self.groups_url}{self.group.pk}/', {'participants': [self.foreign_rop.pk]}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('participants', response.data)

    def test_employees_come_with_roles_and_shift(self):
        self.shift(self.anna)
        rows = {row['name']: row for row in self.api(self.rop).get(f'{self.groups_url}employees/').data}
        self.assertNotIn('Foreign', rows)
        self.assertEqual(rows['Anna']['roles'], [{'id': self.manager_role.pk, 'name': self.manager_role.name}])
        self.assertTrue(rows['Anna']['on_shift'])
        self.assertFalse(rows['Bek']['on_shift'])
        # Выключенная роль не предлагается: «все с этой ролью» уже никого не значит
        Role.objects.filter(pk=self.manager_role.pk).update(is_active=False)
        rows = {row['name']: row for row in self.api(self.rop).get(f'{self.groups_url}employees/').data}
        self.assertEqual(rows['Anna']['roles'], [])

    def test_group_shows_its_queue(self):
        self.routed()
        row = self.api(self.rop).get(self.groups_url).data[0]
        self.assertEqual(row['queue'], {'waiting': 1, 'assigned': 0, 'escalated': 0})
        self.assertEqual([person['on_shift'] for person in row['participants_data']], [False, False, False])

    def test_shift_button(self):
        url = '/api/distribution/me/'
        self.assertEqual(self.api(self.rop).get(url).data, {'participant': False, 'on_shift': False})
        self.assertEqual(self.api(self.rop).post(url, {'on_shift': True}, format='json').status_code, 400)

        waiting = self.routed()
        api = self.api(self.bek)
        self.assertEqual(api.get(url).data, {'participant': True, 'on_shift': False})
        self.assertEqual(api.post(url, {'on_shift': True}, format='json').data, {'participant': True, 'on_shift': True})
        waiting.refresh_from_db()
        self.assertEqual(waiting.created_by, self.bek)
        self.assertEqual(api.post(url, {'on_shift': False}, format='json').data['on_shift'], False)
        self.assertEqual(api.post(url, {'on_shift': 'yes'}, format='json').status_code, 400)


class CopyMetaAssigneesMigrationTests(TransactionTestCase):
    """Списки менеджеров у страниц Meta переезжают в группу компании до удаления поля."""

    before = [('distribution', '0001_initial'), ('meta_leads', '0001_initial')]
    after = [('distribution', '0002_copy_meta_assignees')]

    def test_assignees_become_participants_of_one_company_group(self):
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate(self.before)
            old = MigrationExecutor(connection).loader.project_state(self.before).apps
            company = old.get_model('permissions', 'Company').objects.create(name='Мигр', code='MIGR')
            user_model = old.get_model(*settings.AUTH_USER_MODEL.split('.'))
            anna, bek = (user_model.objects.create(username=name) for name in ('m_anna', 'm_bek'))
            source_model = old.get_model('meta_leads', 'MetaLeadSource')
            for page, people in (('1', [anna]), ('2', [anna, bek])):
                source = source_model.objects.create(company=company, name=page, page_id=page,
                                                     app_secret_encrypted='x', access_token_encrypted='x')
                source.assignees.set(people)

            executor = MigrationExecutor(connection)
            executor.migrate(self.after)
            new = executor.loader.project_state(self.after).apps
            groups = new.get_model('distribution', 'DistributionGroup').objects.filter(company_id=company.pk)
            self.assertEqual([group.name for group in groups], ['Все заявки'])
            self.assertEqual(sorted(groups.get().participants.values_list('username', flat=True)), ['m_anna', 'm_bek'])
        finally:
            executor = MigrationExecutor(connection)
            executor.loader.build_graph()
            executor.migrate(leaves)
