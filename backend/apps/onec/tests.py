"""
Обмен с 1С: раскладка оплат по графику, передача договоров, сверка.

Сеть подменена, остальное настоящее. Закреплены решения, ошибка в которых
стоила бы денег или доверия к отчётам:

1. частичная оплата делит строку, сумма графика не меняется;
2. повторная загрузка, правка и удаление документа не двоят и не теряют оплату;
3. неполная история из 1С не стирает оплаты, отмеченные вручную;
4. оплата с неоднозначным договором ждёт человека;
5. договор уходит в 1С один раз и снова — только после изменения.
"""

from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.crm.models import Client
from apps.deals.models import Deal
from apps.finances.models import BeneficiaryAccount, Organization, Payment, PaymentType, Receipt
from apps.finances.receipts import apply_receipts, printed_schedule
from apps.finances.services import RECEIVED
from apps.onec import client as onec_client
from apps.onec.client import OneCError
from apps.onec.matching import simple_number
from apps.onec.models import OneCConnection, OneCDeal
from apps.onec.services import reconciliation, sync
from apps.realty.models import Building, Project, Property
from permissions.models import Company

User = get_user_model()
LOCAL_CACHE = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
M = Decimal('1000000')


class FakeOneC:
    """Отвечает вместо 1С: принятые договоры и страницы оплат."""

    def __init__(self):
        self.contracts, self.pages, self.cursors = [], [], []
        self.refuse = None

    def send_contract(self, payload):
        if self.refuse:
            raise self.refuse
        self.contracts.append(payload)
        return {}

    def get_payments(self, cursor=''):
        self.cursors.append(cursor)
        return self.pages.pop(0) if self.pages else {'payments': [], 'cursor': cursor, 'has_more': False}


