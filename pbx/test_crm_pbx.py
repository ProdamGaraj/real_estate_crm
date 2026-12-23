"""
Проверки моста «АТС → CRM» без Asterisk и без CRM.

Вместо CRM поднимается локальный HTTP-сервер, который отвечает заданными
кодами. Закреплено то, от чего зависит сохранность звонков: что при
обрыве связи звонок остаётся в очереди, что безнадёжный звонок не
блокирует остальные, и что недозвон не тащит за собой пустой файл.

Запуск из корня репозитория:  python -m unittest pbx/test_crm_pbx.py
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import crm_pbx  # noqa: E402

MOBILE_DEVICES = """\
ID              Address           Group Adapter         Connected State      SMS
line1           FC:6E:83:1F:B3:BD 1     hci0            Yes       Free       No
line2           AA:BB:CC:DD:EE:FF 1     hci1            No        None       No
"""


class FakeCrm:
    """Локальный сервер вместо CRM: запоминает запросы, отвечает по сценарию."""

    def __init__(self):
        self.requests = []
        self.codes = {}
        crm = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get('Content-Length', 0))
                crm.requests.append({
                    'path': self.path,
                    # Имена заголовков без учёта регистра, как их читает Django
                    'api_key': self.headers.get('X-API-Key'),
                    'body': self.rfile.read(length),
                })
                code = crm.codes.get(self.path, 201)
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"detail": "test"}')

            def log_message(self, *args):
                pass

        self.server = HTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.server.server_port}'

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class CrmPbxTests(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='crm-pbx-tests-')
        self.monitor = os.path.join(self.root, 'monitor')
        os.makedirs(self.monitor)
        self.crm = FakeCrm()
        self.config = dict(crm_pbx.DEFAULTS)
        self.config.update({
            'CRM_URL': self.crm.url,
            'CRM_API_KEY': 'secret-key',
            'SPOOL_DIR': os.path.join(self.root, 'spool'),
            'MONITOR_DIR': self.monitor,
            # Без lame: запись уходит в WAV, как на АТС без пакета
            'LAME': '',
        })
        os.makedirs(self.config['SPOOL_DIR'])
        self.lines_output = MOBILE_DEVICES

    def tearDown(self):
        self.crm.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    # ─────────────────────────── помощники ───────────────────────────

    def _enqueue(self, call_id='1797252936.23', answered='37', dialstatus='ANSWER',
                 direction='out', with_file=True):
        name = f'crm-{call_id}.wav'
        if with_file:
            with open(os.path.join(self.monitor, name), 'wb') as handle:
                handle.write(b'RIFF\x24\x08\x00\x00WAVEfmt ' + b'\x00' * 4096)
        crm_pbx.enqueue(self.config, [
            f'id={call_id}', f'direction={direction}', 'line=line1', 'sim=+998951112233',
            'peer=+998901234567', 'start=1797252936', 'end=1797252985',
            f'dialstatus={dialstatus}', f'answered={answered}', f'file={name}',
        ])
        # Звонок «отлежался»: загрузчик не трогает только что закрытые файлы
        path = os.path.join(self.config['SPOOL_DIR'], 'queue', f'{call_id}.json')
        past = time.time() - 60
        os.utime(path, (past, past))
        return name

    def _files(self, folder):
        path = os.path.join(self.config['SPOOL_DIR'], folder)
        return sorted(os.listdir(path)) if os.path.isdir(path) else []

    def _calls(self):
        return [r for r in self.crm.requests if r['path'] == '/api/calls/pbx/']

    # ─────────────────────────── разбор звонка ───────────────────────

    def test_record_fields(self):
        record = crm_pbx.build_record({
            'id': 'x', 'direction': 'out', 'start': '1000', 'end': '1049',
            'dialstatus': 'ANSWER', 'answered': '37', 'peer': '+998901234567',
        })
        self.assertEqual(record['status'], 'answered')
        self.assertEqual(record['duration_sec'], 49)
        self.assertEqual(record['talk_sec'], 37)
        self.assertEqual(record['answered_at'], '1970-01-01T00:16:52+00:00')

    def test_missed_incoming_is_no_answer_not_canceled(self):
        """Клиент не дождался ответа — для отдела продаж это пропущенный."""
        incoming = crm_pbx.build_record({'id': 'x', 'direction': 'in', 'dialstatus': 'CANCEL'})
        outgoing = crm_pbx.build_record({'id': 'x', 'direction': 'out', 'dialstatus': 'CANCEL'})
        self.assertEqual(incoming['status'], 'no_answer')
        self.assertEqual(outgoing['status'], 'canceled')
        self.assertIsNone(incoming['answered_at'])

    def test_unknown_dial_status_is_failed(self):
        record = crm_pbx.build_record({'id': 'x', 'dialstatus': 'CHANUNAVAIL'})
        self.assertEqual(record['status'], 'failed')

    def test_recording_path_cannot_escape_monitor_dir(self):
        record = crm_pbx.build_record({'id': 'x', 'file': '../../etc/passwd'})
        self.assertEqual(record['recording_file'], 'passwd')

    def test_enqueue_rejects_call_without_id(self):
        self.assertEqual(crm_pbx.enqueue(self.config, ['id=$(reboot)']), 1)
        self.assertEqual(self._files('queue'), [])

    # ─────────────────────────── отправка ────────────────────────────

    def test_answered_call_is_sent_with_recording(self):
        wav = self._enqueue()
        remaining = crm_pbx.upload_queue(self.config)

        self.assertEqual(remaining, 0)
        request = self._calls()[0]
        self.assertEqual(request['api_key'], 'secret-key')
        self.assertIn(b'name="recording"; filename="' + wav.encode(), request['body'])
        self.assertIn(b'name="talk_sec"\r\n\r\n37', request['body'])
        # Отправленное — в архив, из каталога Asterisk убрано
        self.assertIn('1797252936.23.json', self._files('sent'))
        self.assertIn(wav, self._files('sent'))
        self.assertFalse(os.path.exists(os.path.join(self.monitor, wav)))

    def test_missed_call_is_sent_without_file(self):
        wav = self._enqueue(answered='', dialstatus='NOANSWER')
        crm_pbx.upload_queue(self.config)

        body = self._calls()[0]['body']
        self.assertNotIn(b'name="recording"', body)
        self.assertIn(b'no_answer', body)
        # В файле недозвона только гудки — хранить его незачем
        self.assertFalse(os.path.exists(os.path.join(self.monitor, wav)))
        self.assertNotIn(wav, self._files('sent'))

    def test_call_stays_in_queue_when_crm_is_down(self):
        self._enqueue('1.1')
        self._enqueue('1.2')
        self.crm.codes['/api/calls/pbx/'] = 502

        remaining = crm_pbx.upload_queue(self.config)

        self.assertEqual(remaining, 2)
        # После первой неудачи дальше не долбимся — следующий запуск через минуту
        self.assertEqual(len(self._calls()), 1)
        self.assertEqual(self._files('sent'), [])

    def test_rejected_key_keeps_calls(self):
        """Ключ отозвали или ошиблись при вводе — звонки ждут исправления."""
        self._enqueue()
        self.crm.codes['/api/calls/pbx/'] = 403
        self.assertEqual(crm_pbx.upload_queue(self.config), 1)

    def test_invalid_call_does_not_block_queue(self):
        """Звонок, который CRM не примет никогда, не держит остальные."""
        self._enqueue('2.1')
        self.crm.codes['/api/calls/pbx/'] = 400

        self.assertEqual(crm_pbx.upload_queue(self.config), 0)
        self.assertIn('2.1.json', self._files('failed'))

    def test_too_fresh_call_waits(self):
        """Asterisk мог ещё не дописать файл записи."""
        self._enqueue()
        path = os.path.join(self.config['SPOOL_DIR'], 'queue', '1797252936.23.json')
        os.utime(path, None)
        self.assertEqual(crm_pbx.upload_queue(self.config), 1)
        self.assertEqual(self._calls(), [])

    # ─────────────────────────── состояние линий ─────────────────────

    def test_parse_mobile_devices(self):
        lines = crm_pbx.parse_lines(MOBILE_DEVICES)
        self.assertEqual(lines, [
            {'line': 'line1', 'connected': True, 'state': 'Free'},
            {'line': 'line2', 'connected': False, 'state': 'None'},
        ])

    def test_missing_bluetooth_module_is_an_error(self):
        """
        Все адаптеры отвалились — Asterisk не грузит модуль и отвечает
        «No such command» с кодом 0. Это поломка, а не «линий нет».
        """
        lines, error = crm_pbx.interpret_lines(
            "No such command 'mobile show devices' (type 'core show help mobile show' ...)")
        self.assertEqual(lines, [])
        self.assertIn('Bluetooth', error)

        lines, error = crm_pbx.interpret_lines(MOBILE_DEVICES.splitlines()[0])
        self.assertIn('ни одной линии', error)

        lines, error = crm_pbx.interpret_lines(MOBILE_DEVICES)
        self.assertEqual((len(lines), error), (2, ''))

    def test_heartbeat_reports_lines_and_queue(self):
        original = crm_pbx.read_lines
        crm_pbx.read_lines = lambda config: (crm_pbx.parse_lines(MOBILE_DEVICES), '')
        self.crm.codes['/api/calls/pbx/heartbeat/'] = 200
        try:
            crm_pbx.heartbeat(self.config, queued=3)
            # Второй вызов сразу после первого — рано, не отправляется
            crm_pbx.heartbeat(self.config, queued=3)
        finally:
            crm_pbx.read_lines = original

        beats = [r for r in self.crm.requests if r['path'] == '/api/calls/pbx/heartbeat/']
        self.assertEqual(len(beats), 1)
        payload = json.loads(beats[0]['body'])
        self.assertEqual(payload['queued'], 3)
        self.assertEqual([line['connected'] for line in payload['lines']], [True, False])


REGISTRATIONS = """\

 <Registration/ServerURI..............................>  <Auth....................>  <Status.......>
