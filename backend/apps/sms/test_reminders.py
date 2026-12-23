"""
Напоминания о платежах: кому, когда, с каким текстом — и чтобы никому дважды.

Провайдер поддельный (см. ``tests.FakeProviders``), настоящие SMS не уходят.
"""

import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock

import openpyxl
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import IntegrityError
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.feed import client_feed
from apps.crm.models import Client, ClientPhoneNumber
from apps.deals.models import Booking, Deal
from apps.finances.models import BeneficiaryAccount, Payment
from apps.realty.models import Building, Project, Property
from apps.sms.models import PaymentReminderSettings, SmsMessage
from apps.sms.reminders import MAX_ATTEMPTS, due_reminders, preview, send_due
from apps.sms.services import send_sms
from permissions.models import Permission

from .tests import HTTP, FakeProviders, SmsTestCase, body

TODAY = date(2027, 1, 12)


def at(day=TODAY, hour=12):
    return timezone.make_aware(datetime(day.year, day.month, day.day, hour))


class ReminderTestCase(SmsTestCase):
    def setUp(self):
        super().setUp()
        self.account = BeneficiaryAccount.objects.create(name='Счёт', company=self.company)
        project = Project.objects.create(name='Navruz', address='А', company=self.company)
        self.building = Building.objects.create(project=project, name='A', floors_count=9)
        self.rules = PaymentReminderSettings.objects.create(
            company=self.company, is_enabled=True,
            text_before="{date} kuni {contract}-shartnoma bo'yicha {amount}, {days} kun qoldi. {company}",
            text_overdue='Долг {amount} по договору {contract}, дней: {days}',
        )
        self.eskiz = self.gateway()
        self.number = 0

    def deal(self, status=Deal.DealStatus.IN_PROGRESS, phones=('+998901112233',), contract='auto', company=None):
        self.number += 1
        company = company or self.company
        client = Client.objects.create(full_name=f'Клиент {self.number}', company=company)
        for index, phone in enumerate(phones):
            ClientPhoneNumber.objects.create(client=client, phone_number=phone, is_primary=index == 0)
        unit = Property.objects.create(
            building=self.building, property_type='APARTMENT', unit_number=str(self.number), floor=1,
            area=Decimal('50'), price=Decimal('100000'))
        return Deal.objects.create(
            company=company, client=client, property=unit, status=status, currency='UZS',
            initial_price=unit.price, initial_price_per_sqm=Decimal('1'), contract_price=unit.price,
            contract_number=f'D-{self.number}' if contract == 'auto' else contract)

    def payment(self, deal, days, amount='1500000', status=Payment.PaymentStatus.PENDING, **fields):
        """``days`` — через сколько дней срок; отрицательное — просрочка."""
        return Payment.objects.create(
            company=deal.company, deal=deal, client=deal.client, amount=Decimal(amount), currency='UZS',
            method='CASH', beneficiary_account=self.account, due_date=TODAY + timedelta(days=days),
            status=status, **fields)

    def run_at(self, moment, fake=None):
        """Проход планировщика в указанное время."""
        fake = fake or FakeProviders()
        with mock.patch(HTTP, fake), mock.patch('django.utils.timezone.now', return_value=moment):
            result = send_due()
        return result, [call['form'] for call in fake.to('/message/sms/send')]

    def keys(self, rules=None):
        return sorted((row.deal.pk, row.key.split(':')[0], row.days) for row in due_reminders(rules or self.rules, TODAY))


