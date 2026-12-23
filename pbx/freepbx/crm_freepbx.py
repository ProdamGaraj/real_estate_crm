#!/usr/bin/env python3
"""
Звонки из FreePBX в CRM.

FreePBX сам пишет разговоры и ведёт журнал звонков (таблица ``cdr``), но
наружу о них не сообщает. Этот скрипт работает на том же сервере и делает
две вещи:

* ``run``    — раз в минуту (таймер systemd) собирает из журнала
  завершённые звонки и отправляет их в CRM вместе с записями;
* ``events`` — постоянно слушает Asterisk и сразу сообщает CRM о входящем:
  у сотрудника открывается окно с клиентом, пока телефон ещё звонит.

Очередь на диске, повторы и сигнал «на связи» — общие с нашей собственной
АТС, они в ``crm_pbx.py``. Настройки FreePBX скрипт не меняет, журнал и
записи только читает.

Один разговор в журнале — это несколько строк: очередь, звонок каждому
сотруднику, перевод. Все они связаны полем ``linkedid``; в CRM уходит один
звонок на один ``linkedid``.

Только стандартная библиотека Python. Базу читает штатный клиент ``mysql``.
"""

import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import crm_pbx  # noqa: E402
from crm_pbx import StopRun, log  # noqa: E402

DEFAULTS = {
    'SOURCE': 'freepbx',
    'MYSQL_CONFIG': '/etc/crm-pbx/mysql.cnf',
    'CDR_DATABASE': 'asteriskcdrdb',
    'FREEPBX_DATABASE': 'asterisk',
    'AMI_HOST': '127.0.0.1',
    'AMI_PORT': '5038',
    'AMI_USER': 'crm-pbx',
    'AMI_SECRET': '',
    # Какие имена учётных записей — внутренние номера сотрудников.
    # Всё остальное (skyline, uztelecom…) считается линией оператора
    'EXTENSIONS': r'\d{2,5}',
    # Номер компании, если его нет в журнале
    'COMPANY_NUMBER': '',
    # За сколько дней искать в журнале ещё не отправленные звонки
    'LOOKBACK_DAYS': '3',
}

# Строка журнала появляется после отбоя, файл записи дописывается тогда же.
# Звонок, закончившийся только что, оставляем до следующего запуска
SETTLE_SEC = 15
# Номер короче — внутренний или служебный, а не клиент
MIN_CLIENT_DIGITS = 7
AUDIO_EXTENSIONS = ('.wav', '.mp3')
EVENT_TIMEOUT = 5
EVENT_BATCH_SEC = 0.2
# Событие старше этого показывать поздно: трубку уже сняли или положили
EVENT_MAX_AGE = 20

CDR_COLUMNS = (
    'linkedid', 'uniqueid', 'calldate', 'src', 'dst', 'channel', 'dstchannel', 'lastdata',
    'duration', 'billsec', 'disposition', 'did', 'recordingfile', 'cnum', 'outbound_cnum',
)
DISPOSITIONS = {'ANSWERED': 'answered', 'BUSY': 'busy', 'NO ANSWER': 'no_answer'}


def load_config():
    config = {**crm_pbx.DEFAULTS, **DEFAULTS}
    given = crm_pbx.load_config()
    config.update({key: value for key, value in given.items()
                   if key not in crm_pbx.DEFAULTS or value != crm_pbx.DEFAULTS[key]})
    config['SOURCE'] = 'freepbx'
    return config


# ─────────────────────────── журнал FreePBX ──────────────────────

ESCAPES = {'t': '\t', 'n': '\n', '0': '\0', '\\': '\\'}


def parse_batch(output):
    """Ответ ``mysql --batch``: строки через перевод строки, поля через табуляцию."""
    return [
        [re.sub(r'\\([tn0\\])', lambda m: ESCAPES[m.group(1)], field) for field in line.split('\t')]
        for line in output.split('\n') if line
    ]


