#!/bin/bash
# Установка АТС с отправкой звонков в CRM (Ubuntu 24.04).
#
# Запуск из папки pbx репозитория:
#   sudo ./install.sh --domain pbx.dvgroup.uz --trunk-ip <IP оператора>
#       сервер в интернете с линией оператора (SIP)
#   sudo ./install.sh --bluetooth
#       компьютер в офисе с телефонами по Bluetooth
#
# Повторный запуск безопасен: общий диалплан и скрипты обновляются, а
# настройки (линии, учётные записи, пароли, ключ CRM) остаются.
set -euo pipefail
cd "$(dirname "$0")"

mode=server domain="" trunk_ips=()
while [ $# -gt 0 ]; do
    case "$1" in
        --bluetooth) mode=bluetooth ;;
        --domain) domain="${2:?после --domain нужен адрес}"; shift ;;
        --trunk-ip) trunk_ips+=("${2:?после --trunk-ip нужен IP}"); shift ;;
        *) echo "Неизвестный параметр: $1"; exit 2 ;;
    esac
    shift
done
[ "$(id -u)" = 0 ] || { echo "Нужны права root: sudo $0"; exit 1; }
if [ "$mode" = server ]; then
    [ -n "$domain" ] || domain=$(cat /etc/crm-pbx/domain 2>/dev/null || true)
    [ -n "$domain" ] || { echo "Укажите адрес АТС: --domain pbx.dvgroup.uz"; exit 2; }
fi

echo "== Пакеты"
packages="asterisk lame python3 openssl"
[ "$mode" = bluetooth ] && packages="$packages asterisk-mobile bluez"
[ "$mode" = server ] && packages="$packages fail2ban ufw certbot"
apt-get update -qq
# shellcheck disable=SC2086
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $packages >/dev/null

echo "== Скрипт отправки и очередь"
install -m 755 crm_pbx.py /usr/local/bin/crm-pbx
install -d -o asterisk -g asterisk -m 750 /var/spool/crm-pbx
for d in queue sent failed audio; do
    install -d -o asterisk -g asterisk -m 750 "/var/spool/crm-pbx/$d"
done
install -d -o root -g asterisk -m 750 /etc/crm-pbx
if [ ! -f /etc/crm-pbx/crm-pbx.conf ]; then
    install -o root -g asterisk -m 640 crm-pbx.conf.example /etc/crm-pbx/crm-pbx.conf
    [ "$mode" = server ] && sed -i 's/^TRUNK=$/TRUNK=skyline/' /etc/crm-pbx/crm-pbx.conf
    echo "   создан /etc/crm-pbx/crm-pbx.conf — впишите CRM_API_KEY"
fi

echo "== Диалплан"
stamp=$(date +%Y%m%d-%H%M%S)
if [ -f /etc/asterisk/extensions.conf ] && ! cmp -s asterisk/extensions.conf /etc/asterisk/extensions.conf; then
    cp /etc/asterisk/extensions.conf "/etc/asterisk/extensions.conf.bak-$stamp"
fi
install -o asterisk -g asterisk -m 640 asterisk/extensions.conf /etc/asterisk/extensions.conf

# Настройки ставим из примера, только если там ещё образец пакета
# (в нём нет пометки crm-pbx). Свои правки не затираются никогда
place() {
    local source="$1" target="/etc/asterisk/$2"
    if [ -f "$target" ] && grep -q 'crm-pbx' "$target"; then
        return
    fi
    [ -f "$target" ] && mv "$target" "$target.dist-$stamp"
    install -o asterisk -g asterisk -m 640 "asterisk/$source" "$target"
    echo "   создан $target из примера — заполните"
}
if [ "$mode" = server ]; then
    place crm-lines-server.conf.example crm-lines.conf
    place pjsip-server.conf.example pjsip.conf
else
    place crm-lines.conf.example crm-lines.conf
    place pjsip.conf.example pjsip.conf
    place chan_mobile.conf.example chan_mobile.conf
fi

if [ "$mode" = bluetooth ]; then
    echo "== Bluetooth"
    # chan_mobile регистрирует свою службу через старый сокет SDP (/var/run/sdp),
    # который bluetoothd открывает только в режиме совместимости
    mkdir -p /etc/systemd/system/bluetooth.service.d
    cat > /etc/systemd/system/bluetooth.service.d/crm-pbx.conf <<'EOT'
[Service]
ExecStart=
ExecStart=/usr/libexec/bluetooth/bluetoothd --compat
ExecStartPost=/bin/sh -c 'sleep 1; chmod 666 /var/run/sdp || true'
EOT
    # chan_mobile открывает сырые сокеты HCI и SCO: Asterisk работает от
    # пользователя asterisk, и без этих прав телефоны к нему не подключатся
    mkdir -p /etc/systemd/system/asterisk.service.d
    cat > /etc/systemd/system/asterisk.service.d/crm-pbx.conf <<'EOT'
