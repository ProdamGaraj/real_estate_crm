"""
История объекта: лента `…/properties/<id>/logs/`, порциями по 50 с курсором.

Раньше `PropertyLog` писался (освобождение объекта, загрузка цен), но ни один
экран его не показывал: по объекту «Г-1,227» не было видно, что его сняли с
брони автоматически по сроку.
"""

from datetime import datetime, timezone as dt_timezone
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.common import local_stamp
from apps.realty.models import Building, BuildingType, Project, Property, PropertyLog
from permissions.models import Company

User = get_user_model()


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
class PropertyLogFeedTests(TestCase):
    def setUp(self):
        user = User.objects.create_user('admin', password='pass-for-tests')
        user.profile.is_system_admin = True
        user.profile.save()
        self.user = User.objects.get(pk=user.pk)
        company = Company.objects.create(name='К', code='K')
        project = Project.objects.create(name='ЖК', address='А', company=company, price_currency='USD')
        self.building = Building.objects.create(project=project, name='26', floors_count=3)
        self.unit = Property.objects.create(building=self.building, property_type='PARKING',
                                            unit_number='Г-1,227', floor=1, area=Decimal('18.00'),
                                            price=Decimal('34709.01'),
                                            status=Property.PropertyStatus.SELECTION)
        self.api = APIClient()
        self.api.force_authenticate(self.user)

    def url(self):
        return (f'/api/projects/{self.building.project_id}/buildings/{self.building.id}'
                f'/properties/{self.unit.id}/logs/')

    def add_logs(self, count, prefix='Событие'):
        return [PropertyLog.objects.create(property=self.unit, user=self.user, action=f'{prefix} {i}')
                for i in range(count)]

    def test_newest_first_with_user_name(self):
        self.add_logs(2)
        PropertyLog.objects.create(property=self.unit, user=self.user,
                                   action='Бронь снята автоматически')

        response = self.api.get(self.url())

        self.assertEqual(response.status_code, 200, response.data)
        actions = [entry['action'] for entry in response.data['results']]
        self.assertEqual(actions, ['Бронь снята автоматически', 'Событие 1', 'Событие 0'])
        self.assertIn('user', response.data['results'][0])

    def test_history_loads_in_pages_by_cursor(self):
        self.add_logs(55)

        first = self.api.get(self.url())
        self.assertEqual(len(first.data['results']), 50)
        self.assertIsNotNone(first.data['next'])

        second = self.api.get(first.data['next'])
        self.assertEqual(len(second.data['results']), 5)
        self.assertIsNone(second.data['next'])

        seen = [e['id'] for e in first.data['results']] + [e['id'] for e in second.data['results']]
        self.assertEqual(len(set(seen)), 55)

    def test_no_events_returns_empty_page(self):
        response = self.api.get(self.url())

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['results'], [])
        self.assertIsNone(response.data['next'])

    def test_wrong_project_in_path_is_not_found(self):
        other = Project.objects.create(name='Другой', address='Б', company=self.building.project.company,
                                       price_currency='USD')
        response = self.api.get(f'/api/projects/{other.id}/buildings/{self.building.id}'
                                f'/properties/{self.unit.id}/logs/')

        self.assertEqual(response.status_code, 404)

    def test_logs_are_not_in_property_card(self):
        self.add_logs(1)

        response = self.api.get(f'/api/projects/{self.building.project_id}/buildings/{self.building.id}'
                                f'/properties/{self.unit.id}/')

        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn('logs', response.data)

    # ------------------------------------------------------- кто видит и что видно

    def test_automatic_event_has_no_author(self):
        """Снятие брони по сроку делает планировщик: автора нет, лента не падает."""
        PropertyLog.objects.create(property=self.unit, user=None, action='Бронь снята автоматически')

        response = self.api.get(self.url())

        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data['results'][0]['user'])

    def test_employee_without_permission_does_not_see_history(self):
        self.add_logs(1)
        stranger = User.objects.create_user('stranger', password='pass-for-tests')
        stranger.profile.company = Company.objects.create(name='Чужая', code='X')
        stranger.profile.save()
        api = APIClient()
        api.force_authenticate(User.objects.get(pk=stranger.pk))

        self.assertIn(api.get(self.url()).status_code, (403, 404))
        self.assertEqual(APIClient().get(self.url()).status_code, 401)

    def card_url(self):
        return self.url().removesuffix('logs/')

    def test_manual_reserve_and_comment_get_into_history(self):
        """Резерв ставят без брони и сделки: кроме истории объекта, его следа нет нигде."""
        self.assertEqual(self.api.patch(self.card_url(), {'status': 'RESERVE'}, format='json').status_code, 200)
        self.assertEqual(self.api.patch(self.card_url(), {'description': 'Ждёт директора'}, format='json').status_code, 200)

        rows = self.api.get(self.url()).data['results']
        self.assertEqual(len(rows), 2)
        self.assertIn('Ждёт директора', rows[0]['action'])
        self.assertIn('«Подбор» → «Резерв»', rows[1]['action'])
        self.assertEqual(rows[1]['user'], 'admin')

    def test_saving_without_changes_writes_nothing(self):
        self.api.patch(self.card_url(), {'status': 'SELECTION', 'description': ''}, format='json')

        self.assertEqual(self.api.get(self.url()).data['results'], [])

    # ------------------------------------------------------- журнал дома и время

    def test_building_type_can_be_set_and_removed(self):
        """Снятие типа дома роняло сохранение, а назначение писало в журнал словарь."""
        kind = BuildingType.objects.create(name='Монолит')
        url = f'/api/projects/{self.building.project_id}/buildings/{self.building.id}/'

        for value in (kind.id, None):
            response = self.api.patch(url, {'building_type_id': value}, format='json')
            self.assertEqual(response.status_code, 200, response.data)

        actions = list(self.building.logs.order_by('id').values_list('action', flat=True))
        self.assertEqual(len(actions), 2)
        self.assertIn("с 'пусто' на 'Монолит'", actions[0])
        self.assertIn("с 'Монолит' на 'пусто'", actions[1])
        self.assertNotIn('updated_by', ' '.join(actions))

    def test_log_time_is_local(self):
        """20.12.2026 10:33 UTC — это 15:33 по Ташкенту, в журнале должно быть второе."""
        moment = datetime(2026, 12, 20, 10, 33, tzinfo=dt_timezone.utc)

        self.assertEqual(local_stamp(moment), '20.12.2026 15:33')
        self.assertEqual(local_stamp(None), '')
