#!/bin/bash
# Отправка звонков из FreePBX в CRM: установка и обновление.
#
# Обычно запускается со своего компьютера через deploy.sh. Вручную, на сервере
# FreePBX, из папки pbx/freepbx:
#
#   sudo CRM_API_KEY=… ./install.sh [--trunk имя] [--crm-url адрес] [--company-number номер]
#
# Ключ передаётся переменной, а не параметром: параметры видны в списке
# процессов любому пользователю сервера.
#
# Ничего во FreePBX не меняет, кроме одного: добавляет в manager_custom.conf
# учётную запись AMI, которой можно только читать события и только с этого же
# сервера. Повторный запуск обновляет скрипт и сохраняет настройки.
set -euo pipefail
cd "$(dirname "$0")"

trunk="" crm_url="" company_number=""
while [ $# -gt 0 ]; do
    case "$1" in
        --trunk) trunk="${2:?после --trunk нужно имя}"; shift ;;
        --crm-url) crm_url="${2:?после --crm-url нужен адрес}"; shift ;;
        --company-number) company_number="${2:?после --company-number нужен номер}"; shift ;;
        *) echo "Неизвестный параметр: $1"; exit 2 ;;
    esac
    shift
done
[ "$(id -u)" = 0 ] || { echo "Нужны права root: sudo $0"; exit 1; }
[ -e /etc/freepbx.conf ] || { echo "Это не FreePBX: нет /etc/freepbx.conf"; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 7))' \
    || { echo "Нужен Python 3.7 или новее"; exit 1; }
if ! command -v lame >/dev/null; then
    echo "== lame (сжатие записей в MP3)"
    { apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq lame >/dev/null; } \
        || echo "   не установлен: записи будут уходить в WAV, в шесть раз тяжелее"
fi

echo "== Скрипт"
install -d -m 755 /usr/local/lib/crm-pbx
install -m 644 ../crm_pbx.py /usr/local/lib/crm-pbx/crm_pbx.py
install -m 755 crm_freepbx.py /usr/local/lib/crm-pbx/crm_freepbx.py
ln -sfn /usr/local/lib/crm-pbx/crm_freepbx.py /usr/local/bin/crm-pbx
for d in "" /queue /sent /failed /audio; do
    install -d -o asterisk -g asterisk -m 750 "/var/spool/crm-pbx$d"
done
install -d -o root -g asterisk -m 750 /etc/crm-pbx
conf=/etc/crm-pbx/crm-pbx.conf
[ -f "$conf" ] || install -o root -g asterisk -m 640 crm-pbx.conf.example "$conf"

# Значения из параметров. Файл переписываем на месте, чтобы не сбить права;
# python, а не sed: в ключе и адресе бывают символы, особые для sed
CONF="$conf" CRM_URL="$crm_url" CRM_API_KEY="${CRM_API_KEY:-}" TRUNK="$trunk" \
COMPANY_NUMBER="$company_number" python3 - <<'PY'
import os
path = os.environ['CONF']
lines = open(path, encoding='utf-8').read().splitlines()
for name in ('CRM_URL', 'CRM_API_KEY', 'TRUNK', 'COMPANY_NUMBER'):
    value = os.environ[name].strip()
    if value:
        at = next((i for i, line in enumerate(lines) if line.startswith(name + '=')), len(lines))
        lines[at:at + 1] = [f'{name}={value}']
with open(path, 'w', encoding='utf-8') as handle:
    handle.write('\n'.join(lines) + '\n')
PY

if [ ! -f /etc/crm-pbx/mysql.cnf ]; then
    echo "== Чтение журнала звонков"
    password=$(openssl rand -hex 20)
    client=$(command -v mysql || command -v mariadb)
    # Только чтение: таблица звонков и два столбца списка внутренних номеров
    "$client" <<SQL
CREATE USER IF NOT EXISTS 'crm_pbx'@'localhost';
ALTER USER 'crm_pbx'@'localhost' IDENTIFIED BY '$password';
GRANT SELECT ON asteriskcdrdb.cdr TO 'crm_pbx'@'localhost';
GRANT SELECT (extension, name) ON asterisk.users TO 'crm_pbx'@'localhost';
SQL
    install -o root -g asterisk -m 640 /dev/null /etc/crm-pbx/mysql.cnf
    printf '[client]\nuser=crm_pbx\npassword=%s\n' "$password" > /etc/crm-pbx/mysql.cnf
fi

if ! grep -q '^AMI_SECRET=' "$conf"; then
    echo "== Чтение событий Asterisk"
    custom=/etc/asterisk/manager_custom.conf
    if grep -qs '^\[crm-pbx\]' "$custom"; then
        echo "   В $custom уже есть [crm-pbx], а в $conf нет AMI_SECRET."
        echo "   Удалите этот раздел из $custom и запустите установку ещё раз."
        exit 1
    fi
    secret=$(openssl rand -hex 20)
    [ -f "$custom" ] || install -o asterisk -g asterisk -m 640 /dev/null "$custom"
    cat >> "$custom" <<AMI

[crm-pbx]
secret = $secret
deny = 0.0.0.0/0.0.0.0
permit = 127.0.0.1/255.255.255.255
read = call
write = reporting
AMI
    echo "AMI_SECRET=$secret" >> "$conf"
    asterisk -rx 'manager reload' >/dev/null
fi

echo "== Службы"
install -m 644 systemd/crm-pbx.service systemd/crm-pbx.timer systemd/crm-pbx-events.service \
    /etc/systemd/system/
systemctl daemon-reload
systemctl enable --quiet crm-pbx.timer crm-pbx-events.service
systemctl restart crm-pbx.timer crm-pbx-events.service

echo "== Проверка"
result=0
runuser -u asterisk -- /usr/local/bin/crm-pbx check || result=$?
echo "Повторить:  sudo -u asterisk crm-pbx check"
echo "Журнал:     journalctl -u crm-pbx -u crm-pbx-events -n 50"
exit "$result"
