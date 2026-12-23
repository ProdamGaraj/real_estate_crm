"""
Проверки скрипта FreePBX без FreePBX, Asterisk и CRM.

Строки журнала сняты с настоящего Asterisk 20 с очередью, голосовым меню и
линией оператора: то, как Asterisk раскладывает один разговор на строки, по
документации не угадать.

Запуск из корня репозитория:  python -m unittest pbx/freepbx/test_crm_freepbx.py
"""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import crm_freepbx as fp  # noqa: E402

START = 1798020584


def row(linkedid, uniqueid, src, dst, channel, dstchannel, lastdata, duration, billsec,
        disposition, offset=0, **extra):
    return {
        'linkedid': linkedid, 'uniqueid': uniqueid, 'calldate': '2026-12-23 15:09:44',
        'src': src, 'dst': dst, 'channel': channel, 'dstchannel': dstchannel,
        'lastdata': lastdata, 'duration': duration, 'billsec': billsec,
        'disposition': disposition, 'did': '', 'recordingfile': '', 'cnum': '',
        'outbound_cnum': '', 'ts': START + offset, 'age': 60, **extra,
    }


def queue_call(answered=True):
    """Входящий в очередь 700, звонит у 101 и 102."""
    c = f'{START}.0'
    return [
        row(c, c, '998901110001', '781130000', 'PJSIP/skyline-00000000',
            'Local/101@from-queue-00000001;1', '700,t,,,12', 9, 9,
            'ANSWERED' if answered else 'NO ANSWER', did='781130000'),
        row(c, f'{START}.8', '998901110001', '101', 'Local/101@from-queue-00000001;2',
            'PJSIP/101-00000007', 'PJSIP/101,15', 8, 4 if answered else 0,
            'ANSWERED' if answered else 'NO ANSWER', 1),
        row(c, f'{START}.11', '998901110001', '102', 'Local/102@from-queue-00000002;2',
            'PJSIP/102-00000008', 'PJSIP/102,15', 4, 0, 'NO ANSWER', 1),
        row(c, c, '998901110001', '781130000', 'PJSIP/skyline-00000000',
            'Local/102@from-queue-00000002;1', '700,t,,,12', 4, 4, 'NO ANSWER'),
    ]


def outgoing(disposition, billsec, **extra):
    c = f'{START}.5'
    return [row(c, c, '781130000', '901111111', 'PJSIP/101-00000005', 'PJSIP/skyline-00000006',
                'PJSIP/998901111111@skyline,20', 9, billsec, disposition,
                outbound_cnum='781130000', **extra)]


