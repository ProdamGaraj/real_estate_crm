#!/usr/bin/env python3
"""
Мост между офисной АТС (Asterisk) и CRM.

Что делает. После каждого звонка диалплан Asterisk вызывает
``crm-pbx enqueue ...``: данные звонка ложатся в очередь на диске. Раз в
минуту таймер systemd запускает ``crm-pbx upload``: он сжимает запись в
MP3, отправляет звонок в CRM и раз в несколько минут сообщает, какие
телефоны подключены к АТС.

Почему очередь на диске, а не отправка прямо из диалплана. Интернет в
офисе пропадает, CRM обновляется, сервер перезагружают. Звонок,
отправленный «сразу», в такой момент потерялся бы. Из очереди он уйдёт,
когда связь вернётся, а повторная отправка уже доставленного звонка в CRM
ничего не удваивает: звонок узнаётся по идентификатору.

Только стандартная библиотека Python: на компьютере АТС ничего, кроме
пакетов Ubuntu, ставить не нужно. Для MP3 нужен пакет ``lame``; без него
запись уходит в WAV, в шесть раз тяжелее.

Настройки — ``/etc/crm-pbx/crm-pbx.conf`` (пример рядом с этим файлом).
"""

import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone

CONFIG_PATH = os.environ.get('CRM_PBX_CONFIG', '/etc/crm-pbx/crm-pbx.conf')

DEFAULTS = {
    'CRM_URL': '',
    'CRM_API_KEY': '',
    'SPOOL_DIR': '/var/spool/crm-pbx',
    'MONITOR_DIR': '/var/spool/asterisk/monitor',
    'KEEP_DAYS': '30',
    'HEARTBEAT_SEC': '300',
    'LAME': '/usr/bin/lame',
    'ASTERISK': '/usr/sbin/asterisk',
    # Имя линии оператора в pjsip.conf. Пусто — АТС с телефонами по Bluetooth
    'TRUNK': '',
    # freepbx — звонки берёт из FreePBX скрипт freepbx/crm_freepbx.py.
    # Пусто — их кладёт в очередь наш диалплан
    'SOURCE': '',
}

USER_AGENT = 'crm-pbx/1.0'
# Asterisk закрывает файл записи сразу после отбоя, но не в ту же
# миллисекунду. Звонок моложе этого возраста не трогаем: иначе отправили
# бы недописанный файл
SETTLE_SEC = 10
# Запись короче — пустая: звонок не состоялся, в файле только заголовок
MIN_RECORDING_BYTES = 1024
REQUEST_TIMEOUT = 120

# Поля звонка, нужные только самой АТС: в CRM не отправляются
LOCAL_FIELDS = ('recording_file', 'keep_recording')

# Что Asterisk пишет в DIALSTATUS → состояние звонка в CRM
DIAL_STATUSES = {
    'ANSWER': 'answered',
    'NOANSWER': 'no_answer',
    'BUSY': 'busy',
    'CANCEL': 'canceled',
}


def log(message):
    """В журнал systemd: всё, что напечатано, видно в journalctl."""
    print(message, flush=True)


# ─────────────────────────── настройки ───────────────────────────

def load_config(path=CONFIG_PATH):
    """
    Файл вида ``КЛЮЧ=значение``. Пустые строки и строки с # пропускаются.

    Формат намеренно простой: файл правят руками на месте, и ошибиться в
    нём должно быть трудно.
    """
    config = dict(DEFAULTS)
    try:
        with open(path, encoding='utf-8') as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, value = line.split('=', 1)
                config[key.strip()] = value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return config


def spool(config, name):
    path = os.path.join(config['SPOOL_DIR'], name)
    os.makedirs(path, exist_ok=True)
    return path


# ─────────────────────────── enqueue ─────────────────────────────

