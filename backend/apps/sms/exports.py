"""Выгрузка журнала SMS в Excel."""

from apps.common import employee_name
from apps.table_export import Column, Summary, TableExport, count, grouped, tr

from .models import SmsMessage

STATUS = {
    SmsMessage.Status.PENDING: tr('Отправляется', 'Sending', 'Yuborilmoqda'),
    SmsMessage.Status.SENT: tr('Принято провайдером', 'Accepted by provider', 'Provayder qabul qildi'),
    SmsMessage.Status.DELIVERED: tr('Доставлено', 'Delivered', 'Yetkazildi'),
    SmsMessage.Status.UNDELIVERED: tr('Не доставлено', 'Not delivered', 'Yetkazilmadi'),
    SmsMessage.Status.FAILED: tr('Не отправлено', 'Not sent', 'Yuborilmadi'),
}
PURPOSE = {
    SmsMessage.Purpose.TEST: tr('Проверка', 'Test', 'Tekshiruv'),
    SmsMessage.Purpose.MANUAL: tr('Вручную', 'Manual', "Qo'lda"),
    SmsMessage.Purpose.PAYMENT_REMINDER: tr('Напоминание о платеже', 'Payment reminder', "To'lov eslatmasi"),
}
STATUS_TITLE = tr('Статус', 'Status', 'Holat')
TOTAL_COUNT = tr('Всего', 'Total', 'Jami')

SMS_EXPORT = TableExport(
    name='sms',
    # В журнале имена и телефоны клиентов: файл получает тот, кому можно
    # выгружать самих клиентов
    resource='CLIENT',
    columns=[
        Column('created_at', tr('Когда', 'When', 'Qachon'), lambda sms, ctx: sms.created_at),
        Column('client', tr('Клиент', 'Client', 'Mijoz'), lambda sms, ctx: sms.client.full_name if sms.client else None),
        Column('phone', tr('Телефон', 'Phone', 'Telefon'), lambda sms, ctx: sms.phone),
        Column('contract', tr('Договор', 'Contract', 'Shartnoma'),
               lambda sms, ctx: sms.deal.contract_number if sms.deal else None),
        Column('purpose', tr('Назначение', 'Purpose', 'Maqsad'), lambda sms, ctx: PURPOSE[sms.purpose]),
        Column('text', tr('Текст', 'Text', 'Matn'), lambda sms, ctx: sms.text),
        Column('provider', tr('Провайдер', 'Provider', 'Provayder'), lambda sms, ctx: sms.get_provider_display() or None),
        Column('status', STATUS_TITLE, lambda sms, ctx: STATUS[sms.status]),
        Column('result', tr('Итог', 'Result', 'Natija'), lambda sms, ctx: sms.error or sms.provider_status or None),
        Column('delivered_at', tr('Итог доставки получен', 'Delivery report at', 'Yetkazish hisoboti vaqti'),
               lambda sms, ctx: sms.delivered_at, default=False),
        Column('created_by', tr('Кто отправил', 'Sent by', 'Kim yubordi'),
               lambda sms, ctx: employee_name(sms.created_by), default=False),
    ],
    summaries=[
        Summary('by_status', tr('По статусам', 'By status', "Holatlar bo'yicha"),
                lambda rows, ctx: grouped(rows, [(STATUS_TITLE, lambda sms: sms.status, STATUS.get)],
                                          [count(TOTAL_COUNT)], ctx['lang'])),
    ],
)
