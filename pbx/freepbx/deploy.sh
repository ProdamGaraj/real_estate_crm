#!/bin/bash
# Установка на сервер АТС со своего компьютера, одной командой (Git Bash):
#
#   bash pbx/freepbx/deploy.sh пользователь@адрес [-i ключ] [-p порт] [--trunk имя] …
#
# Копирует скрипт, ставит его и показывает проверку по шагам. Ключ CRM
# спросит (или возьмёт из переменной CRM_API_KEY); при обновлении можно
# просто нажать Enter — останется прежний. Параметры после адреса, кроме -i и
# -p, передаются install.sh.
set -euo pipefail
cd "$(dirname "$0")"

target="${1:?Укажите сервер: deploy.sh пользователь@адрес}"; shift
ssh_options=() options=()
while [ $# -gt 0 ]; do
    case "$1" in
        -i|-p) ssh_options+=("$1" "${2:?после $1 нужно значение}"); shift ;;
        *) options+=("$1") ;;
    esac
    shift
done
if [ -z "${CRM_API_KEY+x}" ]; then
    read -rsp "Ключ CRM (Настройки → Телефония → Подключить АТС): " CRM_API_KEY; echo
fi

quoted=""
[ ${#options[@]} -eq 0 ] || quoted=$(printf ' %q' "${options[@]}")
# Первой строкой идёт ключ, за ней архив: так ключ не попадает ни в параметры
# команд, ни в файлы на сервере, кроме самого crm-pbx.conf
{
    printf '%s\n' "$CRM_API_KEY"
    tar -C .. --exclude=__pycache__ --exclude='test_*' -czf - crm_pbx.py freepbx
} | ssh ${ssh_options[@]+"${ssh_options[@]}"} "$target" "
    set -e
    IFS= read -r CRM_API_KEY
    work=\$(mktemp -d)
    trap 'rm -r \"\$work\"' EXIT
    tar -C \"\$work\" -xzf -
    export CRM_API_KEY
    sudo=''; [ \"\$(id -u)\" = 0 ] || sudo='sudo --preserve-env=CRM_API_KEY'
    \$sudo bash \"\$work/freepbx/install.sh\"$quoted
"