def _iso(epoch):
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _int(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def build_record(args):
    """
    Звонок в том виде, в каком его ждёт CRM.

    ``args`` — пары из диалплана (см. ``crm-hangup`` в extensions.conf).
    Пустые значения нормальны: у недозвона нет времени разговора, у
    скрытого номера нет номера.
    """
    start = _int(args.get('start'))
    end = _int(args.get('end')) or start
    talk = _int(args.get('answered'))
    direction = 'in' if args.get('direction') == 'in' else 'out'

    status = DIAL_STATUSES.get(args.get('dialstatus', ''), 'failed')
    if talk > 0:
        status = 'answered'
    elif status == 'canceled' and direction == 'in':
        # Клиент положил трубку, пока у менеджера звонило, — для отдела
        # продаж это пропущенный звонок, а не «отменён»
        status = 'no_answer'

    return {
        'call_id': args.get('id', ''),
        'direction': direction,
        'status': status,
        'client_phone': args.get('peer', ''),
        'line': args.get('line', ''),
        'line_number': args.get('sim', ''),
        'started_at': _iso(start),
        'answered_at': _iso(end - talk) if talk else None,
        'ended_at': _iso(end),
        'duration_sec': max(0, end - start),
        'talk_sec': talk,
        # Только имя файла: путь собирается из настроек, а не из того,
        # что пришло из диалплана
        'recording_file': os.path.basename(args.get('file', '')),
    }


def enqueue(config, argv):
    args = {}
    for item in argv:
        if '=' in item:
            key, value = item.split('=', 1)
            args[key] = value
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,64}', args.get('id', '')):
        log(f'enqueue: нет идентификатора звонка, пропускаю: {argv}')
        return 1

    record = build_record(args)
    queue = spool(config, 'queue')
    target = os.path.join(queue, f'{record["call_id"]}.json')
    temporary = target + '.tmp'
    # Через временный файл: загрузчик не должен увидеть половину записи
    with open(temporary, 'w', encoding='utf-8') as handle:
        json.dump(record, handle, ensure_ascii=False)
    os.replace(temporary, target)
    return 0


# ─────────────────────────── отправка ────────────────────────────

class StopRun(Exception):
    """Дальше в этом запуске отправлять бессмысленно: нет связи или ключ не принят."""


def encode_multipart(fields, file_field=None):
    """Тело multipart/form-data без сторонних библиотек."""
    boundary = uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        if value is None:
            continue
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f'{value}\r\n'.encode('utf-8'))
    if file_field:
        name, filename, content_type, content = file_field
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
            f'filename="{filename}"\r\nContent-Type: {content_type}\r\n\r\n'.encode('utf-8'))
        chunks.append(content)
        chunks.append(b'\r\n')
    chunks.append(f'--{boundary}--\r\n'.encode('utf-8'))
    return b''.join(chunks), f'multipart/form-data; boundary={boundary}'


def post(config, path, body, content_type, timeout=REQUEST_TIMEOUT):
    """POST в CRM. Возвращает (код ответа, текст ответа); сетевую ошибку — StopRun."""
    url = config['CRM_URL'].rstrip('/') + path
    request = urllib.request.Request(url, data=body, method='POST', headers={
        'Content-Type': content_type,
        'X-API-Key': config['CRM_API_KEY'],
        'User-Agent': USER_AGENT,
    })
    context = ssl.create_default_context() if url.startswith('https') else None
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            return response.status, response.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read().decode('utf-8', 'replace')
    except (urllib.error.URLError, OSError) as error:
        raise StopRun(f'CRM недоступна: {error}') from error


def prepare_audio(config, record):
    """
    Файл записи к отправке: (имя, тип, путь) или None.

    Недозвон отправляется без записи: в файле только тишина или гудки.
    WAV сжимается в MP3 — в шесть раз меньше, а браузер играет его везде.
    Частота 16 кГц: MP3 с 8 кГц формально существует, но играется не всеми
    браузерами.
    """
    name = record.get('recording_file')
    if not name or record['talk_sec'] <= 0:
        return None
    wav = os.path.join(config['MONITOR_DIR'], name)
    if not os.path.isfile(wav) or os.path.getsize(wav) < MIN_RECORDING_BYTES:
        return None

    lame = config['LAME']
    if lame and os.path.isfile(lame):
        mp3 = os.path.join(spool(config, 'audio'), f'{record["call_id"]}.mp3')
        if not os.path.isfile(mp3):
            result = subprocess.run(
                [lame, '--quiet', '-m', 'm', '--resample', '16', '-b', '16', wav, mp3 + '.tmp'],
                capture_output=True, timeout=600)
            if result.returncode != 0:
                log(f'{record["call_id"]}: lame не сжал запись, отправляю WAV')
                return (name, 'audio/wav', wav)
            os.replace(mp3 + '.tmp', mp3)
        return (f'{record["call_id"]}.mp3', 'audio/mpeg', mp3)
    return (name, 'audio/wav', wav)


def send_call(config, path):
    """
    Отправляет один звонок из очереди.

    Возвращает ``'sent'`` или ``'failed'``; при отсутствии связи или
    непринятом ключе бросает StopRun — звонок остаётся в очереди.
    """
    with open(path, encoding='utf-8') as handle:
        record = json.load(handle)

    audio = prepare_audio(config, record)
    fields = {key: value for key, value in record.items() if key not in LOCAL_FIELDS}
    file_field = None
    if audio:
        filename, content_type, audio_path = audio
        with open(audio_path, 'rb') as handle:
            file_field = ('recording', filename, content_type, handle.read())

    body, content_type = encode_multipart(fields, file_field)
    code, text = post(config, '/api/calls/pbx/', body, content_type)

    if code in (200, 201):
        return 'sent'
    if code in (400, 413):
        # Данные или файл CRM не примет никогда — повторять незачем.
        # Звонок откладывается в failed/ вместе с причиной для разбора
        log(f'{record["call_id"]}: CRM отказала ({code}): {text[:300]}')
        return 'failed'
    if code in (401, 403):
        raise StopRun(f'CRM не приняла ключ ({code}): {text[:200]}. Проверьте CRM_API_KEY '
                      f'и разрешение «Загрузка звонков с АТС».')
    raise StopRun(f'CRM ответила {code}, повторю позже: {text[:200]}')


