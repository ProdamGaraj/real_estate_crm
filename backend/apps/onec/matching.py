"""
Поиск сделки для оплаты из 1С.

Надёжный ключ — ID договора, который 1С получила от CRM. У старых договоров
его нет, поэтому сделка ищется по номеру — по тем же правилам, что в 1С:
«229» и «-229» могут быть разными договорами одного клиента, поэтому сначала
точный номер, а без «-» и «/» — только если подходит один договор. Иначе
сделку выбирает человек: ошибка записала бы деньги не туда. Буквы в номере
бывают и кириллицей, и латиницей — это различием не считается.

При переоформлении старая сделка остаётся с номером «71», а действующая
получает «71--», тогда как в 1С договор по-прежнему «71». Поэтому точное
совпадение с закрытой сделкой не принимается, если есть действующая с
похожим номером. Пометка в скобках («245 (3 tomonlama)») — не часть номера.
"""

import re

LOOKALIKES = str.maketrans('АВЕКМНОРСТХУ', 'ABEKMHOPCTXY')


def simple_number(value):
    return re.sub(r'\(.*?\)|[^0-9A-ZА-ЯЁ]', '', (value or '').upper().translate(LOOKALIKES))


def exact_number(value):
    return ''.join((value or '').upper().translate(LOOKALIKES).split())


class DealMatcher:
    def __init__(self, company_id):
        from apps.deals.models import Deal
        from apps.finances.services import dead_deal_statuses

        self.ids, self.dead = set(), set()
        self.exact, self.simple = {}, {}
        dead_statuses = dead_deal_statuses()
        rows = Deal.objects.filter(company_id=company_id).values_list(
            'pk', 'status', 'contract_number', 'previous_contract_number', 'client__pinfl', 'client__inn')
        for pk, status, number, previous, pinfl, inn in rows:
            self.ids.add(pk)
            if status in dead_statuses:
                self.dead.add(pk)
            for index, key_of in ((self.exact, exact_number), (self.simple, simple_number)):
                # Переведённый договор известен 1С и под прежним номером
                for key in {key_of(number), key_of(previous)} - {''}:
                    index.setdefault(key, []).append((pk, {pinfl, inn} - {'', None}))

    def find(self, contract_id, contract_number, payer_tax_id):
        """``(id сделки, '')`` или ``(None, причина)``."""
        if contract_id:
            if contract_id.isdecimal() and int(contract_id) in self.ids:
                return int(contract_id), ''
            return None, f'Договора с ID {contract_id} в CRM нет'
        if not simple_number(contract_number):
            return None, 'В оплате не указан договор'
        similar = self.simple.get(simple_number(contract_number), [])
        if payer_tax_id:
            similar = [item for item in similar if payer_tax_id in item[1]] or similar
        found = self.exact.get(exact_number(contract_number)) or similar
        if all(pk in self.dead for pk, _ in found) and any(pk not in self.dead for pk, _ in similar):
            found = similar
        if not found:
            return None, f'Договора № {contract_number} в CRM нет'
        if len(found) > 1 and payer_tax_id:
            found = [item for item in found if payer_tax_id in item[1]] or found
        if len(found) > 1:
            return None, f'Номеру {contract_number} подходит несколько договоров: {len(found)}'
        pk, tax_ids = found[0]
        if payer_tax_id and tax_ids and payer_tax_id not in tax_ids:
            return None, f'Договор № {contract_number} найден, но ПИНФЛ/ИНН плательщика другой'
        return pk, ''