class WhoAndWhenTests(ReminderTestCase):
    def test_before_exactly_on_the_chosen_days(self):
        deals = {days: self.deal() for days in (0, 1, 2, 9, 10, 11)}
        for days, deal in deals.items():
            self.payment(deal, days)
        self.assertEqual(self.keys(), sorted([(deals[1].pk, 'before', 1), (deals[10].pk, 'before', 10)]))

    def test_overdue_starts_on_the_third_day(self):
        deals = {days: self.deal() for days in (-1, -2, -3, -40)}
        for days, deal in deals.items():
            self.payment(deal, days)
        self.assertEqual(self.keys(), sorted([(deals[-3].pk, 'overdue', 3), (deals[-40].pk, 'overdue', 40)]))
        self.rules.overdue_limit_days = 30
        self.assertEqual(self.keys(), [(deals[-3].pk, 'overdue', 3)])

    def test_stages_can_be_switched_off(self):
        self.payment(self.deal(), 10)
        self.payment(self.deal(), -5)
        self.rules.days_before = []
        self.assertEqual([key[1] for key in self.keys()], ['overdue'])
        self.rules.days_before, self.rules.overdue_every_days = [10], 0
        self.assertEqual([key[1] for key in self.keys()], ['before'])

    def test_no_money_expected_no_reminder(self):
        for status in (Deal.DealStatus.CANCELLED, Deal.DealStatus.TERMINATED):
            self.payment(self.deal(status), 10)
        paid = self.deal(Deal.DealStatus.CLOSED_WON)
        self.payment(paid, 10, status=Payment.PaymentStatus.PAID)
        self.payment(paid, -5, status=Payment.PaymentStatus.CANCELLED)
        # Взнос за бронь — без сделки
        source = self.deal()
        booking = Booking.objects.create(company=self.company, client=source.client, property=source.property,
                                         duration_days=3)
        Payment.objects.create(company=self.company, booking=booking, client=source.client, amount=5, currency='UZS',
                               method='CASH', beneficiary_account=self.account, due_date=TODAY - timedelta(days=5))
        self.assertEqual(self.keys(), [])

    def test_other_company_is_not_touched(self):
        self.payment(self.deal(company=self.other_company), 10)
        self.assertEqual(self.keys(), [])

    def test_one_sms_per_contract(self):
        deal = self.deal()
        self.payment(deal, -40, '1000000')
        self.payment(deal, -10, '2500000.50', status=Payment.PaymentStatus.OVERDUE)
        self.payment(deal, 10, '1000')
        self.payment(deal, 10, '500')
        overdue, before = sorted(due_reminders(self.rules, TODAY), key=lambda row: row.kind, reverse=True)
        self.assertEqual(overdue.text, f'Долг 3 500 000.50 сум по договору {deal.contract_number}, дней: 40')
        self.assertEqual(before.text, f"22.01.2027 kuni {deal.contract_number}-shartnoma bo'yicha 1 500 so'm, "
                                      "10 kun qoldi. Альфа")

    def test_phone_falls_back_to_any_uzbek_number(self):
        self.payment(self.deal(phones=('+79161234567', '901234567')), 10)
        self.payment(self.deal(phones=()), 10)
        self.payment(self.deal(contract=None), 10)
        rows = sorted(due_reminders(self.rules, TODAY), key=lambda row: row.deal.pk)
        self.assertEqual([(row.phone, row.skip) for row in rows],
                         [('+998901234567', ''), ('', 'NO_PHONE'), ('+998901112233', 'NO_CONTRACT')])