def archive(config, path, outcome):
    """Звонок обработан: убрать из очереди, лишнее удалить, остальное сохранить на время."""
    with open(path, encoding='utf-8') as handle:
        record = json.load(handle)
    call_id = record['call_id']
    target_dir = spool(config, 'sent' if outcome == 'sent' else 'failed')

    mp3 = os.path.join(spool(config, 'audio'), f'{call_id}.mp3')
    wav_name = record.get('recording_file')
    wav = os.path.join(config['MONITOR_DIR'], wav_name) if wav_name else None

    if record.get('keep_recording'):
        # Запись принадлежит FreePBX: её показывает и удаляет по сроку он сам.
        # Убираем только сжатую копию, а при отказе CRM оставляем её для разбора
        if os.path.isfile(mp3) and outcome == 'sent':
            os.remove(mp3)
    elif os.path.isfile(mp3):
        shutil.move(mp3, os.path.join(target_dir, f'{call_id}.mp3'))
        if wav and os.path.isfile(wav):
            os.remove(wav)
    elif wav and os.path.isfile(wav):
        if outcome == 'sent' and record['talk_sec'] <= 0:
            os.remove(wav)  # недозвон: в файле нечего хранить
        else:
            shutil.move(wav, os.path.join(target_dir, wav_name))
    shutil.move(path, os.path.join(target_dir, f'{call_id}.json'))


def upload_queue(config):
    """Отправляет всё, что накопилось. Возвращает число оставшихся в очереди."""
    queue = spool(config, 'queue')
    now = time.time()
    pending = sorted(
        (entry for entry in os.scandir(queue) if entry.name.endswith('.json')),
        key=lambda entry: entry.stat().st_mtime,
    )
    sent = failed = 0
    try:
        for entry in pending:
            if now - entry.stat().st_mtime < SETTLE_SEC:
                continue
            outcome = send_call(config, entry.path)
            archive(config, entry.path, outcome)
            if outcome == 'sent':
                sent += 1
            else:
                failed += 1
    except StopRun as stop:
        log(str(stop))
    if sent or failed:
        log(f'Отправлено звонков: {sent}, отклонено CRM: {failed}')
    return sum(1 for entry in os.scandir(queue) if entry.name.endswith('.json'))


# ─────────────────────────── состояние линий ─────────────────────

def read_lines(config):
    """
    Через что АТС звонит и работает ли это: (линии, ошибка).

    С линией оператора — зарегистрирована ли она. Без неё — какие телефоны
    подключены по Bluetooth: ``ID  Address  Group  Adapter  Connected  State  SMS``.
    """
    try:
        if config['SOURCE'] == 'freepbx' and not config['TRUNK']:
            # Имя линии не указано: проверяем только, что Asterisk жив
            ask_asterisk(config, 'core show uptime')
            return [], ''
        if config['TRUNK']:
            registrations = ask_asterisk(config, 'pjsip show registrations')
            contacts = ask_asterisk(config, 'pjsip show contacts')
            return interpret_trunk(config['TRUNK'], registrations, contacts)
        return interpret_lines(ask_asterisk(config, 'mobile show devices'))
    except (OSError, subprocess.SubprocessError) as error:
        return [], f'Asterisk не отвечает: {error}'[:200]


def ask_asterisk(config, command):
    return subprocess.run(
        [config['ASTERISK'], '-rx', command],
        capture_output=True, text=True, timeout=20, check=True).stdout


def interpret_trunk(trunk, registrations, contacts):
    """
    Ответы Asterisk → (линии, ошибка) для линии оператора.

    Вход по логину: оператор должен принять регистрацию, иначе входящих нет.
    Вход по IP: регистрации не бывает, смотрим, отвечает ли сервер
    оператора на проверку связи (``qualify_frequency``).
    """
    for row in registrations.splitlines():
        found = re.match(rf'\s*{re.escape(trunk)}/\S+\s+\S+\s+(\w+)', row)
        if found:
            state = found.group(1)
            return [{'line': trunk, 'connected': state == 'Registered', 'state': state}], ''
    for row in contacts.splitlines():
        found = re.match(rf'\s*Contact:\s+{re.escape(trunk)}/\S+\s+\S+\s+(\w+)', row)
        if found:
            state = found.group(1)
            if state == 'NonQual':
                # Проверка связи выключена или ещё не прошла: о линии ничего не
                # известно. Сказать «не на связи» — значит поднять ложную тревогу.
                return [], ''
            return [{'line': trunk, 'connected': state == 'Avail', 'state': state}], ''
    return [], f'линия оператора {trunk} не настроена: проверьте pjsip.conf'