class BuildCallTests(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='crm-freepbx-tests-')
        self.addCleanup(shutil.rmtree, self.root)
        self.config = {**fp.crm_pbx.DEFAULTS, **fp.DEFAULTS, 'MONITOR_DIR': self.root,
                       'SPOOL_DIR': os.path.join(self.root, 'spool')}
        os.makedirs(self.config['SPOOL_DIR'])

    def test_queue_call_belongs_to_who_answered(self):
        call = fp.build_call(self.config, queue_call())
        self.assertEqual(
            (call['call_id'], call['direction'], call['status'], call['line']),
            (f'{START}.0', 'in', 'answered', '101'))
        self.assertEqual(call['client_phone'], '998901110001')
        self.assertEqual(call['line_number'], '781130000')
        self.assertEqual((call['duration_sec'], call['talk_sec']), (9, 4))
        self.assertEqual(call['started_at'], fp.crm_pbx._iso(START))
        self.assertEqual(call['answered_at'], fp.crm_pbx._iso(START + 5))

    def test_unanswered_queue_is_missed_although_queue_itself_answered(self):
        call = fp.build_call(self.config, queue_call(answered=False))
        self.assertEqual((call['status'], call['line'], call['talk_sec']), ('no_answer', '', 0))
        self.assertIsNone(call['answered_at'])

    def test_ringing_after_menu_is_not_talk(self):
        c = f'{START}.3'
        rows = [row(c, c, '998901110004', '781130002', 'PJSIP/skyline-00000003',
                    'PJSIP/101-00000012', 'PJSIP/101,12', 9, 9, 'ANSWERED')]
        self.assertEqual(fp.build_call(self.config, rows)['talk_sec'], 9)
        answers = {(c, 'PJSIP/101-00000012'): START + 7}
        call = fp.build_call(self.config, rows, answers)
        self.assertEqual(call['talk_sec'], 2)
        self.assertEqual(call['answered_at'], fp.crm_pbx._iso(START + 7))

    def test_outgoing_statuses(self):
        for disposition, billsec, expected in (
                ('ANSWERED', 6, 'answered'), ('BUSY', 0, 'busy'),
                ('NO ANSWER', 0, 'no_answer'), ('FAILED', 0, 'failed'),
                ('CONGESTION', 0, 'failed')):
            with self.subTest(disposition):
                call = fp.build_call(self.config, outgoing(disposition, billsec))
                self.assertEqual((call['direction'], call['status'], call['line']),
                                 ('out', expected, '101'))
                self.assertEqual(call['client_phone'], '998901111111')

    def test_exit_code_is_not_part_of_client_number(self):
        rows = outgoing('ANSWERED', 6)
        rows[0]['dst'] = '9901111111'
        self.assertEqual(fp.build_call(self.config, rows)['client_phone'], '998901111111')

    def test_call_started_by_program_has_employee(self):
        c = f'{START}.23'
        rows = [
            row(c, c, '781130000', '901111111', 'Local/101@from-internal-00000003;1',
                'PJSIP/skyline-00000013', 'PJSIP/998901111111@skyline,20', 13, 9, 'ANSWERED'),
            row(c, f'{START}.24', '901111111', '101', 'Local/101@from-internal-00000003;2',
                'PJSIP/101-00000011', 'PJSIP/101,15', 13, 9, 'ANSWERED'),
        ]
        call = fp.build_call(self.config, rows)
        self.assertEqual((call['direction'], call['line'], call['client_phone']),
                         ('out', '101', '998901111111'))

    def test_internal_and_short_numbers_are_skipped(self):
        c = f'{START}.17'
        internal = [row(c, c, '101', '102', 'PJSIP/101-0000000d', 'PJSIP/102-00000010',
                        'PJSIP/102,15', 15, 10, 'ANSWERED')]
        short = [row(c, c, '101', '1155', 'PJSIP/101-0000000d', 'PJSIP/skyline-00000016',
                     'PJSIP/1155@skyline,20', 5, 5, 'ANSWERED')]
        self.assertIsNone(fp.build_call(self.config, internal))
        self.assertIsNone(fp.build_call(self.config, short))

    # ─────────────────────────── записи ───────────────────────────

    def _recording(self, name, size=4096):
        folder = os.path.join(self.root, '2026', '12', '23')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), 'wb') as handle:
            handle.write(b'\0' * size)

    def test_recording_is_found_in_day_folder(self):
        name = f'out-901111111-101-20261223-150944-{START}.5.wav'
        self._recording(name)
        call = fp.build_call(self.config, outgoing('ANSWERED', 6, recordingfile=name))
        self.assertEqual(call['recording_file'], f'2026/12/23/{name}')

    def test_unsupported_recording_does_not_block_the_call(self):
        name = f'out-901111111-101-20261223-150944-{START}.5.gsm'
        self._recording(name)
        with mock.patch.object(fp, 'log') as log:
            call = fp.build_call(self.config, outgoing('ANSWERED', 6, recordingfile=name))
        self.assertEqual((call['status'], call['recording_file']), ('answered', ''))
        self.assertIn('wav', log.call_args[0][0])

    def test_freepbx_recording_is_never_moved(self):
        name = f'out-901111111-101-20261223-150944-{START}.5.wav'
        self._recording(name)
        call = fp.build_call(self.config, outgoing('ANSWERED', 6, recordingfile=name))
        self.config.update(LAME='', CRM_URL='http://crm', CRM_API_KEY='k')
        path = os.path.join(fp.crm_pbx.spool(self.config, 'queue'), 'x.json')
        fp.write_json(path, call)
        with mock.patch.object(fp.crm_pbx, 'post', return_value=(201, '')) as post:
            fp.crm_pbx.upload_queue(self.config)
            if os.path.exists(path):  # файл только что создан — очередь ждёт
                os.utime(path, (1, 1))
                fp.crm_pbx.upload_queue(self.config)
        body = post.call_args[0][2]
        self.assertIn(name.encode(), body)
        self.assertNotIn(b'keep_recording', body)
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.exists(os.path.join(self.root, '2026', '12', '23', name)))

    # ─────────────────────────── сбор ───────────────────────────

    def _collect(self, calls, live=()):
        with mock.patch.object(fp, 'read_cdr', return_value=calls), \
                mock.patch.object(fp, 'live_calls', return_value=set(live)):
            return fp.collect(self.config)

    def test_call_in_progress_waits(self):
        calls = {f'{START}.0': queue_call()}
        self.assertEqual(self._collect(calls, live=[f'{START}.0']), 0)
        self.assertEqual(self._collect(calls), 1)

    def test_call_is_collected_once(self):
        calls = {f'{START}.0': queue_call()}
        self.assertEqual([self._collect(calls), self._collect(calls)], [1, 0])
        saved = os.listdir(os.path.join(self.config['SPOOL_DIR'], 'queue'))
        self.assertEqual(saved, [f'{START}.0.json'])

    def test_fresh_call_waits_for_recording(self):
        rows = queue_call()
        rows[0]['age'] = 3
        self.assertEqual(self._collect({f'{START}.0': rows}), 0)

    def test_broken_journal_is_reported_to_crm(self):
        self.config.update(CRM_URL='http://crm', CRM_API_KEY='k', TRUNK='')
        with mock.patch.object(fp, 'live_calls', side_effect=OSError('AMI молчит')), \
                mock.patch.object(fp, 'log'), \
                mock.patch.object(fp.crm_pbx, 'ask_asterisk', return_value=''), \
                mock.patch.object(fp.crm_pbx, 'post', return_value=(200, '')) as post:
            fp.run(self.config)
        self.assertIn('AMI молчит', json.loads(post.call_args[0][2])['error'])

    def test_answers_are_kept_between_processes_and_expire(self):
        fp.note_answer(self.config, '1.2', 'PJSIP/101-1')
        fp.note_answer(self.config, '1.1', 'PJSIP/101-0', at=time.time() - 30 * 86400)
        self.assertEqual(list(fp.read_answers(self.config, 3)), [('1.2', 'PJSIP/101-1')])
        self.assertEqual(
            sum(name.startswith('answers-') for name in os.listdir(self.config['SPOOL_DIR'])), 1)

    def test_extensions_go_to_crm_with_heartbeat(self):
        self.config.update(CRM_URL='http://crm', CRM_API_KEY='k')
        rows = [['101', 'Dilnoza'], ['998901234567', 'не внутренний']]
        with mock.patch.object(fp, 'query', return_value=rows), \
                mock.patch.object(fp.crm_pbx, 'ask_asterisk', return_value=''), \
                mock.patch.object(fp.crm_pbx, 'post', return_value=(200, '')) as post:
            self.assertEqual(fp.beat(self.config, 0, force=True), '')
        self.assertEqual(json.loads(post.call_args[0][2])['extensions'],
                         [{'number': '101', 'name': 'Dilnoza'}])

    def test_check_names_every_broken_step(self):
        out = io.StringIO()
        with mock.patch.object(fp, 'query', side_effect=OSError('нет доступа к базе')), \
                mock.patch.object(fp, 'live_calls', side_effect=OSError('вход не принят')), \
                mock.patch.object(fp.subprocess, 'run', side_effect=OSError('нет systemctl')), \
                contextlib.redirect_stdout(out):
            self.assertEqual(fp.check(self.config), 1)
        last = out.getvalue().strip().splitlines()[-1]
        for title in ('Журнал звонков', 'События Asterisk', 'Связь с CRM', 'Службы'):
            self.assertIn(title, last)

    def test_mysql_answer_is_unescaped(self):
        self.assertEqual(fp.parse_batch('a\\tb\t\tc\\\\n\n'), [['a\tb', '', 'c\\n']])