class SendingTests(ReminderTestCase):
    def test_sent_once(self):
        deal = self.deal()
        self.payment(deal, 10)
        result, forms = self.run_at(at())
        self.assertEqual(result, (1, 0))
        self.assertEqual(forms[0]['mobile_phone'], '998901112233')
        message = SmsMessage.objects.get()
        self.assertEqual((message.purpose, message.deal, message.client, message.created_by),
                         ('PAYMENT_REMINDER', deal, deal.client, None))
        for moment in (at(hour=13), at(TODAY + timedelta(days=1))):
            self.assertEqual(self.run_at(moment)[0], (0, 0))
        # Срок перенесли — это уже другое напоминание
        Payment.objects.update(due_date=TODAY + timedelta(days=11))
        self.assertEqual(self.run_at(at(TODAY + timedelta(days=1)))[0], (1, 0))

    def test_overdue_repeats_every_third_day_until_paid(self):
        payment = self.payment(self.deal(), 0)
        sent_on = [day for day in range(12) if self.run_at(at(TODAY + timedelta(days=day)))[0] == (1, 0)]
        self.assertEqual(sent_on, [3, 6, 9])
        payment.status = Payment.PaymentStatus.PAID
        payment.save()
        self.assertEqual(self.run_at(at(TODAY + timedelta(days=12)))[0], (0, 0))

    def test_only_in_working_hours_when_enabled_and_connected(self):
        self.payment(self.deal(), 10)
        for hour in (3, 9, 19, 23):
            self.assertEqual(self.run_at(at(hour=hour))[0], (0, 0), hour)
        self.rules.is_enabled = False
        self.rules.save()
        self.assertEqual(self.run_at(at())[0], (0, 0))
        self.rules.is_enabled = True
        self.rules.save()
        self.eskiz.is_active = False
        self.eskiz.save()
        self.assertEqual(self.run_at(at())[0], (0, 0))
        # Без провайдера журнал не засоряется отказами
        self.assertFalse(SmsMessage.objects.exists())

    def test_refusal_is_retried_after_an_hour_but_not_forever(self):
        self.payment(self.deal(), 10)
        refuse = {'/message/sms/send': (400, body({'message': 'Нет средств'}))}
        self.assertEqual(self.run_at(at(hour=10), FakeProviders(**refuse))[0], (0, 1))
        self.assertEqual(self.run_at(at(hour=10) + timedelta(minutes=5), FakeProviders(**refuse))[0], (0, 0))
        for hour in range(11, 19):
            self.run_at(at(hour=hour), FakeProviders(**refuse))
        self.assertEqual(SmsMessage.objects.count(), MAX_ATTEMPTS)
        self.assertEqual(list(SmsMessage.objects.order_by('id').values_list('attempt', flat=True)), [1, 2, 3, 4, 5])

    def test_retry_succeeds(self):
        self.payment(self.deal(), 10)
        self.run_at(at(hour=10), FakeProviders(**{'/message/sms/send': (500, b'')}))
        self.assertEqual(self.run_at(at(hour=11))[0], (1, 0))
        self.assertEqual(self.run_at(at(hour=13))[0], (0, 0))

    def test_broken_provider_stops_the_pass(self):
        for _ in range(6):
            self.payment(self.deal(), 10)
        refuse = {'/message/sms/send': (400, body({'message': 'Нет средств'}))}
        self.assertEqual(self.run_at(at(hour=10), FakeProviders(**refuse))[0], (0, 3))
        self.assertEqual(self.run_at(at(hour=10) + timedelta(minutes=5))[0], (0, 0))
        # Провайдер ожил: сначала оставшиеся, через час и первые трое
        self.assertEqual(self.run_at(at(hour=10) + timedelta(minutes=35))[0], (3, 0))
        self.assertEqual(self.run_at(at(hour=11) + timedelta(minutes=5))[0], (3, 0))

    def test_unfinished_send_is_not_repeated(self):
        deal = self.deal()
        self.payment(deal, 10)
        key = due_reminders(self.rules, TODAY)[0].key
        SmsMessage.objects.create(company=self.company, phone='+998901112233', text='x', deal=deal, reminder_key=key,
                                  purpose='PAYMENT_REMINDER')
        self.assertEqual(self.run_at(at())[0], (0, 0))

    def test_parallel_pass_does_not_double(self):
        deal = self.deal()
        self.payment(deal, 10)
        planned = due_reminders(self.rules, TODAY)
        # Второй проход собрал список до того, как первый отправил
        self.assertEqual(self.run_at(at())[0], (1, 0))
        fake = FakeProviders()
        with mock.patch(HTTP, fake), self.assertRaises(IntegrityError):
            send_sms(self.company, '+998901112233', 'x', deal=deal, reminder_key=planned[0].key, attempt=1)
        self.assertEqual(fake.calls, [])

    def test_time_budget(self):
        for _ in range(3):
            self.payment(self.deal(), 10)
        with mock.patch(HTTP, FakeProviders()), mock.patch('django.utils.timezone.now', return_value=at()):
            self.assertEqual(send_due(seconds=0), (0, 0))

    def test_query_count_does_not_grow_with_deals(self):
        def queries():
            with self.assertNumQueries(3):
                return len(due_reminders(self.rules, TODAY))
        self.payment(self.deal(), 10)
        self.payment(self.deal(), 10)
        self.assertEqual(queries(), 2)
        for _ in range(5):
            self.payment(self.deal(), 10)
        self.assertEqual(queries(), 7)

    def test_command(self):
        self.payment(self.deal(), 10)
        out = io.StringIO()
        fake = FakeProviders()
        with mock.patch(HTTP, fake), mock.patch('django.utils.timezone.now', return_value=at()):
            call_command('send_payment_reminders', '--dry-run', stdout=out)
            self.assertEqual(fake.calls, [])
            call_command('send_payment_reminders', stdout=out)
        self.assertIn('до срока 1, просрочка 0', out.getvalue())
        self.assertIn('отправлено 1', out.getvalue())