==========================================================================================

 skyline/sip:172.30.77.20                                skyline-auth                {state}        (exp. 585s)

Objects found: 1
"""
CONTACTS = """\

  Contact:  <Aor/ContactUri..............................> <Hash....> <Status> <RTT(ms)..>
==========================================================================================

  Contact:  101/sip:101@172.30.77.30:38871;transport=TLS;l 04622f6b6a Avail         1.949
  Contact:  skyline/sip:172.30.77.20                       0f0172251b {state}         5.905

Objects found: 2
"""


class TrunkStateTests(unittest.TestCase):
    """Состояние линии оператора — по настоящим ответам Asterisk 20."""

    def test_registered_line_is_connected(self):
        lines, error = crm_pbx.interpret_trunk(
            'skyline', REGISTRATIONS.format(state='Registered'), CONTACTS.format(state='Avail'))
        self.assertEqual(lines, [{'line': 'skyline', 'connected': True, 'state': 'Registered'}])
        self.assertEqual(error, '')

    def test_rejected_registration_wins_over_reachable_server(self):
        """Сервер оператора отвечает, но пароль не принят — входящих нет."""
        lines, _ = crm_pbx.interpret_trunk(
            'skyline', REGISTRATIONS.format(state='Rejected'), CONTACTS.format(state='Avail'))
        self.assertFalse(lines[0]['connected'])

    def test_line_by_ip_has_no_registration(self):
        for state, connected in (('Avail', True), ('Unavail', False)):
            lines, _ = crm_pbx.interpret_trunk(
                'skyline', 'No objects found.', CONTACTS.format(state=state))
            self.assertEqual(lines[0]['connected'], connected)

    def test_unchecked_line_is_unknown_not_offline(self):
        answer = crm_pbx.interpret_trunk(
            'skyline', 'No objects found.', CONTACTS.format(state='NonQual'))
        self.assertEqual(answer, ([], ''))

    def test_missing_line_is_an_error(self):
        lines, error = crm_pbx.interpret_trunk('other', REGISTRATIONS.format(state='Registered'), '')
        self.assertEqual(lines, [])
        self.assertIn('other', error)


if __name__ == '__main__':
    unittest.main()
