"""
Проверка, что записи разговоров продолжают приходить.

Зачем вообще. Запись на телефоне менеджера держится на настройке, которую
легко потерять и которая теряется молча: обновление системы сбрасывает
регион прошивки, сотрудник отключает приложение или меняет аппарат,
заканчивается оплата у поставщика. Ни одно из этих событий не создаёт
ошибку — просто со следующего дня по этому номеру перестают приходить
записи.

Обнаруживается это обычно через месяц, когда конкретный разговор
понадобился, и тогда уже ничего не вернуть. Поэтому за тишиной следит
отдельная проверка.

Отдельно от ``pull_calls`` намеренно: загрузчик отвечает за то, чтобы
забрать появившееся, и о неслучившемся по определению ничего не знает.

Команда ничего не чинит — она называет номера, по которым пора
разбираться вручную. Запускается раз в сутки и пишет в журнал приложения;
на почту не отправляет, потому что адресат у такого сообщения зависит от
того, как у заказчика устроена поддержка.
"""

import logging
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.calls.models import Call, CallRecording, CallSyncState, TrackingNumber
from apps.calls.pbx import PROVIDER as PBX_PROVIDER

logger = logging.getLogger('apps.calls')

# Сутки без единого звонка на рабочем номере — ещё не повод: выходной,
# отпуск, больничный. Трое суток подряд уже означают, что что-то сломалось
SILENCE_DAYS = 3
# Доля звонков без записи, выше которой запись считается нерабочей.
# Единичный пропуск нормален: разговор через Wi-Fi Calling штатный
# рекордер не пишет, и короткие звонки тоже попадают не всегда
MISSING_RECORDING_SHARE = 0.5
# Сколько последних дней смотрим на долю записей
WINDOW_DAYS = 7
# Офисная АТС отмечается каждые несколько минут. Полчаса тишины — это уже
# не перезагрузка роутера, а отключённый свет, интернет или сам компьютер
PBX_SILENCE_MINUTES = 30


class Command(BaseCommand):
    help = 'Проверяет, по каким рабочим номерам перестали приходить звонки и записи'

    def add_arguments(self, parser):
        parser.add_argument(
            '--silence-days',
            type=int,
            default=SILENCE_DAYS,
            help=f'Сколько суток тишины считать поломкой (по умолчанию {SILENCE_DAYS}).',
        )
        parser.add_argument(
            '--window-days',
            type=int,
            default=WINDOW_DAYS,
            help=f'За сколько дней считать долю записей (по умолчанию {WINDOW_DAYS}).',
        )

    def handle(self, *args, **options):
        now = timezone.now()
        silence_before = now - timedelta(days=options['silence_days'])
        window_start = now - timedelta(days=options['window_days'])

        problems = []
        problems += self._silent_numbers(silence_before)
        problems += self._numbers_without_recordings(window_start)
        problems += self._pbx_problems(now - timedelta(minutes=PBX_SILENCE_MINUTES))

        if not problems:
            self.stdout.write('Все рабочие номера на связи, записи приходят.')
            return

        for message in problems:
            # В журнал приложения, а не только в stdout: вывод планировщика
            # никто не читает, а журнал смотрят при разборе
            logger.warning('Звонки: %s', message)
            self.stdout.write(self.style.WARNING(message))

        self.stdout.write(self.style.WARNING(f'Найдено проблем: {len(problems)}'))

    # ------------------------------------------------------------------

    @staticmethod
    def _silent_numbers(silence_before):
        """
        Номера, по которым давно нет ни одного звонка.

        Номера, по которым звонков не было никогда, пропускаем: это
        только что заведённая линия, а не замолчавшая.
        """
        numbers = (
            TrackingNumber.objects
            .filter(is_active=True)
            .annotate(last_call=Max('calls__started_at'))
            .exclude(last_call__isnull=True)
            .filter(last_call__lt=silence_before)
            .select_related('user')
        )

        messages = []
        for number in numbers:
            owner = number.user.get_username() if number.user else 'без сотрудника'
            days = (timezone.now() - number.last_call).days
            messages.append(
                f'{number.number} ({owner}) — нет звонков {days} сут., '
                f'последний {number.last_call:%d.%m.%Y %H:%M}'
            )
        return messages

    @staticmethod
    def _numbers_without_recordings(window_start):
        """
        Номера, где звонки идут, а записей почти нет.

        Самый частый признак слетевшей настройки записи: журнал звонков
        приложение по-прежнему отправляет, а файлов в нём больше нет.
        """
        ready = Q(calls__recording__status=CallRecording.Status.READY)
        answered = Q(calls__status=Call.Status.ANSWERED, calls__started_at__gte=window_start)

        numbers = (
            TrackingNumber.objects
            .filter(is_active=True)
            .annotate(
                answered_count=Count('calls', filter=answered, distinct=True),
                with_recording=Count('calls', filter=answered & ready, distinct=True),
            )
            # Меньше пяти разговоров за неделю — выборка слишком мала,
            # чтобы делать вывод о доле
            .filter(answered_count__gte=5)
            .select_related('user')
        )

        messages = []
        for number in numbers:
            share = number.with_recording / number.answered_count
            if share >= MISSING_RECORDING_SHARE:
                continue
            owner = number.user.get_username() if number.user else 'без сотрудника'
            messages.append(
                f'{number.number} ({owner}) — записи есть только у '
                f'{number.with_recording} из {number.answered_count} разговоров. '
                f'Проверьте настройку записи на аппарате.'
            )
        return messages

    @staticmethod
    def _pbx_problems(silence_before):
        """
        Офисные АТС, которые замолчали или сообщили об отключённых линиях.

        Телефон, отвалившийся от Bluetooth, не пишет звонки, но и ошибки не
        даёт: менеджер просто звонит с трубки напрямую. Поэтому АТС сама
        сообщает состояние линий, а здесь оно превращается в тревогу.

        АТС с выключенным или удалённым ключом пропускаем: её сняли с
        работы, и напоминать о ней вечно незачем.
        """
        from permissions.models import PartnerAPIKey

        keys = {
            f'key-{key.pk}': key
            for key in PartnerAPIKey.objects.filter(is_active=True)
        }
        messages = []
        for state in CallSyncState.objects.filter(provider=PBX_PROVIDER):
            key = keys.get(state.account)
            if key is None:
                continue
            if state.last_run_at is None or state.last_run_at < silence_before:
                since = (f'{timezone.localtime(state.last_run_at):%d.%m.%Y %H:%M}'
                         if state.last_run_at else 'подключения')
                messages.append(
                    f'АТС «{key.name}» не выходит на связь с {since}: '
                    f'проверьте, включена ли она и есть ли у неё интернет.'
                )
            elif state.last_error:
                messages.append(f'АТС «{key.name}»: {state.last_error}.')
        return messages
