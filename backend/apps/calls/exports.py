"""
Выгрузка звонков в Excel.

Колл-центру нужна не только таблица звонков, но и разрезы: кто сколько
говорил, сколько входящих потеряно, в какие часы звонят, какими
результатами заканчиваются разговоры, кто из клиентов звонит чаще. Каждый
разрез — отдельный лист книги, набор листов и столбцов выбирается в окне
выгрузки. Фильтры раздела (период, сотрудник, тип, минимальная длительность
разговора…) действуют и на таблицу, и на все листы.
"""

from django.utils import timezone

from apps.common import employee_name
from apps.crm.exports import CLIENT, COMMENT, NUMBER, TOTAL_COUNT
from apps.table_export import Column, Summary, TableExport, count, grouped, local_date, share, tr

from .models import Call, CallRecording

DIRECTION = {
    Call.Direction.IN: tr('Входящий', 'Incoming', 'Kiruvchi'),
    Call.Direction.OUT: tr('Исходящий', 'Outgoing', 'Chiquvchi'),
}
STATUS = {
    Call.Status.ANSWERED: tr('Состоялся', 'Answered', 'Javob berildi'),
    Call.Status.NO_ANSWER: tr('Без ответа', 'No answer', 'Javobsiz'),
    Call.Status.BUSY: tr('Занято', 'Busy', 'Band'),
    Call.Status.FAILED: tr('Не дозвонился', 'Failed', 'Ulanmadi'),
    Call.Status.CANCELED: tr('Отменён', 'Canceled', 'Bekor qilindi'),
}
SOURCE = {
    Call.Source.MOBILE: tr('Телефон менеджера', 'Manager phone', 'Menejer telefoni'),
    Call.Source.PBX: tr('Офисная АТС', 'Office PBX', 'Ofis ATS'),
    Call.Source.MANUAL: tr('Вручную', 'Manual', "Qo'lda"),
}
EMPLOYEE = tr('Сотрудник', 'Employee', 'Xodim')


def answered(call):
    return call.status == Call.Status.ANSWERED


def missed_incoming(call):
    return call.direction == Call.Direction.IN and call.status != Call.Status.ANSWERED


def wait_seconds(call):
    if call.answered_at and call.started_at:
        return max(0, int((call.answered_at - call.started_at).total_seconds()))
    return None


def has_recording(call):
    # Нет записи — обратная связь бросает исключение, getattr его глотает
    recording = getattr(call, 'recording', None)
    return bool(recording and recording.status == CallRecording.Status.READY)


def talk_minutes(items):
    return round(sum(call.talk_sec for call in items) / 60, 1)


def average_talk(items):
    spoken = [call.talk_sec for call in items if answered(call)]
    return round(sum(spoken) / len(spoken)) if spoken else 0

WEEKDAYS = {
    0: tr('Пн', 'Mon', 'Du'), 1: tr('Вт', 'Tue', 'Se'), 2: tr('Ср', 'Wed', 'Ch'),
    3: tr('Чт', 'Thu', 'Pa'), 4: tr('Пт', 'Fri', 'Ju'), 5: tr('Сб', 'Sat', 'Sh'), 6: tr('Вс', 'Sun', 'Ya'),
}


def local_hour(value):
    return timezone.localtime(value).hour if value else None


def local_weekday(value):
    return timezone.localtime(value).weekday() if value else None


# Одни и те же показатели на всех листах: сравнивать сотрудника с днём проще,
# когда столбцы совпадают
MEASURES = [
    count(TOTAL_COUNT),
    count(tr('Входящих', 'Incoming', 'Kiruvchi'), lambda c: c.direction == Call.Direction.IN),
    count(tr('Исходящих', 'Outgoing', 'Chiquvchi'), lambda c: c.direction == Call.Direction.OUT),
    count(tr('Состоялись', 'Answered', 'Javob berilgan'), answered),
    count(tr('Без ответа', 'Not answered', 'Javobsiz'), lambda c: not answered(c)),
    count(tr('Пропущено входящих', 'Missed incoming', "O'tkazib yuborilgan kiruvchi"), missed_incoming),
    share(tr('Дозвон, %', 'Answer rate, %', 'Javob ulushi, %'), answered),
    (tr('Разговоры, мин', 'Talk time, min', 'Suhbat, daq'), talk_minutes),
    (tr('Средний разговор, сек', 'Average talk, sec', "O'rtacha suhbat, soniya"), average_talk),
    count(tr('Без результата', 'No outcome', 'Natijasiz'), lambda c: c.result_id is None),
]


def summary(key, title, by, order='count', measures=None):
    return Summary(key, title, lambda objects, ctx: grouped(objects, by, measures or MEASURES, ctx['lang'], order=order))