def query(config, sql):
    client = shutil.which('mysql') or shutil.which('mariadb')
    if not client:
        raise OSError('не найден клиент mysql')
    # Пароль — в файле настроек клиента: из командной строки его увидел бы
    # любой пользователь сервера
    result = subprocess.run(
        [client, f'--defaults-extra-file={config["MYSQL_CONFIG"]}', '--batch',
         '--skip-column-names', '--default-character-set=utf8', config['CDR_DATABASE'], '-e', sql],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
    if result.returncode != 0:
        raise OSError(f'журнал звонков не прочитан: {result.stderr.strip()[:200]}')
    return parse_batch(result.stdout)


def read_cdr(config, days):
    """Строки журнала за последние дни, сгруппированные по разговорам."""
    columns = ', '.join(CDR_COLUMNS)
    rows = query(config, (
        f'SELECT {columns}, UNIX_TIMESTAMP(calldate), UNIX_TIMESTAMP(NOW()) FROM cdr '
        f"WHERE calldate >= NOW() - INTERVAL {int(days)} DAY AND linkedid <> '' "
        'ORDER BY calldate, sequence'))
    calls = {}
    for values in rows:
        row = dict(zip(CDR_COLUMNS, values))
        row['duration'], row['billsec'] = int(row['duration']), int(row['billsec'])
        row['ts'] = int(float(values[-2]))
        row['age'] = int(float(values[-1])) - row['ts'] - row['duration']
        calls.setdefault(row['linkedid'], []).append(row)
    return calls


def read_extensions(config):
    """
    Внутренние номера FreePBX с именами.

    CRM показывает их в настройках списком: остаётся выбрать, кто из
    сотрудников чей. Номера, не похожие на внутренние (``EXTENSIONS``),
    пропускаем — звонки по ним сотруднику не достанутся.
    """
    database = config['FREEPBX_DATABASE']
    if not re.fullmatch(r'\w+', database):
        raise ValueError(f'странное имя базы FreePBX: {database}')
    rows = query(config, f'SELECT extension, name FROM {database}.users ORDER BY extension')
    return [{'number': number, 'name': name[:100]} for number, name in rows
            if re.fullmatch(config['EXTENSIONS'], number)]


# ─────────────────────────── разбор звонка ───────────────────────

def party(config, channel):
    """
    Кто на канале: ``('ext', '101')``, ``('trunk', 'skyline')`` или ``None``.

    ``PJSIP/101-0000002a`` → 101. Каналы Local — внутренняя кухня Asterisk
    (так очередь звонит сотрудникам), за ними никого нет.
    """
    found = re.match(r'([A-Za-z0-9]+)/(.+)-[0-9A-Fa-f]+(?:;\d)?$', channel or '')
    if not found or found.group(1) == 'Local':
        return None
    name = found.group(2)
    if re.fullmatch(config['EXTENSIONS'], name):
        return ('ext', name)
    return ('trunk', name)


def clean_number(value):
    return re.sub(r'[^0-9+]', '', value or '')[:32]


def is_client_number(value):
    return len(re.sub(r'\D', '', value or '')) >= MIN_CLIENT_DIGITS


def dialed_number(row):
    """
    Какой номер ушёл оператору.

    В ``lastdata`` он уже без кода выхода на внешнюю линию («9…»), который
    остаётся в ``dst``: ``PJSIP/998901234567@skyline,300,T``.
    """
    found = re.match(r'[A-Za-z0-9]+/(?:[^/@,]+/)?(\+?\d+)(?:@|,|$)', row['lastdata'])
    if found and is_client_number(found.group(1)):
        return found.group(1)
    return clean_number(row['dst'])


def build_call(config, rows, answers=None):
    """
    Строки одного ``linkedid`` → звонок для CRM.

    ``answers`` — точное время ответа по каналам (см. ``read_answers``).

    ``None`` — разговор между сотрудниками или служебный номер: клиента в
    нём нет, в CRM он не нужен.
    """
    linkedid = rows[0]['linkedid']
    entry = next((row for row in rows if row['uniqueid'] == linkedid), rows[0])
    source = party(config, entry['channel'])
    trunk_legs = [row for row in rows if (party(config, row['dstchannel']) or ('',))[0] == 'trunk']

    if source and source[0] == 'trunk':
        details = _incoming(config, rows, entry, trunk_legs)
    else:
        details = _outgoing(config, rows, entry, trunk_legs)
        if not is_client_number(details['client_phone']):
            return None

    # Время берём из идентификатора звонка: он начинается с момента начала в
    # секундах UTC и не зависит от часового пояса сервера и базы
    first = min(row['ts'] for row in rows)
    found = re.search(r'(\d{9,11})\.\d+$', linkedid)
    start = int(found.group(1)) if found else first
    end = start + max(row['ts'] + row['duration'] for row in rows) - first
    leg, talk = details.pop('leg'), 0
    answered_at = None
    if leg:
        talk = leg['billsec']
        leg_end = start + leg['ts'] - first + leg['duration']
        # После голосового меню и при звонке из программы журнал считает
        # разговором и гудки: для него звонок «отвечен» с самого начала
        answered = (answers or {}).get((linkedid, leg['dstchannel']))
        if answered:
            talk = min(talk, max(1, leg_end - answered))
        answered_at = crm_pbx._iso(leg_end - talk)

    return {
        'call_id': linkedid,
        **details,
        'started_at': crm_pbx._iso(start),
        'answered_at': answered_at,
        'ended_at': crm_pbx._iso(end),
        'duration_sec': end - start,
        'talk_sec': talk,
        'recording_file': find_recording(config, rows) if talk else '',
        'keep_recording': True,
    }


def _talked(rows):
    """Самый долгий разговор среди строк — или None, если никто не ответил."""
    answered = [row for row in rows if row['disposition'] == 'ANSWERED' and row['billsec'] > 0]
    return max(answered, key=lambda row: row['billsec'], default=None)


def _incoming(config, rows, entry, trunk_legs):
    # Ответ голосового меню или очереди — ещё не разговор: в строке самого
    # звонящего звонок «состоялся», даже если трубку никто не снял. Поэтому
    # смотрим только на звонки сотрудникам
    leg = _talked([row for row in rows if (party(config, row['dstchannel']) or ('',))[0] == 'ext'])
    line = party(config, leg['dstchannel'])[1] if leg else ''
    if leg is None:
        # Переадресация на мобильный: разговор был, но кто ответил — неизвестно
        leg = _talked(trunk_legs)
    return {
        'direction': 'in',
        'status': 'answered' if leg else 'no_answer',
        'client_phone': clean_number(entry['src'] or entry['cnum']),
        'line': line,
        'line_number': next((clean_number(row['did']) for row in rows if row['did']), '')
        or config['COMPANY_NUMBER'],
        'leg': leg,
    }


def _outgoing(config, rows, entry, trunk_legs):
    leg = _talked(trunk_legs)
    # Не ответили — причина в последней попытке: первая линия могла быть занята
    last = leg or (trunk_legs[-1] if trunk_legs else entry)
    # Звонок с телефона: сотрудник — на канале строки. Звонок, начатый
    # программой, сначала вызывает сотрудника, и он виден как вызываемый
    line = ''
    for channel in [last['channel'], entry['channel'],
                    *(row['channel'] for row in rows), *(row['dstchannel'] for row in rows)]:
        found = party(config, channel)
        if found and found[0] == 'ext':
            line = found[1]
            break
    status = 'answered' if leg else DISPOSITIONS.get(last['disposition'], 'failed')
    if status == 'answered' and not leg:
        # «Ответила» сама АТС (сообщение «линии заняты»), а не клиент
        status = 'failed'
    return {
        'direction': 'out',
        'status': status,
        'client_phone': dialed_number(last),
        'line': line,
        'line_number': clean_number(last['outbound_cnum']) or config['COMPANY_NUMBER'],
        'leg': leg,
    }


def find_recording(config, rows):
    """
    Файл записи относительно ``MONITOR_DIR`` или пустая строка.

    FreePBX раскладывает записи по дням: ``2026/12/23/in-…-20261223-…wav``,
    а в журнале хранит только имя. При переводе звонка файлов бывает
    несколько — берём самый большой.
    """
    found = {}
    for row in rows:
        name = os.path.basename(row['recordingfile'])
        if not name:
            continue
        day = re.search(r'-(20\d{6})-', name)
        day = day.group(1) if day else re.sub(r'\D', '', row['calldate'])[:8]
        path = f'{day[:4]}/{day[4:6]}/{day[6:8]}/{name}'
        full = os.path.join(config['MONITOR_DIR'], path)
        if os.path.isfile(full):
            found[path] = os.path.getsize(full)
    if not found:
        return ''
    best = max(found, key=found.get)
    if not best.lower().endswith(AUDIO_EXTENSIONS):
        log(f'{rows[0]["linkedid"]}: запись в формате {os.path.splitext(best)[1]} CRM не '
            f'примет, звонок уйдёт без неё. Включите во FreePBX запись в wav')
        return ''
    return best


# ─────────────────────────── время ответа ────────────────────────

def _answers_path(config, at):
    return os.path.join(config['SPOOL_DIR'], time.strftime('answers-%Y%m%d.log', time.gmtime(at)))


def note_answer(config, linkedid, channel, at=None):
    """Запоминает, когда сняли трубку. Пишет ``events``, читает ``run``."""
    at = at or time.time()
    with open(_answers_path(config, at), 'a', encoding='utf-8') as handle:
        handle.write(f'{int(at)} {linkedid} {channel}\n')


def read_answers(config, days):
    """``{(linkedid, канал): время}``. Заодно удаляет файлы старше ``days`` дней."""
    border = os.path.basename(_answers_path(config, time.time() - (days + 1) * 86400))
    answers = {}
    for entry in list(os.scandir(config['SPOOL_DIR'])):
        if not re.fullmatch(r'answers-\d{8}\.log', entry.name):
            continue
        if entry.name < border:
            os.remove(entry.path)
            continue
        with open(entry.path, encoding='utf-8') as handle:
            for line in handle:
                parts = line.split()
                if len(parts) == 3 and parts[0].isdigit():
                    answers.setdefault((parts[1], parts[2]), int(parts[0]))
    return answers


# ─────────────────────────── сбор в очередь ──────────────────────

def _collected_path(config):
    return os.path.join(config['SPOOL_DIR'], 'collected.json')


def load_collected(config):
    try:
        with open(_collected_path(config), encoding='utf-8') as handle:
            return json.load(handle)
    except (OSError, ValueError):
        # Потерянный список не страшен: CRM узнаёт повтор по идентификатору
        return {}


def write_json(path, data):
    with open(path + '.tmp', 'w', encoding='utf-8') as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.replace(path + '.tmp', path)


def collect(config, days=None):
    """Кладёт в очередь завершённые звонки, которых там ещё не было. Возвращает их число."""
    days = days or crm_pbx._int(config['LOOKBACK_DAYS']) or 3
    # Сначала список идущих разговоров, потом журнал. Строка о сотруднике,
    # который не ответил, появляется сразу, а разговор с другим ещё идёт:
    # без этой сверки звонок ушёл бы в CRM пропущенным
    live = live_calls(config)
    collected = load_collected(config)
    answers = read_answers(config, days)
    folder = crm_pbx.spool(config, 'queue')
    added = 0
    for linkedid, rows in read_cdr(config, days).items():
        if linkedid in collected or linkedid in live or min(row['age'] for row in rows) < SETTLE_SEC:
            continue
        if not re.fullmatch(r'[A-Za-z0-9._:-]{1,64}', linkedid):
            continue
        call = build_call(config, rows, answers)
        if call:
            target = os.path.join(folder, f'{linkedid}.json')
            write_json(target, call)
            # Возраст файла — конец разговора: очередь идёт по порядку звонков
            # и не выдерживает паузу, которую уже выдержали здесь
            ended = time.time() - min(row['age'] for row in rows)
            os.utime(target, (ended, ended))
            added += 1
        collected[linkedid] = int(time.time())

    border = time.time() - (days + 2) * 86400
    write_json(_collected_path(config), {key: at for key, at in collected.items() if at > border})
    return added


def beat(config, queued, error='', force=False):
    """Сигнал «на связи» вместе со списком внутренних номеров."""
    extra = {}
    try:
        extra['extensions'] = read_extensions(config)
    except (OSError, ValueError, subprocess.SubprocessError) as problem:
        # Без списка CRM обойдётся: номер можно вписать руками
        log(f'Список внутренних номеров не прочитан: {problem}')
    return crm_pbx.heartbeat(config, queued, force=force, extra_error=error, extra=extra)


def run(config, days=None):
    if not config['CRM_URL'] or not config['CRM_API_KEY']:
        log(f'Не заданы CRM_URL и CRM_API_KEY в {crm_pbx.CONFIG_PATH}')
        return 1
    lock = crm_pbx._lock(config)
    if lock is False:
        return 0  # предыдущий запуск ещё работает
    try:
        error = ''
        try:
            collect(config, days)
        except (OSError, ValueError, subprocess.SubprocessError) as problem:
            # Уже собранное всё равно отправляем, а о поломке сообщаем в CRM
            error = f'звонки не собраны: {problem}'[:200]
            log(error)
        queued = crm_pbx.upload_queue(config)
        beat(config, queued, error)
        crm_pbx.cleanup(config)
    finally:
        if lock:
            lock.close()
    return 0


# ─────────────────────────── Asterisk (AMI) ──────────────────────

class Ami:
    """Соединение с Asterisk Manager Interface: только чтение событий."""

    def __init__(self, config, events):
        address = (config['AMI_HOST'], int(config['AMI_PORT']))
        self.socket = socket.create_connection(address, timeout=10)
        self.buffer = b''
        try:
            self._receive(b'\r\n')  # приветствие
            self.send(Action='Login', Username=config['AMI_USER'], Secret=config['AMI_SECRET'],
                      Events='call' if events else 'off')
            answer = self.read()
            if answer.get('Response') != 'Success':
                raise OSError(f'Asterisk не принял вход AMI: {answer.get("Message", "нет ответа")}')
        except Exception:
            self.close()
            raise

    def send(self, **fields):
        text = ''.join(f'{key}: {value}\r\n' for key, value in fields.items())
        self.socket.sendall((text + '\r\n').encode('utf-8'))

    def _receive(self, separator):
        while separator not in self.buffer:
            chunk = self.socket.recv(65536)
            if not chunk:
                raise ConnectionError('Asterisk закрыл соединение AMI')
            self.buffer += chunk
        message, self.buffer = self.buffer.split(separator, 1)
        return message.decode('utf-8', 'replace')

    def read(self):
        """Следующее сообщение. Прерванное таймаутом чтение продолжается с того же места."""
        fields = {}
        for line in self._receive(b'\r\n\r\n').split('\r\n'):
            key, _, value = line.partition(':')
            fields[key.strip()] = value.strip()
        return fields

    def close(self):
        self.socket.close()


def live_calls(config):
    """``linkedid`` разговоров, которые идут прямо сейчас."""
    ami = Ami(config, events=False)
    try:
        ami.send(Action='CoreShowChannels')
        found = set()
        while True:
            message = ami.read()
            if message.get('Response') == 'Error':
                raise OSError(f'Asterisk не показал каналы: {message.get("Message")}')
            if message.get('Event') == 'CoreShowChannel':
                found.add(message.get('Linkedid'))
            elif message.get('Event') == 'CoreShowChannelsComplete':
                return found
    finally:
        ami.close()


class CallWatcher:
    """
    События Asterisk → события для CRM.

    Следим только за вызовом сотрудника: начал звонить, ответил, закончил.
    Очередь может звонить сразу нескольким — у каждого своё окно, и у тех,
    кто не ответил, оно закроется.
    """

    def __init__(self, config, emit, answered):
        self.config, self.emit, self.answered = config, emit, answered
        self.ringing = {}  # канал сотрудника → что о нём сообщили

    def handle(self, message):
        event = message.get('Event')
        if event == 'DialEnd' and message.get('DialStatus') == 'ANSWER':
            self.answered(message.get('DestLinkedid') or message.get('Linkedid', ''),
                          message.get('DestChannel', ''))
        if event == 'DialBegin':
            found = party(self.config, message.get('DestChannel'))
            # Номер клиента. Если звонит сотрудник сотруднику, его здесь нет
            phone = next((message[key] for key in ('CallerIDNum', 'ConnectedLineNum')
                          if is_client_number(message.get(key))), '')
            if found and found[0] == 'ext' and phone:
                call = {'call_id': message.get('DestLinkedid') or message.get('Linkedid', ''),
                        'line': found[1], 'client_phone': clean_number(phone)}
                self.ringing[message.get('DestUniqueid')] = call
                self.emit('ringing', call)
        elif event == 'DialEnd' and message.get('DestUniqueid') in self.ringing:
            if message.get('DialStatus') == 'ANSWER':
                self.emit('answered', self.ringing[message['DestUniqueid']])
            else:
                self.emit('ended', self.ringing.pop(message['DestUniqueid']))
        elif event == 'Hangup' and message.get('Uniqueid') in self.ringing:
            self.emit('ended', self.ringing.pop(message['Uniqueid']))


def send_events(config, pending):
    """
    Отправляет события в порядке поступления.

    Отдельный поток: пока CRM отвечает, чтение событий Asterisk не должно
    останавливаться. Не ушло — не повторяем: сам звонок с записью попадёт в
    CRM через ``run``, а запоздавшее окно только мешает.
    """
    while True:
        batch = [pending.get()]
        # Очередь звонит всем сразу: собираем одновременные события в один
        # запрос, чтобы не упереться в лимит ключа
        time.sleep(EVENT_BATCH_SEC)
        while not pending.empty() and len(batch) < 100:
            batch.append(pending.get())
        border = time.time() - EVENT_MAX_AGE
        fresh = [{'event': event, **call} for at, event, call in batch
                 if event == 'ended' or at > border]
        if not fresh:
            continue
        body = json.dumps({'events': fresh}).encode('utf-8')
        try:
            code, text = crm_pbx.post(config, '/api/calls/pbx/events/', body, 'application/json',
                                      timeout=EVENT_TIMEOUT)
            if code != 200:
                log(f'События не приняты ({code}): {text[:200]}')
        except StopRun as stop:
            log(f'События не отправлены: {stop}')


def events(config):
    """Слушает Asterisk без конца. Asterisk перезапустили — подключается снова."""
    if not config['CRM_URL'] or not config['CRM_API_KEY']:
        log(f'Не заданы CRM_URL и CRM_API_KEY в {crm_pbx.CONFIG_PATH}')
        return 1  # systemd запустит снова и подхватит вписанный ключ
    pending = queue.Queue(maxsize=200)
    threading.Thread(target=send_events, args=(config, pending), daemon=True).start()

    def emit(event, call):
        try:
            pending.put_nowait((time.time(), event, dict(call)))
        except queue.Full:
            log('CRM не успевает принимать события, часть пропущена')

    while True:
        ami = None
        try:
            ami = Ami(config, events=True)
            log('Подключён к Asterisk, жду звонков')
            watcher = CallWatcher(
                config, emit, lambda linkedid, channel: note_answer(config, linkedid, channel))
            while True:
                try:
                    watcher.handle(ami.read())
                except socket.timeout:
                    ami.send(Action='Ping')  # тишина или обрыв — покажет ответ
        except OSError as error:
            log(f'Связь с Asterisk: {error}. Повтор через 5 с')
        finally:
            if ami:
                ami.close()
        time.sleep(5)


# ─────────────────────────── проверка ────────────────────────────

def status(config):
    """Что скрипт видит прямо сейчас — для проверки после установки."""
    report = {}
    try:
        report['calls_in_journal_1d'] = len(read_cdr(config, 1))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        report['journal_error'] = str(error)
    try:
        report['live_calls'] = len(live_calls(config))
    except OSError as error:
        report['ami_error'] = str(error)
    report['lines'], report['lines_error'] = crm_pbx.read_lines(config)
    for name in ('queue', 'failed'):
        folder = crm_pbx.spool(config, name)
        report[name] = sum(1 for entry in os.scandir(folder) if entry.name.endswith('.json'))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if 'journal_error' in report or 'ami_error' in report else 0


def check(config):
    """
    Проверка подключения по шагам, понятная без знания Asterisk.

    Доходит до конца, даже если что-то не работает: лучше увидеть сразу
    все поломки. Сигнал в CRM при этом отправляется настоящий, поэтому АТС
    сразу появляется в настройках, на вкладке «Телефония».
    """
    failed = []

    def step(title, action):
        try:
            good, note = action()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as problem:
            good, note = False, str(problem)
        mark = {True: ' ОК ', False: 'НЕТ ', None: ' !  '}[good]
        print(f'[{mark}] {title}: {note}', flush=True)
        if good is False:
            failed.append(title)

    def journal():
        calls = read_cdr(config, 7)
        note = f'звонков за неделю — {len(calls)}'
        return True, note if calls else note + ' (для новой АТС это нормально)'

    def extensions():
        found = read_extensions(config)
        listed = ', '.join(f'{item["number"]} {item["name"]}'.strip() for item in found[:20])
        return (True, listed) if found else (None, 'пока не заведены')

    def lines():
        if not config['TRUNK']:
            return None, 'TRUNK не указан — CRM не узнает об отключении линии'
        found, error = crm_pbx.read_lines(config)
        if error:
            return False, error
        if not found:
            return None, (f'{config["TRUNK"]} — связь с оператором не проверяется: '
                          'в настройках транка поставьте Qualify Frequency 60')
        state = found[0]
        return state['connected'], f'{state["line"]} — {state["state"]}'

    def recordings():
        folder = config['MONITOR_DIR']
        if not os.access(folder, os.R_OK | os.X_OK):
            return False, f'нет доступа к {folder}'
        talks = [rows for rows in read_cdr(config, 7).values()
                 if (build_call(config, rows) or {}).get('talk_sec')]
        if not talks:
            return None, 'разговоров ещё не было — проверьте после первого звонка'
        recorded = sum(1 for rows in talks if find_recording(config, rows))
        return (recorded == len(talks) or (None if recorded else False),
                f'есть у {recorded} из {len(talks)} разговоров за неделю')

    def crm():
        if not config['CRM_URL'] or not config['CRM_API_KEY']:
            return False, f'не заданы CRM_URL и CRM_API_KEY в {crm_pbx.CONFIG_PATH}'
        problem = beat(config, 0, force=True)
        return not problem, problem or f'{config["CRM_URL"]} принимает ключ'

    def services():
        states = subprocess.run(
            ['systemctl', 'is-active', 'crm-pbx.timer', 'crm-pbx-events.service'],
            capture_output=True, text=True, timeout=20).stdout.split()
        return states == ['active', 'active'], ', '.join(states)

    step('Журнал звонков', journal)
    step('Внутренние номера', extensions)
    step('События Asterisk', lambda: (True, f'идёт разговоров — {len(live_calls(config))}'))
    step('Линия оператора', lines)
    step('Записи разговоров', recordings)
    step('Сжатие в MP3', lambda: (True, 'lame') if os.path.isfile(config['LAME'])
         else (None, 'нет lame — записи уйдут в WAV'))
    step('Связь с CRM', crm)
    step('Службы', services)
    print('\nВсё готово.' if not failed else f'\nНе работает: {", ".join(failed)}.')
    return 1 if failed else 0


def main(argv):
    command = argv[1] if len(argv) > 1 else ''
    if command not in ('run', 'events', 'status', 'check'):
        print('Использование: crm-pbx check | crm-pbx run [дней] | crm-pbx events | crm-pbx status')
        return 2
    config = load_config()
    os.makedirs(config['SPOOL_DIR'], exist_ok=True)
    if command == 'run':
        return run(config, int(argv[2]) if len(argv) > 2 else None)
    if command == 'events':
        return events(config)
    if command == 'check':
        return check(config)
    return status(config)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