class CallWatcherTests(unittest.TestCase):

    def setUp(self):
        self.events, self.answers = [], []
        self.watcher = fp.CallWatcher(
            {**fp.DEFAULTS}, lambda event, call: self.events.append((event, call['line'])),
            lambda *args: self.answers.append(args))

    def _begin(self, line, caller='998901110001'):
        self.watcher.handle({
            'Event': 'DialBegin', 'DestChannel': f'PJSIP/{line}-0000000a', 'Linkedid': '1.0',
            'DestUniqueid': f'u{line}', 'DestLinkedid': '1.0', 'CallerIDNum': caller})

    def _end(self, line, status):
        self.watcher.handle({
            'Event': 'DialEnd', 'DestChannel': f'PJSIP/{line}-0000000a', 'DestLinkedid': '1.0',
            'DestUniqueid': f'u{line}', 'DialStatus': status})

    def test_queue_rings_everyone_and_closes_for_others(self):
        self._begin('101')
        self._begin('102')
        self._end('101', 'ANSWER')
        self._end('102', 'CANCEL')
        self.watcher.handle({'Event': 'Hangup', 'Uniqueid': 'u102'})
        self.watcher.handle({'Event': 'Hangup', 'Uniqueid': 'u101'})
        self.assertEqual(self.events, [
            ('ringing', '101'), ('ringing', '102'), ('answered', '101'),
            ('ended', '102'), ('ended', '101')])
        self.assertEqual(self.answers, [('1.0', 'PJSIP/101-0000000a')])

    def test_internal_and_outgoing_calls_are_silent(self):
        self._begin('102', caller='101')
        self._begin('skyline')
        self.assertEqual(self.events, [])


if __name__ == '__main__':
    unittest.main()