CALLS_EXPORT = TableExport(
    name='calls',
    resource='CALL',
    columns=[
        Column('id', NUMBER, lambda c, ctx: c.id),
        Column('started_at', tr('Начало', 'Started', 'Boshlanishi'), lambda c, ctx: c.started_at),
        Column('direction', tr('Тип', 'Type', 'Turi'), lambda c, ctx: DIRECTION.get(c.direction, c.direction)),
        Column('status', tr('Состояние', 'State', 'Holati'), lambda c, ctx: STATUS.get(c.status, c.status)),
        Column('client_phone', tr('Номер клиента', 'Client number', 'Mijoz raqami'), lambda c, ctx: c.client_phone),
        Column('client', CLIENT, lambda c, ctx: c.client.full_name if c.client else ''),
        Column('employee', EMPLOYEE, lambda c, ctx: employee_name(c.user)),
        Column('talk_sec', tr('Разговор, сек', 'Talk, sec', 'Suhbat, soniya'), lambda c, ctx: c.talk_sec),
        Column('result', tr('Результат', 'Outcome', 'Natija'), lambda c, ctx: c.result.name if c.result else ''),
        Column('comment', COMMENT, lambda c, ctx: c.comment),
        Column('talk_min', tr('Разговор, мин', 'Talk, min', 'Suhbat, daq'),
               lambda c, ctx: round(c.talk_sec / 60, 1), default=False),
        Column('duration_sec', tr('Длительность, сек', 'Duration, sec', 'Davomiyligi, soniya'),
               lambda c, ctx: c.duration_sec, default=False),
        Column('wait_sec', tr('Ожидание ответа, сек', 'Wait for answer, sec', 'Javob kutish, soniya'),
               lambda c, ctx: wait_seconds(c), default=False),
        Column('ended_at', tr('Окончание', 'Ended', 'Tugashi'), lambda c, ctx: c.ended_at, default=False),
        Column('department', tr('Отдел', 'Department', "Bo'lim"),
               lambda c, ctx: c.department.name if c.department else '', default=False),
        Column('source', tr('Откуда звонок', 'Call source', "Qo'ng'iroq manbai"),
               lambda c, ctx: SOURCE.get(c.source, c.source), default=False),
        Column('company_phone', tr('Номер компании', 'Company number', 'Kompaniya raqami'),
               lambda c, ctx: c.company_phone, default=False),
        Column('tracking_number', tr('Рекламный номер', 'Tracking number', 'Reklama raqami'),
               lambda c, ctx: str(c.tracking_number) if c.tracking_number else '', default=False),
        Column('application', tr('№ заявки', 'Lead No.', 'Ariza №'), lambda c, ctx: c.application_id, default=False),
        Column('has_recording', tr('Есть запись', 'Recorded', 'Yozib olingan'), lambda c, ctx: has_recording(c),
               default=False),
    ],
    summaries=[
        summary('by_employee', tr('По сотрудникам', 'By employee', "Xodimlar bo'yicha"),
                [(EMPLOYEE, lambda c: employee_name(c.user))]),
        summary('by_day', tr('По дням', 'By day', "Kunlar bo'yicha"),
                [(tr('Дата', 'Date', 'Sana'), lambda c: local_date(c.started_at))], order='key'),
        summary('by_hour', tr('По часам', 'By hour', "Soatlar bo'yicha"),
                [(tr('Час', 'Hour', 'Soat'), lambda c: local_hour(c.started_at), lambda hour: f'{hour:02d}:00')],
                order='key'),
        summary('by_weekday', tr('По дням недели', 'By weekday', "Hafta kunlari bo'yicha"),
                [(tr('День недели', 'Weekday', 'Hafta kuni'), lambda c: local_weekday(c.started_at), WEEKDAYS.get)],
                order='key'),
        summary('by_result', tr('По результатам', 'By outcome', "Natijalar bo'yicha"),
                [(tr('Результат', 'Outcome', 'Natija'), lambda c: c.result.name if c.result else None)]),
        summary('by_direction', tr('По типам и состояниям', 'By type and state', "Turi va holati bo'yicha"),
                [(tr('Тип', 'Type', 'Turi'), lambda c: c.direction, DIRECTION.get),
                 (tr('Состояние', 'State', 'Holati'), lambda c: c.status, STATUS.get)],
                measures=[count(TOTAL_COUNT), (tr('Разговоры, мин', 'Talk time, min', 'Suhbat, daq'), talk_minutes)]),
        summary('by_client', tr('По клиентам', 'By client', "Mijozlar bo'yicha"),
                [(tr('Номер клиента', 'Client number', 'Mijoz raqami'), lambda c: c.client_phone),
                 (CLIENT, lambda c: c.client.full_name if c.client else None)]),
    ],
    # Журнал записи нужен только для столбца «Есть запись»: select_related
    # из списка уже тянет её вместе со звонком
    prepare=lambda queryset: queryset.select_related('department'),
)

