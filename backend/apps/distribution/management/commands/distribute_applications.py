"""
Проход очереди заявок — раз в минуту из планировщика.

Раздаёт заявки, которые ждали, пока кто-нибудь выйдет на смену, и передаёт
дальше те, что не взяли в работу вовремя. Пустой проход ничего не печатает.
"""

from django.core.management.base import BaseCommand

from apps.distribution.services import tick


class Command(BaseCommand):
    help = 'Раздаёт ждущие заявки и передаёт дальше не взятые вовремя'

    def handle(self, *args, **options):
        given, passed, escalated = tick()
        if given or passed or escalated:
            self.stdout.write(f'Очередь заявок: роздано {given}, передано дальше {passed}, '
                              f'сообщено руководителю {escalated}')
