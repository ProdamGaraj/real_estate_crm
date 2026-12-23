"""
Названия значений справочников на трёх языках интерфейса.

Их читают люди без CRM — в выгрузках Excel — и сотрудники на дашборде,
поэтому подписи общие для обоих мест: «Расторгнута» в файле и на графике
называется одинаково.
"""

from apps.table_export import tr

CLIENT_STATUS = {
    'ACTIVE': tr('Активный', 'Active', 'Faol'),
    'INACTIVE': tr('Неактивный', 'Inactive', 'Nofaol'),
    'ARCHIVED': tr('В архиве', 'Archived', 'Arxivda'),
}
GENDER = {'MALE': tr('Мужской', 'Male', 'Erkak'), 'FEMALE': tr('Женский', 'Female', 'Ayol')}

DEAL_STATUS = {
    'IN_PROGRESS': tr('В работе', 'In progress', 'Jarayonda'),
    'CLOSED_WON': tr('Успешно закрыта', 'Closed won', 'Muvaffaqiyatli yopilgan'),
    'CANCELLED': tr('Отменена', 'Cancelled', 'Bekor qilingan'),
    'TERMINATED': tr('Расторгнута', 'Terminated', 'Bekor qilingan (shartnoma)'),
}

BOOKING_STATUS = {
    'PENDING_QUEUE': tr('В очереди', 'Queued', 'Navbatda'),
    'ACTIVE': tr('Активна', 'Active', 'Faol'),
    'CONVERTED': tr('Оформлена в сделку', 'Converted to deal', 'Bitimga aylantirilgan'),
    'EXPIRED': tr('Истекла', 'Expired', "Muddati o'tgan"),
    'CANCELLED': tr('Снята', 'Cancelled', 'Bekor qilingan'),
}

PROPERTY_TYPE = {
    'APARTMENT': tr('Квартира', 'Apartment', 'Kvartira'),
    'COMMERCIAL': tr('Коммерция', 'Commercial', 'Tijorat'),
    'PARKING': tr('Парковка', 'Parking', 'Avtoturargoh'),
    'STORAGE': tr('Кладовка', 'Storage', 'Omborxona'),
    'COTTAGE': tr('Коттедж', 'Cottage', 'Kottej'),
}

PROPERTY_STATUS = {
    'SELECTION': tr('В продаже', 'For sale', 'Sotuvda'),
    'BOOKING': tr('Бронь', 'Booked', 'Bron'),
    'IN_DEAL': tr('Сделка в работе', 'In deal', 'Bitim jarayonda'),
    'SOLD': tr('Продано', 'Sold', 'Sotilgan'),
    'RESERVE': tr('Не продаётся (резерв)', 'Not for sale (reserve)', 'Sotilmaydi (zaxira)'),
}
FINISHING = {True: tr('С ремонтом', 'With finishing', "Ta'mirli"), False: tr('Без ремонта', 'Without finishing', "Ta'mirsiz")}

PAYMENT_STATUS = {
    'PENDING': tr('К оплате', 'Due', "To'lanishi kerak"),
    'PAID': tr('Оплачен', 'Paid', "To'langan"),
    'OVERDUE': tr('Просрочен', 'Overdue', "Muddati o'tgan"),
    'TO_BE_RETURNED': tr('К возврату', 'To be refunded', 'Qaytarilishi kerak'),
    'RETURNED': tr('Возвращён', 'Refunded', 'Qaytarilgan'),
    'CANCELLED': tr('Отменён', 'Cancelled', 'Bekor qilingan'),
}
PAYMENT_METHOD = {
    'CASH': tr('Наличные', 'Cash', 'Naqd'),
    'CASHLESS': tr('Безналичные', 'Bank transfer', "Naqd bo'lmagan"),
    'TERMINAL': tr('Терминал', 'Card terminal', 'Terminal'),
    'PAYME': tr('Payme', 'Payme', 'Payme'),
    'CLICK': tr('Click', 'Click', 'Click'),
    'TRANSFER': tr('Перенос с договора', 'Transfer from another contract', "Boshqa shartnomadan o'tkazma"),
}
