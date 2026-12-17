"""
Источники обращений: тип → источник → кампания, определение по меткам.

Закреплено то, на чём держится отчёт по рекламе:

1. источник определяется по метке в любом регистре, а тип следует за ним;
2. незнакомая метка не теряется и после привязки разбирает принятые заявки;
3. выбранное вручную и чужое не перезаписывается;
4. значения из ссылок не превращаются в формулы Excel;
5. справочник разделён между компаниями.
"""

import io

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from openpyxl import load_workbook
from rest_framework.test import APIClient

from apps.crm.attribution import clean_label, extract_utm, match_lead_source
from apps.crm.leads import register_lead
from apps.crm.models import Application, Client, LeadSource, LeadSourceTag
from permissions.models import Company, PartnerAPIKey, Permission, Role, UserProfile

User = get_user_model()
LOCAL_CACHE = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}


class LabelTests(TestCase):
    def test_labels_are_cleaned(self):
        for raw, expected in (
            ('  Autumn   sale ', 'Autumn sale'), ('=HYPERLINK("x")', 'HYPERLINK("x")'),
            ('+-@=cmd', 'cmd'), ('{{campaign.name}}', ''), ('{campaignid}', ''),
            ('__CAMPAIGN_NAME__', ''), ('a\x00b\n', 'a b'), ('я' * 300, 'я' * 255),
            (None, ''), (['x'], ''), (2026, '2026'),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(clean_label(raw), expected)

    def test_utm_is_taken_from_page_address(self):
        utm = extract_utm(page_url='https://site.uz/?utm_source=ig&utm_campaign=%D0%9E%D1%81%D0%B5%D0%BD%D1%8C&x=1')
        self.assertEqual((utm['utm_source'], utm['utm_campaign'], utm['utm_term']), ('ig', 'Осень', ''))

    def test_explicit_label_wins_over_address(self):
        utm = extract_utm({'utm_source': 'google'}, 'https://site.uz/?utm_source=ig&utm_medium=cpc')
        self.assertEqual((utm['utm_source'], utm['utm_medium']), ('google', 'cpc'))

    def test_broken_address_is_not_an_error(self):
        self.assertEqual(extract_utm(page_url='http://[bad')['utm_source'], '')


@override_settings(CACHES=LOCAL_CACHE)
class SourcesBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('init_permissions', stdout=io.StringIO())
        cls.company = Company.objects.create(name='Первая', code='ONE')
        cls.other = Company.objects.create(name='Вторая', code='TWO')
        role = Role.objects.create(name='Настройщик', code='SRC_ADMIN', scope='COMPANY')
        role.permissions.set(Permission.objects.filter(
            resource__in=['APPLICATION', 'CLIENT', 'APPLICATION_STATUS', 'REPORT', 'DASHBOARD'], scope='COMPANY'))
        cls.boss = cls.make_user('boss', cls.company, role)
        cls.foreign = cls.make_user('foreign', cls.other, role)
        cls.manager = cls.make_user('anna', cls.company, Role.objects.get(code='MANAGER'))
        cls.instagram = LeadSource.objects.get(name='Instagram')
        cls.google = LeadSource.objects.get(name='Google')

    @staticmethod
    def make_user(username, company, role):
        user = User.objects.create_user(username, password='x')
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.company = company
        profile.is_active = True
        profile.save()
        profile.roles.set([role])
        return User.objects.get(pk=user.pk)

    def api(self, user=None):
        client = APIClient()
        client.force_authenticate(user or self.boss)
        return client

    def lead(self, phone='+998901112233', company=None, **extra):
        return register_lead(company=company or self.company, phone_number=phone, source='INTERNET',
                             via='из теста', **extra).application


class AttributionTests(SourcesBase):
    def test_default_labels_are_recognised(self):
        for label, name in (('ig', 'Instagram'), ('Instagram', 'Instagram'), ('FB', 'Facebook'),
                            (' tiktok ', 'TikTok'), ('yandex', 'Яндекс'), ('olx', 'OLX')):
            with self.subTest(label=label):
                self.assertEqual(match_lead_source(self.company, label).name, name)
        self.assertIsNone(match_lead_source(self.company, '', None, 'unknown'))

    def test_source_sets_type_and_campaign(self):
        application = self.lead(utm={'utm_source': 'IG', 'utm_medium': 'cpc', 'utm_campaign': 'Osen'})
        self.assertEqual((application.source, application.lead_source), ('SOCIAL_MEDIA', self.instagram))
        self.assertEqual(application.precise_source.name, 'Osen')
        self.assertEqual((application.utm_source, application.utm_medium), ('IG', 'cpc'))
        self.assertIn('Источник: Instagram, кампания «Osen».', application.logs.get().action)

    def test_unknown_label_keeps_type_and_raw_value(self):
        application = self.lead(utm={'utm_source': 'uybor'})
        self.assertEqual((application.source, application.lead_source, application.utm_source),
                         ('INTERNET', None, 'uybor'))

    def test_hidden_field_wins_over_platform(self):
        self.assertEqual(self.lead(utm={'utm_source': 'google'}, platform='ig').lead_source, self.google)
        self.assertEqual(self.lead('+998901112234', utm={'utm_source': 'x'}, platform='ig').lead_source,
                         self.instagram)

    def test_second_touch_does_not_replace_the_first(self):
        first = self.lead(utm={'utm_source': 'ig', 'utm_campaign': 'A'})
        second = self.lead(utm={'utm_source': 'fb', 'utm_campaign': 'B'})
        self.assertEqual(first, second)
        second.refresh_from_db()
        self.assertEqual((second.lead_source, second.precise_source.name), (self.instagram, 'A'))
        self.assertIn('Facebook, кампания «B»', second.logs.order_by('-id').first().action)

    def test_own_label_is_stronger_than_shared(self):
        own = LeadSource.objects.create(company=self.company, name='Инста ЖК', source_type='SOCIAL_MEDIA')
        LeadSourceTag.objects.create(company=self.company, lead_source=own, value='IG')
        self.assertEqual(match_lead_source(self.company, 'ig'), own)
        self.assertEqual(match_lead_source(self.other, 'ig'), self.instagram)

    def test_disabled_source_is_not_assigned(self):
        LeadSource.objects.filter(pk=self.instagram.pk).update(is_active=False)
        self.assertIsNone(self.lead(utm={'utm_source': 'ig'}).lead_source)


class PublicApiTests(SourcesBase):
    def setUp(self):
        key = PartnerAPIKey(name='Сайт', allowed_scopes=['CREATE_APPLICATION'])
        key.set_key('key')
        key.save()
        key.companies.add(self.company)

    def send(self, **body):
        return APIClient().post('/api/public/applications/', {'phone_number': '+998901112233', **body},
                                format='json', secure=True, headers={'X-API-Key': 'key'})

    def test_site_passes_page_address(self):
        response = self.send(page_url='https://site.uz/kvartiry?utm_source=google&utm_medium=cpc&utm_campaign=brand')
        self.assertEqual(response.status_code, 201, response.data)
        application = Application.objects.get()
        self.assertEqual((application.lead_source, application.source, application.utm_medium),
                         (self.google, 'INTERNET', 'cpc'))

    def test_site_passes_labels(self):
        self.assertEqual(self.send(source='INTERNET', utm_source='instagram', utm_term=None).status_code, 201)
        self.assertEqual(Application.objects.get().lead_source, self.instagram)

    def test_old_requests_work_as_before(self):
        self.assertEqual(self.send(source='SOCIAL_MEDIA').status_code, 201)
        application = Application.objects.get()
        self.assertEqual((application.source, application.lead_source, application.precise_source),
                         ('SOCIAL_MEDIA', None, None))

    def test_bad_labels_do_not_lose_the_application(self):
        self.assertEqual(self.send(utm_source='x' * 5000, page_url='не адрес').status_code, 201)
        self.assertEqual(len(Application.objects.get().utm_source), 255)


class ReferenceApiTests(SourcesBase):
    def test_unknown_label_is_listed_and_bound(self):
        mine = self.lead(utm={'utm_source': 'Uybor'})
        self.lead('+998901112234', utm={'utm_source': 'uybor'})
        foreign = self.lead('+998901112235', company=self.other, utm={'utm_source': 'uybor'})
        rows = self.api().get('/api/lead-sources/unknown-labels/').data
        self.assertEqual([(row['value'], row['count']) for row in rows], [('uybor', 2)])

        created = self.api().post('/api/lead-sources/', {'name': 'Uybor', 'source_type': 'INTERNET'}, format='json')
        self.assertEqual(created.status_code, 201, created.data)
        response = self.api().post(
            '/api/lead-source-tags/', {'lead_source': created.data['id'], 'value': 'UYBOR'}, format='json')
        self.assertEqual((response.status_code, response.data['applied']), (201, 2))
        mine.refresh_from_db()
        foreign.refresh_from_db()
        self.assertEqual(mine.lead_source.name, 'Uybor')
        self.assertIsNone(foreign.lead_source)
        self.assertEqual(self.api().get('/api/lead-sources/unknown-labels/').data, [])

    def test_manual_choice_is_not_overwritten(self):
        application = self.lead(utm={'utm_source': 'uybor'})
        Application.objects.filter(pk=application.pk).update(lead_source=self.google)
        response = self.api().post('/api/lead-sources/', {
            'name': 'Uybor', 'source_type': 'OFFICE', 'tag_values': ['uybor', ' UYBOR ', '']}, format='json')
        self.assertEqual([tag['value'] for tag in response.data['tags']], ['uybor'])
        application.refresh_from_db()
        self.assertEqual((application.lead_source, application.source), (self.google, 'INTERNET'))

    def test_company_label_for_shared_source_stays_private(self):
        response = self.api().post(
            '/api/lead-source-tags/', {'lead_source': self.instagram.pk, 'value': 'insta_uz'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertFalse(response.data['is_shared'])

        def labels(user):
            rows = self.api(user).get('/api/lead-sources/').data
            return [tag['value'] for row in rows if row['name'] == 'Instagram' for tag in row['tags']]

        self.assertIn('insta_uz', labels(self.boss))
        self.assertNotIn('insta_uz', labels(self.foreign))
        url = f"/api/lead-source-tags/{response.data['id']}/"
        self.assertEqual(self.api(self.foreign).delete(url).status_code, 404)
        self.assertEqual(self.api().delete(url).status_code, 204)

    def test_duplicate_label_is_explained(self):
        body = {'lead_source': self.instagram.pk, 'value': 'promo'}
        self.assertEqual(self.api().post('/api/lead-source-tags/', body, format='json').status_code, 201)
        response = self.api().post(
            '/api/lead-source-tags/', {**body, 'lead_source': self.google.pk}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('Instagram', str(response.data['value']))

    def test_shared_records_are_protected(self):
        url = f'/api/lead-sources/{self.instagram.pk}/'
        self.assertEqual(self.api().patch(url, {'name': 'X'}, format='json').status_code, 403)
        self.assertEqual(self.api().delete(url).status_code, 403)
        shared = LeadSourceTag.objects.get(value='ig')
        self.assertEqual(self.api().delete(f'/api/lead-source-tags/{shared.pk}/').status_code, 403)

    def test_foreign_source_is_out_of_reach(self):
        source = LeadSource.objects.create(company=self.other, name='Чужой', source_type='INTERNET')
        self.assertEqual(self.api().get(f'/api/lead-sources/{source.pk}/').status_code, 404)
        self.assertEqual(self.api().post(
            '/api/lead-source-tags/', {'lead_source': source.pk, 'value': 'z'}, format='json').status_code, 400)
        application = self.lead()
        self.assertEqual(self.api().patch(
            f'/api/applications/{application.pk}/', {'lead_source': source.pk}, format='json').status_code, 400)

    def test_used_source_is_disabled_not_deleted(self):
        source = LeadSource.objects.create(company=self.company, name='Uybor', source_type='INTERNET')
        Application.objects.filter(pk=self.lead().pk).update(lead_source=source)
        url = f'/api/lead-sources/{source.pk}/'
        self.assertEqual(self.api().delete(url).status_code, 400)
        self.assertEqual(self.api().patch(url, {'is_active': False}, format='json').status_code, 200)
        names = [row['name'] for row in self.api().get('/api/lead-sources/', {'is_active': 'true'}).data]
        self.assertNotIn('Uybor', names)

    def test_manager_reads_but_does_not_edit(self):
        api = self.api(self.manager)
        self.assertEqual(api.get('/api/lead-sources/').status_code, 200)
        self.assertEqual(api.post('/api/lead-sources/', {'name': 'X', 'source_type': 'CALL'}, format='json').status_code, 403)
        self.assertEqual(api.post(
            '/api/lead-source-tags/', {'lead_source': self.google.pk, 'value': 'z'}, format='json').status_code, 403)
        self.assertEqual(api.get('/api/lead-sources/unknown-labels/').status_code, 403)
        self.assertEqual(APIClient().get('/api/lead-sources/').status_code, 401)


class ApplicationApiTests(SourcesBase):
    def test_manager_picks_source_and_type_follows(self):
        client = Client.objects.create(full_name='Клиент', company=self.company)
        response = self.api().post('/api/applications/', {
            'client_id': client.pk, 'source': 'OFFICE', 'lead_source': self.instagram.pk}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual((response.data['source'], response.data['lead_source_name']), ('SOCIAL_MEDIA', 'Instagram'))

        url = f"/api/applications/{response.data['id']}/"
        self.api().patch(url, {'lead_source': self.google.pk}, format='json')
        application = Application.objects.get()
        self.assertEqual(application.source, 'INTERNET')
        self.assertIn("'Источник' изменено с 'Instagram' на 'Google'", application.logs.first().action)

        # Смена одного типа снимает источник другого типа
        self.api().patch(url, {'source': 'CALL'}, format='json')
        application.refresh_from_db()
        self.assertEqual((application.source, application.lead_source), ('CALL', None))

    def test_labels_cannot_be_rewritten(self):
        application = self.lead(utm={'utm_source': 'ig'})
        self.api().patch(f'/api/applications/{application.pk}/', {'utm_source': 'google'}, format='json')
        application.refresh_from_db()
        self.assertEqual(application.utm_source, 'ig')

    def test_other_edits_keep_the_source(self):
        application = self.lead(utm={'utm_source': 'ig'})
        LeadSource.objects.filter(pk=self.instagram.pk).update(is_active=False)
        Application.objects.filter(pk=application.pk).update(lead_source=self.instagram)
        response = self.api().patch(
            f'/api/applications/{application.pk}/',
            {'status': 'IN_PROGRESS', 'lead_source': self.instagram.pk}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['lead_source_name'], 'Instagram')

    def test_filters(self):
        self.lead(utm={'utm_source': 'ig', 'utm_campaign': 'Osen 2026'})
        self.lead('+998901112234', utm={'utm_source': 'google', 'utm_campaign': 'brand'})
        for params, expected in (({'lead_source': self.instagram.pk}, ['Instagram']),
                                 ({'campaign': 'bran'}, ['Google']), ({'campaign': 'нет'}, [])):
            with self.subTest(params=params):
                rows = self.api().get('/api/applications/', params).data
                self.assertEqual([row['lead_source_name'] for row in rows], expected)


class ReportTests(SourcesBase):
    def setUp(self):
        for number, (label, campaign, status) in enumerate((
            ('ig', 'A', 'NEW'), ('ig', 'A', 'JUNK'), ('fb', 'A', 'CLOSED_WON'), ('', '', 'NEW'),
        )):
            application = self.lead(f'+99890111220{number}', utm={'utm_source': label, 'utm_campaign': campaign})
            Application.objects.filter(pk=application.pk).update(status=status)

    def summary(self, group_by):
        return self.api().get('/api/applications/summary/', {'group_by': group_by}).data['summary']

    def test_by_source_with_outcomes(self):
        rows = {row['Lead Source']: row for row in self.summary('lead_source')}
        self.assertEqual(list(self.summary('lead_source')[0])[0], 'Lead Source')
        self.assertEqual((rows['Instagram']['Total Applications'], rows['Instagram']['Junk']), (2, 1))
        self.assertEqual((rows['Facebook']['Won'], rows['N/A']['Source']), (1, 'INTERNET'))

    def test_campaign_is_split_by_platform(self):
        rows = {(row['Campaign'], row['Lead Source']): row['Total Applications'] for row in self.summary('campaign')}
        self.assertEqual(rows, {('A', 'Instagram'): 2, ('A', 'Facebook'): 1, ('N/A', 'N/A'): 1})

    def test_type_report_is_intact(self):
        rows = {row['Source']: row['Total Applications'] for row in self.summary('source')}
        self.assertEqual(rows, {'SOCIAL_MEDIA': 3, 'INTERNET': 1})

    def test_export(self):
        response = self.api().get('/api/applications/summary/', {'group_by': 'campaign', 'export': 'excel'})
        header = [cell.value for cell in load_workbook(io.BytesIO(response.content)).active[1]]
        self.assertEqual(header, ['Campaign', 'Lead Source', 'Total Applications', 'Junk', 'Rejected', 'Won'])

    def test_dashboard_names_the_source(self):
        charts = self.api().get('/api/dashboard/analytics/').data['charts']
        self.assertEqual({row['lead_source_name']: row['count'] for row in charts['applicationSources']},
                         {'Instagram': 2, 'Facebook': 1, None: 1})