[Service]
AmbientCapabilities=CAP_NET_RAW CAP_NET_ADMIN
EOT
else
    echo "== Сервер: менеджеры, сертификат, защита"
    echo "$domain" > /etc/crm-pbx/domain
    install -m 755 manager.sh /usr/local/bin/crm-pbx-manager
    # Файл должен существовать всегда: без него Asterisk не прочитает pjsip.conf
    [ -f /etc/asterisk/pjsip_managers.conf ] || \
        install -o asterisk -g asterisk -m 640 /dev/null /etc/asterisk/pjsip_managers.conf

    # Старые модули телефонии не нужны, а chan_sip занимает порт оператора 5060
    for module in chan_sip chan_iax2 chan_skinny chan_unistim chan_mgcp; do
        grep -q "^noload = $module.so" /etc/asterisk/modules.conf || \
            sed -i "/^\[modules\]/a noload = $module.so" /etc/asterisk/modules.conf
    done

    # Голос: узкий диапазон портов — столько же открываем в файрволе
    if ! grep -q 'crm-pbx' /etc/asterisk/rtp.conf 2>/dev/null; then
        [ -f /etc/asterisk/rtp.conf ] && mv /etc/asterisk/rtp.conf "/etc/asterisk/rtp.conf.dist-$stamp"
        printf '; crm-pbx\n[general]\nrtpstart=10000\nrtpend=10199\n' > /etc/asterisk/rtp.conf
    fi

    # Сертификат: пароли и разговоры между софтфоном и АТС идут шифрованно
    install -d -o root -g asterisk -m 750 /etc/asterisk/keys
    mkdir -p /etc/letsencrypt/renewal-hooks/deploy
    cat > /etc/letsencrypt/renewal-hooks/deploy/crm-pbx <<'EOT'
#!/bin/sh
# После продления: отдать сертификат Asterisk и перезапустить его, когда
# закончатся идущие разговоры
live="/etc/letsencrypt/live/$(cat /etc/crm-pbx/domain)"
install -o root -g asterisk -m 640 "$live/fullchain.pem" "$live/privkey.pem" /etc/asterisk/keys/
if systemctl is-active --quiet asterisk; then
    asterisk -rx 'core restart when convenient' >/dev/null
fi
EOT
    chmod 755 /etc/letsencrypt/renewal-hooks/deploy/crm-pbx

    # Файрвол. SSH разрешаем первым — на всех портах, где он может работать.
    # Ошибка здесь закрыла бы вход на сервер, поэтому порт берём и из
    # настроек sshd, и из ssh.socket (в Ubuntu 24.04 порт слушает он), и из
    # текущего подключения, а 22 открываем в любом случае
    mkdir -p /run/sshd
    ssh_ports=$({
        echo 22
        sshd -T 2>/dev/null | awk '$1 == "port" {print $2}' || true
        systemctl show ssh.socket -p Listen 2>/dev/null | grep -oE '[0-9]+ \(Stream\)' | cut -d' ' -f1 || true
        echo "${SSH_CONNECTION:-}" | awk '{print $4}'
    } | grep -E '^[0-9]+$' | sort -un)
    for port in $ssh_ports; do ufw allow "$port/tcp" >/dev/null; done
    ufw allow 80/tcp >/dev/null           # проверка домена Let's Encrypt
    ufw allow 5061/tcp >/dev/null         # софтфоны, TLS
    ufw allow 10000:10199/udp >/dev/null  # голос
    if [ ${#trunk_ips[@]} -gt 0 ]; then
        for ip in "${trunk_ips[@]}"; do
            ufw allow from "$ip" to any port 5060 proto udp >/dev/null
        done
    else
        echo "   IP оператора не указан: входящие от него закрыты файрволом."
        echo "   Узнаете — запустите ещё раз с --trunk-ip <IP>"
    fi
    ufw --force enable >/dev/null

    # Подбор паролей: пять неудач — адрес закрыт на сутки
    # Имя на _log: такие файлы пакет Asterisk сам чистит по расписанию
    if ! grep -q '^security_log' /etc/asterisk/logger.conf; then
        sed -i '/^\[logfiles\]/a security_log => security' /etc/asterisk/logger.conf
    fi
    cat > /etc/fail2ban/jail.d/crm-pbx.conf <<'EOT'
[asterisk]
enabled  = true
filter   = asterisk
# Без этого fail2ban в Ubuntu читает журнал systemd, а не файл ниже
backend  = polling
logpath  = /var/log/asterisk/security_log
port     = 5060,5061
maxretry = 5
findtime = 10m
bantime  = 1d
EOT
    install -d -o asterisk -g asterisk -m 750 /var/log/asterisk
    [ -f /var/log/asterisk/security_log ] || \
        install -o asterisk -g asterisk -m 640 /dev/null /var/log/asterisk/security_log

    if [ ! -f /etc/asterisk/keys/fullchain.pem ]; then
        if certbot certonly --standalone -d "$domain" --non-interactive \
                --agree-tos --register-unsafely-without-email --quiet; then
            /etc/letsencrypt/renewal-hooks/deploy/crm-pbx
        else
            echo "   Сертификат не получен: проверьте, что $domain указывает на этот"
            echo "   сервер, и запустите установку ещё раз. До этого софтфоны не подключатся."
        fi
    fi
    systemctl enable --quiet fail2ban
    systemctl restart fail2ban
fi

echo "== Службы"
install -m 644 systemd/crm-pbx-upload.service /etc/systemd/system/
install -m 644 systemd/crm-pbx-upload.timer /etc/systemd/system/
systemctl daemon-reload
if [ "$mode" = bluetooth ]; then systemctl restart bluetooth || true; fi
systemctl enable --now crm-pbx-upload.timer >/dev/null
if [ -f /etc/asterisk/.crm-pbx-installed ] && systemctl is-active --quiet asterisk; then
    # Перезапуск оборвал бы идущие разговоры — достаточно перечитать диалплан
    asterisk -rx 'dialplan reload' >/dev/null
    echo "   Asterisk работает: диалплан перечитан. Изменения в остальных файлах"
    echo "   вступят в силу после: systemctl restart asterisk"
else
    # Первая установка: пакет уже запустил Asterisk со своими образцами
    systemctl enable --quiet asterisk
    systemctl restart asterisk
    touch /etc/asterisk/.crm-pbx-installed
fi

echo
echo "Готово. Проверка:  sudo -u asterisk crm-pbx status"
echo "Журнал отправки:   journalctl -u crm-pbx-upload -n 50"