class ApiTests(ReminderTestCase):
    URL = '/api/sms-reminders/'

    def setUp(self):
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(self.employee('admin_a', self.company))

    def test_off_by_default(self):
        api = APIClient()
        api.force_authenticate(self.employee('admin_b', self.other_company))
        data = api.get(self.URL).data
        self.assertEqual((data['is_enabled'], data['days_before'], data['overdue_every_days'], data['has_gateway']),
                         (False, [10, 1], 3, False))
        # Просмотр записи не создаёт
        self.assertFalse(PaymentReminderSettings.objects.filter(company=self.other_company).exists())
        saved = api.patch(self.URL, {'days_before': [1, 5, 5]}, format='json')
        self.assertEqual(saved.data['days_before'], [5, 1])
        self.assertEqual(PaymentReminderSettings.objects.get(company=self.other_company).updated_by.username, 'admin_b')

    def test_validation(self):
        for payload, field in (
            ({'text_before': 'Привет, {clinet}'}, 'text_before'),
            ({'text_overdue': ''}, 'text_overdue'),
            ({'days_before': [], 'overdue_every_days': 0}, 'days_before'),
            ({'days_before': [0]}, 'days_before'),
            ({'send_from': 19}, 'send_until'),
        ):
            response = self.api.patch(self.URL, payload, format='json')
            self.assertEqual(response.status_code, 400, payload)
            self.assertIn(field, response.data)
        # Выключенные можно сохранить и без текста
        self.assertEqual(self.api.patch(self.URL, {'text_overdue': '', 'is_enabled': False}, format='json').status_code, 200)

    def test_preview_uses_draft_and_changes_nothing(self):
        today = timezone.localdate()
        deal, lost = self.deal(), self.deal(phones=())
        for row in (deal, lost):
            payment = self.payment(row, 0)
            Payment.objects.filter(pk=payment.pk).update(due_date=today + timedelta(days=7))
        fake = FakeProviders()
        with mock.patch(HTTP, fake):
            data = self.api.post(f'{self.URL}preview/', {'days_before': [7]}, format='json').data
        self.assertEqual((data['before'], data['overdue'], data['skipped_count']), (1, 0, 1))
        self.assertEqual(data['rows'][0]['deal'], deal.pk)
        self.assertEqual(data['skipped'][0]['skip'], 'NO_PHONE')
        self.assertEqual(fake.calls, [])
        self.rules.refresh_from_db()
        self.assertEqual(self.rules.days_before, [10, 1])
        self.assertEqual(preview(self.rules)['before'], 0)

    def test_view_right_is_enough_for_preview_only(self):
        user = self.employee('reader', self.company)
        user.profile.roles.get().permissions.set(Permission.objects.filter(resource='SETTINGS', action='VIEW'))
        api = APIClient()
        api.force_authenticate(user)
        self.assertEqual(api.post(f'{self.URL}preview/', {}, format='json').status_code, 200)
        self.assertEqual(api.patch(self.URL, {'is_enabled': False}, format='json').status_code, 403)
        nobody = APIClient()
        role = self.employee('nobody', self.company, scope='НЕТ')
        nobody.force_authenticate(role)
        self.assertEqual(nobody.get(self.URL).status_code, 403)

    def test_moderation(self):
        fake = FakeProviders(**{
            '/user/templates': (200, body({'success': True, 'result': [
                {'id': 1, 'template': '', 'original_text': 'Salom', 'status': 'moderation'}]})),
            '/user/template': (200, body({'template': 'Salom'})),
        })
        with mock.patch(HTTP, fake):
            data = self.api.post(f'/api/sms-gateways/{self.eskiz.pk}/templates/',
                                 {'text': "{contract}: {amount}. {company}"}, format='json').data
        self.assertEqual(data, [{'id': 1, 'text': 'Salom', 'status': 'moderation'}])
        sent = [call for call in fake.calls if call['url'].endswith('/user/template')]
        self.assertEqual(sent[0]['form'], {'template': "125: 5 000 000 so'm. Альфа"})

    def test_sender_name_is_checked(self):
        self.eskiz.sender = 'Alfa'
        self.eskiz.save()
        with mock.patch(HTTP, FakeProviders(**{'/nick/me': (200, body(['Eskiz.uz']))})):
            data = self.api.post(f'/api/sms-gateways/{self.eskiz.pk}/check/').data
        self.assertIn('Отправителя «Alfa» у аккаунта нет', data['last_check_info'])

    def test_journal_filters_pages_and_excel(self):
        deal = self.deal()
        reminder = SmsMessage.objects.create(
            company=self.company, phone='+998901112233', text='Долг 5', purpose='PAYMENT_REMINDER', client=deal.client,
            deal=deal, status='FAILED', error='Нет средств', reminder_key='overdue:x')
        test = SmsMessage.objects.create(company=self.company, phone='+998907654321', text='Bu Eskiz dan test',
                                         purpose='TEST', provider='ESKIZ', status='SENT', provider_status='waiting')
        SmsMessage.objects.create(company=self.other_company, phone='+998901112233', text='Чужое')
        today = timezone.localdate().isoformat()
        yesterday = (timezone.localdate() - timedelta(days=1)).isoformat()

        def found(**params):
            data = self.api.get('/api/sms-messages/', {'page': 1, **params}).data
            return [row['id'] for row in data['results']]

        self.assertEqual(found(), [test.pk, reminder.pk])
        for params, expected in (
            ({'phone': '90 111-22-33'}, reminder), ({'client_name': deal.client.full_name}, reminder),
            ({'contract': deal.contract_number}, reminder), ({'text': 'eskiz'}, test), ({'purpose': 'TEST'}, test),
            ({'provider': 'ESKIZ'}, test), ({'status': 'FAILED'}, reminder), ({'result': 'средств'}, reminder),
            ({'result': 'waiting'}, test), ({'page_size': 1}, test),
        ):
            self.assertEqual(found(**params), [expected.pk], params)
        self.assertEqual(len(found(date_from=today, date_to=today)), 2)
        self.assertEqual(found(date_to=yesterday), [])
        self.assertEqual(found(company=self.other_company.pk), [])

        self.assertEqual(self.api.get('/api/sms-messages/', {'export': 'excel'}).status_code, 403)
        self.api.handler._force_user.profile.roles.get().permissions.add(
            *Permission.objects.filter(code='EXPORT_CLIENT_COMPANY'))
        self.api.force_authenticate(get_user_model().objects.get(username='admin_a'))
        response = self.api.get('/api/sms-messages/', {'export': 'excel', 'status': 'FAILED', 'lang': 'ru'})
        self.assertEqual(response.status_code, 200)
        rows = list(openpyxl.load_workbook(io.BytesIO(response.content)).worksheets[0].values)
        self.assertEqual(rows[0][:4], ('Когда', 'Клиент', 'Телефон', 'Договор'))
        self.assertEqual(rows[1][1:4], (deal.client.full_name, '+998901112233', deal.contract_number))
        self.assertEqual(len(rows), 2)

    def test_sms_is_in_the_client_feed(self):
        deal = self.deal()
        SmsMessage.objects.create(company=self.company, phone='+998901112233', text='Долг 5', client=deal.client,
                                  purpose='PAYMENT_REMINDER', status='DELIVERED')
        event = next(row for row in client_feed(self.api.handler._force_user, deal.client)['results'] if row['kind'] == 'sms')
        self.assertEqual((event['text'], event['status'], event['user']), ('Долг 5', 'DELIVERED', None))