@override_settings(CACHES=LOCAL_CACHE)
class OneCBase(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.company = Company.objects.create(name='Андижан', code='AND', deal_currency='UZS',
                                              supported_currencies=['UZS'])
        self.user = User.objects.create_user('buh', password='x')
        self.user.profile.is_system_admin = True
        self.user.profile.company = self.company
        self.user.profile.save()
        self.api = APIClient()
        self.api.force_authenticate(User.objects.get(pk=self.user.pk))
        project = Project.objects.create(name='ЖК', address='А', company=self.company)
        self.building = Building.objects.create(project=project, name='1', floors_count=9)
        self.plan = PaymentType.objects.create(name='Рассрочка', company=self.company, plan_kind='INSTALLMENT',
                                               plan_months=2, down_payment_percent=30)
        self.account = BeneficiaryAccount.objects.create(name='Счёт', details='-', company=self.company)
        self.org = Organization.objects.create(company=self.company, name='Новая', inn='111111111', is_default=True)
        self.old_org = Organization.objects.create(company=self.company, name='Старая', inn='222222222')
        self.deal = self.make_deal('123-')
        self.connection = OneCConnection(company=self.company, base_url='https://1c.example.uz/crm', login='crm',
                                         is_active=True)
        self.connection.password = 'secret'
        self.connection.save()
        self.onec = FakeOneC()
        patcher = mock.patch('apps.onec.services.client_for', return_value=self.onec)
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_deal(self, number, pinfl='12345678901234', status=Deal.DealStatus.IN_PROGRESS, dues=(-40, -10, 20)):
        count = Property.objects.count() + 1
        unit = Property.objects.create(building=self.building, property_type='APARTMENT', unit_number=str(count),
                                       floor=1, area=Decimal('40'), price=30 * M,
                                       status=Property.PropertyStatus.IN_DEAL)
        client = Client.objects.create(full_name=f'Клиент {count}', company=self.company, pinfl=pinfl)
        deal = Deal.objects.create(
            company=self.company, client=client, property=unit, status=status, created_by=self.user,
            currency='UZS', initial_price=30 * M, initial_price_per_sqm=1, contract_price=30 * M,
            contract_date=self.today, contract_number=number, payment_plan=self.plan)
        for days in dues:
            due = self.today + timedelta(days=days)
            Payment.objects.create(
                company=self.company, client=client, deal=deal, amount=10 * M, currency='UZS',
                payment_type=self.plan, beneficiary_account=self.account, method='CASHLESS', due_date=due,
                status='OVERDUE' if days < 0 else 'PENDING', responsible_employee=self.user)
        return deal

    def receipt(self, amount, number='1', deal=None, days=-5, **extra):
        return Receipt.objects.create(
            company=self.company, external_id=number, deal=deal or self.deal, amount=amount * M,
            date=self.today + timedelta(days=days), method=extra.pop('method', 'PAYME'),
            organization_inn=extra.pop('organization_inn', '111111111'), **extra)

    def rows(self, deal=None):
        return [(int(p.amount / M), p.status) for p in (deal or self.deal).payments.order_by('due_date', 'id')]

    def item(self, number='p1', amount='10000000.00', **extra):
        return {'id': number, 'date': (self.today - timedelta(days=3)).isoformat(), 'amount': amount,
                'currency': 'UZS', 'kind': 'INCOME', 'method': 'CASH', 'contract_number': '123',
                'organization_inn': '111111111', **extra}

    def load(self, *rows, cursor='c1'):
        self.onec.pages = [{'payments': list(rows), 'cursor': cursor, 'has_more': False}]
        return sync(self.connection)


class AllocationTests(OneCBase):
    def test_partial_payment_splits_the_row(self):
        self.receipt(4)
        apply_receipts(self.deal)
        self.assertEqual(self.rows(), [(4, 'PAID'), (6, 'OVERDUE'), (10, 'OVERDUE'), (10, 'PENDING')])
        paid = self.deal.payments.get(status='PAID')
        self.assertEqual((paid.method, paid.payment_date), ('PAYME', self.today - timedelta(days=5)))

    def test_contract_document_prints_whole_rows(self):
        self.receipt(4)
        apply_receipts(self.deal)
        printed = printed_schedule(self.deal.payments.all())
        self.assertEqual([(int(p.amount / M), p.status) for p in printed],
                         [(10, 'OVERDUE'), (10, 'OVERDUE'), (10, 'PENDING')])
        self.assertEqual(self.rows()[0], (4, 'PAID'))

    def test_one_payment_covers_two_rows_and_overpayment_is_reported(self):
        self.receipt(15)
        apply_receipts(self.deal)
        self.assertEqual(self.rows(), [(10, 'PAID'), (5, 'PAID'), (5, 'OVERDUE'), (10, 'PENDING')])
        self.receipt(20, '2')
        self.assertEqual(apply_receipts(self.deal).overpaid, 5 * M)
        self.assertEqual(sum(p.amount for p in self.deal.payments.all()), 30 * M)
        self.assertFalse(self.deal.payments.exclude(status='PAID').exists())

    def test_second_run_changes_nothing(self):
        self.receipt(4)
        self.receipt(3, '2')
        self.assertTrue(apply_receipts(self.deal).changed)
        ids = list(self.deal.payments.values_list('id', 'updated_at'))
        self.assertFalse(apply_receipts(self.deal).changed)
        self.assertEqual(ids, list(self.deal.payments.values_list('id', 'updated_at')))

    def test_cancelled_receipt_returns_the_original_schedule(self):
        receipt = self.receipt(4)
        apply_receipts(self.deal)
        receipt.is_cancelled = True
        receipt.save()
        apply_receipts(self.deal)
        self.assertEqual(self.rows(), [(10, 'OVERDUE'), (10, 'OVERDUE'), (10, 'PENDING')])
        self.assertFalse(self.deal.payments.filter(payment_date__isnull=False).exists())

    def test_refund_on_live_deal_becomes_debt_again(self):
        self.receipt(10)
        self.receipt(3, '2', kind='REFUND')
        apply_receipts(self.deal)
        self.assertEqual(self.rows()[:2], [(7, 'PAID'), (3, 'OVERDUE')])

    def test_manual_marks_survive_incomplete_history(self):
        self.deal.payments.filter(status='OVERDUE').update(status='PAID', payment_date=self.today)
        self.receipt(10)
        self.assertTrue(apply_receipts(self.deal).skipped)
        self.assertEqual(self.rows(), [(10, 'PAID'), (10, 'PAID'), (10, 'PENDING')])
        # История загружена полностью — дальше оплаты ведёт 1С
        self.receipt(10, '2')
        apply_receipts(self.deal)
        self.assertEqual(self.deal.payments.filter(status='PAID', receipt__isnull=False).count(), 2)

    def test_first_payment_kept_elsewhere_is_not_lost(self):
        """Взнос отмечен в CRM, а в 1С лежит на другом договоре: пришла только следующая оплата."""
        first = self.deal.payments.order_by('due_date').first()
        Payment.objects.filter(pk=first.pk).update(status='PAID', payment_date=self.today - timedelta(days=40))
        self.receipt(15, days=-5)
        self.assertTrue(apply_receipts(self.deal).skipped)
        self.assertEqual(self.rows()[0], (10, 'PAID'))
        notes = [r['note'] for r in reconciliation(self.connection) if r['type'] == 'AMOUNT']
        self.assertEqual(len(notes), 1)
        self.assertIn('отмените отметку', notes[0])
        # Взнос дошёл до 1С с исходной датой — дальше оплаты ведёт она
        self.receipt(10, '2', days=-38)
        apply_receipts(self.deal)
        self.assertEqual(self.rows(), [(10, 'PAID'), (10, 'PAID'), (5, 'PAID'), (5, 'PENDING')])

    def test_wrong_manual_mark_can_be_undone_and_schedule_follows_1c(self):
        first = self.deal.payments.order_by('due_date').first()
        Payment.objects.filter(pk=first.pk).update(status='PAID', payment_date=self.today - timedelta(days=40))
        self.receipt(15, days=-5)
        url = f'/api/finances/payments/{first.pk}/'
        self.assertEqual(self.api.patch(url, {'payment_date': str(self.today)}, format='json').status_code, 400)
        response = self.api.patch(url, {'payment_date': None}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.rows(), [(10, 'PAID'), (5, 'PAID'), (5, 'OVERDUE'), (10, 'PENDING')])
        # Оплату из 1С так не снять
        self.assertEqual(self.api.patch(url, {'payment_date': None}, format='json').status_code, 400)

    def test_transfer_with_later_date_confirms_a_manual_mark(self):
        first = self.deal.payments.order_by('due_date').first()
        Payment.objects.filter(pk=first.pk).update(status='PAID', payment_date=self.today - timedelta(days=40))
        self.receipt(10, 't', days=-2, method='TRANSFER', transfer_id='t')
        self.receipt(5, days=-1)
        self.assertFalse(apply_receipts(self.deal).skipped)

    def test_terminated_deal_partial_refund_then_full_releases_unit(self):
        self.receipt(10)
        apply_receipts(self.deal)
        self.deal.status = Deal.DealStatus.TERMINATED
        self.deal.save()
        self.deal.payments.filter(status='PAID').update(status='TO_BE_RETURNED')
        self.deal.payments.filter(status__in=['PENDING', 'OVERDUE']).update(status='CANCELLED')
        self.assertFalse(apply_receipts(self.deal).changed)
        self.receipt(4, 'r1', kind='REFUND')
        apply_receipts(self.deal)
        self.assertEqual(sorted(self.rows()), sorted([
            (6, 'TO_BE_RETURNED'), (4, 'RETURNED'), (10, 'CANCELLED'), (10, 'CANCELLED')]))
        self.deal.property.refresh_from_db()
        self.assertEqual(self.deal.property.status, 'IN_DEAL')
        self.receipt(6, 'r2', kind='REFUND')
        apply_receipts(self.deal)
        self.deal.property.refresh_from_db()
        self.assertEqual(self.deal.property.status, 'SELECTION')

    def test_manual_refund_mark_is_not_undone(self):
        """Часть суммы удержана по договору: возврат закрывает сотрудник."""
        self.receipt(10)
        apply_receipts(self.deal)
        self.deal.status = Deal.DealStatus.TERMINATED
        self.deal.save()
        self.deal.payments.filter(status='PAID').update(status='TO_BE_RETURNED')
        row = self.deal.payments.get(status='TO_BE_RETURNED')
        response = self.api.post(f'/api/finances/payments/{row.pk}/mark-as-returned/')
        self.assertEqual(response.status_code, 200, response.content)
        self.receipt(4, 'r1', kind='REFUND')
        self.assertTrue(apply_receipts(self.deal).skipped)
        row.refresh_from_db()
        self.assertEqual(row.status, 'RETURNED')

    def test_remainder_can_be_rescheduled(self):
        """Остаток строки переносят через график сделки, оплаченная часть на месте."""
        self.receipt(4)
        apply_receipts(self.deal)
        rows = list(self.deal.payments.order_by('due_date', 'id'))
        new_due = self.today + timedelta(days=60)
        payload = [{
            'id': p.pk, 'amount': str(p.amount), 'currency': 'UZS', 'method': p.method,
            'due_date': (new_due if p is rows[1] else p.due_date).isoformat(),
            'payment_type_id': self.plan.pk, 'beneficiary_account_id': self.account.pk,
        } for p in rows]
        response = self.api.post(f'/api/deals/{self.deal.pk}/payment-schedule/', payload, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.rows(), [(4, 'PAID'), (10, 'OVERDUE'), (10, 'PENDING'), (6, 'PENDING')])

    def test_manual_acceptance_is_locked(self):
        row = self.deal.payments.first()
        url = f'/api/finances/payments/{row.pk}/'
        self.connection.payments_master = True
        self.connection.save()
        self.assertEqual(self.api.patch(url, {'payment_date': str(self.today)}, format='json').status_code, 400)
        self.assertTrue(self.api.get(f'/api/deals/{self.deal.pk}/').data['payments_locked'])
        self.connection.payments_master = False
        self.connection.save()
        self.assertEqual(self.api.patch(url, {'payment_date': str(self.today)}, format='json').status_code, 200)


class TransferTests(OneCBase):
    """Договор расторгли, деньги перенесли на новый: пришли они один раз."""

    def setUp(self):
        super().setUp()
        self.new = self.make_deal('124')
        self.receipt(10, 'a', days=-35, method='CASH')
        apply_receipts(self.deal)
        self.deal.status = Deal.DealStatus.TERMINATED
        self.deal.save()
        apply_receipts(self.deal)

    def received(self):
        rows = Payment.objects.filter(RECEIVED).values_list('deal_id', 'amount', 'payment_date')
        return [(deal, int(amount / M), day) for deal, amount, day in rows]

    def transfer(self, amount=10, source=None, target=None, tag='t', days=-2):
        for kind, deal in (('REFUND', source or self.deal), ('INCOME', target or self.new)):
            self.receipt(amount, f'{tag}-{kind}', deal=deal, days=days, kind=kind, method='TRANSFER',
                         transfer_id=tag)
            apply_receipts(deal)

    def test_money_stays_in_its_month_and_is_counted_once(self):
        self.transfer()
        self.assertEqual(self.rows(self.new)[0], (10, 'PAID'))
        self.assertEqual(self.received(), [(self.deal.pk, 10, self.today - timedelta(days=35))])
        self.deal.property.refresh_from_db()
        self.assertEqual(self.deal.property.status, 'SELECTION')
        self.assertNotIn('TRANSFER', {r['type'] for r in reconciliation(self.connection)})

    def test_cash_refund_part_is_not_received(self):
        self.transfer(6)
        self.receipt(4, 'r', kind='REFUND', method='CASH')
        apply_receipts(self.deal)
        self.assertEqual([row[1] for row in self.received()], [6])

    def test_second_transfer_in_a_row_does_not_double(self):
        self.transfer()
        self.new.status = Deal.DealStatus.TERMINATED
        self.new.save()
        third = self.make_deal('125')
        self.transfer(source=self.new, target=third, tag='u', days=-1)
        self.assertEqual(self.rows(third)[0], (10, 'PAID'))
        self.assertEqual([row[:2] for row in self.received()], [(self.deal.pk, 10)])

    def test_manual_refund_mark_yields_to_full_history(self):
        self.deal.payments.filter(status='TO_BE_RETURNED').update(status='RETURNED', receipt=None)
        self.transfer()
        self.assertEqual([row[1] for row in self.received()], [10])

    def test_missing_half_is_reported(self):
        self.receipt(10, 'x', deal=self.new, method='TRANSFER')
        apply_receipts(self.new)
        self.assertIn('TRANSFER', {r['type'] for r in reconciliation(self.connection)})

    def test_cancelled_transfer_leaves_ordinary_unpaid_row(self):
        self.transfer()
        self.new.receipts.update(is_cancelled=True)
        apply_receipts(self.new)
        self.assertFalse(self.new.payments.filter(method='TRANSFER').exists())
        self.assertEqual(self.rows(self.new)[0], (10, 'OVERDUE'))

    def test_transfer_cannot_be_marked_by_hand(self):
        row = self.new.payments.first()
        response = self.api.patch(f'/api/finances/payments/{row.pk}/', {'method': 'TRANSFER'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_dashboard_counts_the_original_month(self):
        from apps.dashboards.catalog import RECEIPTS
        self.transfer()
        self.assertEqual(RECEIPTS.base(Payment.objects.all(), {}).get().deal, self.deal)


class OrganizationTests(OneCBase):
    def move(self, **extra):
        return self.api.patch(f'/api/deals/{self.deal.pk}/', {
            'organization': self.org.pk, 'previous_organization': self.old_org.pk,
            'previous_contract_number': '77', 'organization_changed_on': str(self.today), **extra}, format='json')

    def org_transfer(self):
        """Аванс переведён со старой организации на новую, сделка в CRM та же."""
        for kind, inn in (('REFUND', '222222222'), ('INCOME', '111111111')):
            self.receipt(10, f'o-{kind}', days=-20, kind=kind, method='TRANSFER', transfer_id='o', organization_inn=inn)

    def test_move_inside_one_deal_changes_nothing_even_after_next_payment(self):
        self.receipt(10, 'a', days=-35, method='CASH', organization_inn='222222222')
        self.org_transfer()
        self.receipt(10, 'b', days=-5, method='CASH')
        apply_receipts(self.deal)
        self.assertEqual(self.rows(), [(10, 'PAID'), (10, 'PAID'), (10, 'PENDING')])
        paid = Payment.objects.filter(RECEIVED).order_by('payment_date').values_list('payment_date', flat=True)
        self.assertEqual(list(paid), [self.today - timedelta(days=35), self.today - timedelta(days=5)])
        self.assertEqual(self.move().status_code, 200)
        self.assertEqual({r['type'] for r in reconciliation(self.connection)}, set())

    def test_partial_move_leaves_the_difference(self):
        self.receipt(10, 'a', days=-35, method='CASH')
        self.receipt(10, 'r', days=-20, kind='REFUND', method='TRANSFER', transfer_id='o')
        self.receipt(7, 'i', days=-20, method='TRANSFER', transfer_id='o')
        apply_receipts(self.deal)
        self.assertEqual(self.rows()[:2], [(7, 'PAID'), (3, 'OVERDUE')])
        self.assertIn('TRANSFER', {r['type'] for r in reconciliation(self.connection)})

    def test_contract_carries_both_organizations(self):
        self.assertEqual(self.move().status_code, 200)
        sync(self.connection)
        sent = self.onec.contracts[0]
        self.assertEqual(sent['organization_inn'], '111111111')
        self.assertEqual(sent['transferred_from'],
                         {'organization_inn': '222222222', 'contract_number': '77', 'date': str(self.today)})
        self.assertIn('Прежняя организация', self.deal.logs.first().action)

    def test_previous_data_is_all_or_nothing_and_own_company_only(self):
        self.assertEqual(self.move(previous_contract_number='').status_code, 400)
        self.assertEqual(self.move(previous_organization=self.org.pk).status_code, 400)
        foreign = Organization.objects.create(
            company=Company.objects.create(name='Чужая', code='Z'), name='X', inn='333333333')
        self.assertEqual(self.move(organization=foreign.pk).status_code, 400)

    def test_deal_without_organization_is_not_sent(self):
        Deal.objects.update(organization=None)
        sync(self.connection)
        self.assertEqual(self.onec.contracts, [])

    def test_payment_to_unknown_organization_is_reported(self):
        self.load(self.item(organization_inn='999999999'))
        self.assertIn('ORGANIZATION', {r['type'] for r in reconciliation(self.connection)})

    def test_exact_number_wins_over_simplified(self):
        minus = self.make_deal('-229')
        plain = self.make_deal('229')
        self.load(self.item('a', contract_number='229'), self.item('b', contract_number='-229'),
                  self.item('c', contract_number='22/9'))
        found = dict(Receipt.objects.values_list('external_id', 'deal_id'))
        self.assertEqual(found, {'a': plain.pk, 'b': minus.pk, 'c': None})

    def test_reissued_contract_is_not_paid_into_the_closed_one(self):
        """В CRM «71» расторгнут, действует «71--», а в 1С договор всё ещё «71»."""
        self.make_deal('71', status=Deal.DealStatus.TERMINATED)
        self.make_deal('71--')
        self.load(self.item(contract_number='71'))
        self.assertIsNone(Receipt.objects.get().deal)

    def test_note_in_brackets_is_not_a_part_of_the_number(self):
        deal = self.make_deal('245')
        self.load(self.item(contract_number='245 (3 tomonlama)'))
        self.assertEqual(Receipt.objects.get().deal, deal)

    def test_transfer_without_id_is_refused(self):
        self.load(self.item(method='TRANSFER'))
        self.assertFalse(Receipt.objects.exists())

    def test_reference_api(self):
        url = '/api/finances/organizations/'
        self.assertEqual(self.api.post(url, {'name': 'N', 'inn': '12'}, format='json').status_code, 400)
        self.assertEqual(self.api.post(url, {'name': 'N', 'inn': '111111111'}, format='json').status_code, 400)
        created = self.api.post(url, {'name': 'N', 'inn': '444444444', 'is_default': True}, format='json')
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(list(Organization.objects.filter(is_default=True).values_list('inn', flat=True)), ['444444444'])
        self.assertEqual(self.api.delete(f'{url}{self.org.pk}/').status_code, 400)
        self.assertEqual(self.api.delete(f'{url}{self.old_org.pk}/').status_code, 204)
        plain = APIClient()
        plain.force_authenticate(User.objects.create_user('plain', password='x'))
        self.assertEqual(plain.get(url).status_code, 403)

    def test_command_fills_only_empty_by_contract_date(self):
        old = self.make_deal('8')
        Deal.objects.filter(pk=old.pk).update(organization=None, contract_date=self.today - timedelta(days=100))
        args = ['set_deal_organizations', f'--company={self.company.pk}', f'--split-date={self.today}',
                '--before-inn=222222222', '--from-inn=111111111']
        call_command(*args, stdout=StringIO())
        old.refresh_from_db()
        self.assertIsNone(old.organization)
        call_command(*args, '--apply', stdout=StringIO())
        old.refresh_from_db()
        self.assertEqual(old.organization, self.old_org)
        self.deal.refresh_from_db()
        self.assertEqual(self.deal.organization, self.org)


class PullTests(OneCBase):
    def test_payment_found_by_number_with_extra_symbol(self):
        self.load(self.item())
        self.assertEqual(self.rows()[0], (10, 'PAID'))
        self.connection.refresh_from_db()
        self.assertEqual((self.connection.payments_cursor, self.connection.last_error), ('c1', ''))

    def test_repeat_edit_and_delete(self):
        self.load(self.item())
        self.load(self.item())
        self.assertEqual(Receipt.objects.count(), 1)
        self.load(self.item(amount='4000000'))
        self.assertEqual(self.rows()[:2], [(4, 'PAID'), (6, 'OVERDUE')])
        self.load({'id': 'p1', 'is_deleted': True})
        self.assertEqual(self.rows()[0], (10, 'OVERDUE'))

    def test_ambiguous_number_waits_for_a_person(self):
        old = self.make_deal('-123', status=Deal.DealStatus.TERMINATED)
        self.load(self.item())
        receipt = Receipt.objects.get()
        self.assertIsNone(receipt.deal)
        self.assertIn('UNMATCHED', {row['type'] for row in reconciliation(self.connection)})
        response = self.api.post(f'/api/onec/receipts/{receipt.pk}/assign/', {'deal': self.deal.pk}, format='json')
        self.assertEqual(response.data, {'applied': True, 'note': ''})
        self.load(self.item())
        self.assertEqual(self.rows()[0], (10, 'PAID'))
        self.assertFalse(old.receipts.exists())

    def test_contract_id_beats_number_and_payer_resolves_ambiguity(self):
        other = self.make_deal('-123', pinfl='99999999999999')
        self.load(self.item('a', contract_id=str(other.pk)), self.item('b', payer_tax_id='12345678901234'))
        self.assertEqual(Receipt.objects.get(external_id='a').deal, other)
        self.assertEqual(Receipt.objects.get(external_id='b').deal, self.deal)

    def test_other_payer_is_not_matched_silently(self):
        self.load(self.item(payer_tax_id='99999999999999'))
        self.assertIsNone(Receipt.objects.get().deal)

    def test_unmatched_payment_finds_deal_created_later(self):
        self.load(self.item(contract_number='777'))
        deal = self.make_deal('777')
        self.load()
        self.assertEqual(self.rows(deal)[0], (10, 'PAID'))

    def test_bad_row_keeps_cursor_and_does_not_block_others(self):
        self.load(self.item('bad', amount='-5'), self.item('good'))
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.payments_cursor, '')
        self.assertIn('bad', self.connection.last_error)
        self.assertEqual(self.rows()[0], (10, 'PAID'))

    def test_pages_are_followed(self):
        self.onec.pages = [
            {'payments': [self.item('a')], 'cursor': '1', 'has_more': True},
            {'payments': [self.item('b')], 'cursor': '2', 'has_more': False}]
        sync(self.connection)
        self.assertEqual(self.onec.cursors, ['', '1'])
        self.assertEqual(self.rows()[:2], [(10, 'PAID'), (10, 'PAID')])

    def test_foreign_company_deal_is_never_matched(self):
        other = Company.objects.create(name='Чужая', code='ZZZ')
        Deal.objects.filter(pk=self.deal.pk).update(company=other)
        self.load(self.item(contract_id=str(self.deal.pk)))
        self.assertIsNone(Receipt.objects.get().deal)


class PushTests(OneCBase):
    def test_contract_is_sent_once_and_again_after_change(self):
        sync(self.connection)
        sync(self.connection)
        self.assertEqual(len(self.onec.contracts), 1)
        sent = self.onec.contracts[0]
        self.assertEqual([row['kind'] for row in sent['schedule']], ['DOWN_PAYMENT', 'MONTHLY', 'MONTHLY'])
        self.assertEqual((sent['id'], sent['amount']), (str(self.deal.pk), '30000000.00'))
        self.assertNotIn('phone', str(sent))
        row = self.deal.payments.order_by('due_date').last()
        row.due_date += timedelta(days=30)
        row.save()
        sync(self.connection)
        self.assertEqual(len(self.onec.contracts), 2)

    def test_partial_payment_does_not_change_schedule_in_1c(self):
        sync(self.connection)
        self.load(self.item(amount='4000000'))
        sync(self.connection)
        self.assertEqual(self.deal.payments.count(), 4)
        self.assertEqual(len(self.onec.contracts), 1)

    def test_termination_is_sent_but_old_terminated_deals_are_not(self):
        self.make_deal('5', status=Deal.DealStatus.TERMINATED)
        sync(self.connection)
        self.assertEqual([c['number'] for c in self.onec.contracts], ['123-'])
        self.deal.status = Deal.DealStatus.TERMINATED
        self.deal.termination_date = self.today
        self.deal.save()
        sync(self.connection)
        self.assertEqual(self.onec.contracts[-1]['status'], 'TERMINATED')

    def test_old_terminated_deals_are_sent_when_enabled(self):
        old = self.make_deal('5', status=Deal.DealStatus.TERMINATED)
        old.payments.update(status='CANCELLED')
        self.connection.send_terminated = True
        self.connection.save()
        sync(self.connection)
        self.assertEqual([(c['number'], c['status']) for c in self.onec.contracts],
                         [('123-', 'ACTIVE'), ('5', 'TERMINATED')])

    def test_refusal_waits_and_corrected_data_goes_at_once(self):
        self.onec.refuse = OneCError('нет клиента')
        sync(self.connection)
        state = OneCDeal.objects.get()
        self.assertEqual((state.attempts, state.error, state.sent_at), (1, 'нет клиента', None))
        self.onec.refuse = None
        sync(self.connection)
        self.assertEqual(self.onec.contracts, [])
        Client.objects.filter(pk=self.deal.client_id).update(full_name='Исправлено')
        sync(self.connection)
        self.assertEqual(len(self.onec.contracts), 1)

    def test_one_crashing_contract_does_not_stop_others(self):
        self.make_deal('200')
        with mock.patch.object(self.onec, 'send_contract', side_effect=[OneCError('500', server_error=True), {}]):
            self.assertEqual(sync(self.connection)['sent'], 1)

    def test_payments_load_even_if_contracts_are_refused(self):
        self.onec.refuse = OneCError('лежит', unavailable=True)
        self.load(self.item())
        self.assertEqual(self.rows()[0], (10, 'PAID'))

    def test_incomplete_contract_is_reported(self):
        Deal.objects.filter(pk=self.deal.pk).update(contract_number=None)
        sync(self.connection)
        self.assertEqual(self.onec.contracts, [])
        self.assertIn('нет номера', reconciliation(self.connection)[0]['note'])

    def test_price_is_frozen_after_sending(self):
        url = f'/api/deals/{self.deal.pk}/'
        self.assertEqual(self.api.patch(url, {'contract_price': '29000000'}, format='json').status_code, 200)
        self.api.patch(url, {'contract_price': '30000000'}, format='json')
        sync(self.connection)
        self.assertEqual(self.api.patch(url, {'contract_price': '29000000'}, format='json').status_code, 400)
        self.assertEqual(self.api.patch(url, {'contract_price': '30000000.00'}, format='json').status_code, 200)

    def test_second_run_waits_for_the_first(self):
        OneCConnection.objects.update(running_since=timezone.now())
        self.assertIsNone(sync(self.connection))


class AccessTests(OneCBase):
    def test_password_is_not_returned_and_new_address_needs_it(self):
        url = f'/api/onec/connections/{self.connection.pk}/'
        data = self.api.get(url).data
        self.assertNotIn('password', str(data))
        self.assertEqual(self.api.patch(url, {'base_url': 'https://evil.example'}, format='json').status_code, 400)
        self.assertEqual(self.api.patch(url, {'login': 'new'}, format='json').status_code, 200)
        self.connection.refresh_from_db()
        self.assertEqual(self.connection.password, 'secret')

    def test_plain_employee_sees_nothing(self):
        plain = User.objects.create_user('plain', password='x')
        api = APIClient()
        api.force_authenticate(plain)
        receipt = self.receipt(1)
        self.assertEqual(api.get('/api/onec/connections/').status_code, 403)
        self.assertEqual(api.get('/api/onec/reconciliation/').status_code, 403)
        self.assertEqual(api.post(f'/api/onec/receipts/{receipt.pk}/assign/', {'deal': self.deal.pk}).status_code, 403)

    def test_reconciliation_excel_and_query_count(self):
        self.receipt(4)
        for number in range(5):
            self.make_deal(f'9{number}')
        with self.assertNumQueries(6):
            reconciliation(self.connection)
        response = self.api.get('/api/onec/reconciliation/', {'export': 'excel'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('spreadsheetml', response['Content-Type'])

    def test_address_must_be_external_https(self):
        for url in ('http://1c.example.uz', 'https://127.0.0.1/x', 'https://user:p@1c.example.uz'):
            with self.assertRaises(OneCError):
                onec_client.check_address(url)

    def test_numbers_are_compared_in_simple_form(self):
        self.assertEqual(simple_number(' а-12/3 '), simple_number('A123'))