def interpret_lines(output):
    """
    Ответ Asterisk → (линии, ошибка).

    Пустой список — не «всё хорошо», а поломка. Если не найден ни один
    Bluetooth-адаптер, Asterisk не загружает модуль телефонов и на запрос
    отвечает «No such command», причём с кодом 0. Без этой проверки CRM
    видела бы АТС на связи, а звонки при этом не шли бы через неё вовсе.
    """
    if 'No such command' in output:
        return [], 'модуль Bluetooth не загружен: Asterisk не нашёл ни одного адаптера'
    lines = parse_lines(output)
    if not lines:
        return [], 'к АТС не подключено ни одной линии: проверьте chan_mobile.conf'
    return lines, ''


def parse_lines(output):
    lines = []
    for row in output.splitlines():
        parts = row.split()
        if len(parts) < 6 or parts[0] == 'ID' or not re.fullmatch(r'[0-9A-Fa-f:]{17}', parts[1]):
            continue
        lines.append({'line': parts[0], 'connected': parts[4] == 'Yes', 'state': parts[5]})
    return lines


def heartbeat(config, queued, force=False, extra_error='', extra=None):
    """
    Раз в HEARTBEAT_SEC: «АТС на связи» и состояние линий.

    Возвращает причину, если CRM сигнал не приняла, иначе пустую строку.
    """
    marker = os.path.join(config['SPOOL_DIR'], 'last-heartbeat')
    interval = _int(config['HEARTBEAT_SEC']) or 300
    try:
        if not force and time.time() - os.path.getmtime(marker) < interval:
            return ''
    except OSError:
        pass

    lines, error = read_lines(config)
    error = '; '.join(filter(None, (extra_error, error)))[:200]
    payload = {'lines': lines, 'queued': queued, **(extra or {})}
    if error:
        payload['error'] = error
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    try:
        code, text = post(config, '/api/calls/pbx/heartbeat/', body, 'application/json')
    except StopRun as stop:
        log(str(stop))
        return str(stop)
    if code == 200:
        with open(marker, 'w', encoding='utf-8') as handle:
            handle.write(datetime.now(timezone.utc).isoformat())
    else:
        problem = f'Состояние линий не принято ({code}): {text[:200]}'
        log(problem)
        return problem
    return ''


def cleanup(config):
    """Отправленное храним KEEP_DAYS дней — на случай разбора, потом удаляем."""
    keep = (_int(config['KEEP_DAYS']) or 30) * 86400
    border = time.time() - keep
    for entry in os.scandir(spool(config, 'sent')):
        if entry.is_file() and entry.stat().st_mtime < border:
            os.remove(entry.path)


def upload(config):
    if not config['CRM_URL'] or not config['CRM_API_KEY']:
        log(f'Не заданы CRM_URL и CRM_API_KEY в {CONFIG_PATH}')
        return 1

    lock = _lock(config)
    if lock is False:
        return 0  # предыдущий запуск ещё работает
    try:
        queued = upload_queue(config)
        heartbeat(config, queued)
        cleanup(config)
    finally:
        if lock:
            lock.close()
    return 0


def _lock(config):
    """Не даём двум запускам отправлять одно и то же одновременно."""
    try:
        import fcntl
    except ImportError:  # Windows, где гоняют тесты
        return None
    handle = open(os.path.join(config['SPOOL_DIR'], '.lock'), 'w')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    return handle


def main(argv):
    if len(argv) < 2 or argv[1] not in ('enqueue', 'upload', 'status'):
        print('Использование: crm-pbx enqueue ключ=значение ... | crm-pbx upload | crm-pbx status')
        return 2
    config = load_config()
    os.makedirs(config['SPOOL_DIR'], exist_ok=True)
    if argv[1] == 'enqueue':
        return enqueue(config, argv[2:])
    if argv[1] == 'upload':
        return upload(config)
    # status: что видит АТС прямо сейчас — для проверки после установки
    lines, error = read_lines(config)
    queue = spool(config, 'queue')
    print(json.dumps({
        'lines': lines,
        'error': error,
        'queued': sum(1 for e in os.scandir(queue) if e.name.endswith('.json')),
        'failed': sum(1 for e in os.scandir(spool(config, 'failed')) if e.name.endswith('.json')),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
