#!/bin/bash
# Учётная запись менеджера на АТС. Ставится как /usr/local/bin/crm-pbx-manager
#
#   sudo crm-pbx-manager 101 Dilnoza     создать или сменить пароль
#   sudo crm-pbx-manager --delete 101    убрать (сотрудник уволился)
set -euo pipefail
FILE=/etc/asterisk/pjsip_managers.conf
[ "$(id -u)" = 0 ] || { echo "Нужны права root: sudo $0"; exit 1; }

delete=no
[ "${1:-}" = "--delete" ] && { delete=yes; shift; }
ext="${1:-}"
name=$(printf '%s' "${2:-Manager $ext}" | tr -cd '[:alnum:] _-')
[[ "$ext" =~ ^[1-5][0-9]{2}$ ]] || { echo "Внутренний номер — от 100 до 599. Пример: sudo $0 101 Dilnoza"; exit 2; }

touch "$FILE"
# Прежняя запись этого номера: от строки-метки до следующей метки
awk -v mark="; manager $ext" '/^; manager /{skip=($0==mark)} !skip' "$FILE" > "$FILE.new"

if [ "$delete" = no ]; then
    # Пароль случайный: АТС видна из интернета, и простые пароли подбирают за часы
    password=$(openssl rand -hex 16)
    cat >> "$FILE.new" <<EOT
; manager $ext
[$ext](manager-endpoint)
auth=$ext-auth
aors=$ext
callerid="$name" <$ext>

[$ext-auth](manager-auth)
username=$ext
password=$password

[$ext](manager-aor)

EOT
fi
chown asterisk:asterisk "$FILE.new"; chmod 640 "$FILE.new"
mv "$FILE.new" "$FILE"
asterisk -rx 'pjsip reload' >/dev/null

if [ "$delete" = yes ]; then
    echo "Менеджер $ext удалён. Уберите PJSIP/$ext из IN_RING в crm-lines.conf."
    exit 0
fi
cat <<EOT
Менеджер $ext создан. В софтфоне:
  Сервер (домен):  $(cat /etc/crm-pbx/domain 2>/dev/null || hostname -f)
  Порт, транспорт: 5061, TLS
  Логин:           $ext
  Пароль:          $password
  Шифрование:      SRTP (SDES)
Пароль больше не показывается. Чтобы менеджеру шли входящие, добавьте
PJSIP/$ext в IN_RING в /etc/asterisk/crm-lines.conf.
EOT
