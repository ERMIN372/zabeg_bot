#!/bin/sh
# Сторож маршрута по умолчанию.
#
# Зачем: на VPS протухла аренда DHCP ("eth0: DHCP lease lost" в логах
# systemd-networkd), демон снял IPv4-адрес вместе с default route и обратно
# его не поднял. Сервер остался с одним IPv6 — Telegram по нему недоступен,
# DNS не резолвится. Бот при этом жив и бесконечно ретраит getUpdates, поэтому
# снаружи выглядит как «принял сообщение и молчит», а в панели хостера сервер
# числится в сети. Простой длился неделю просто потому, что никто не смотрел
# в логи.
#
# Что делает: раз в минуту проверяет наличие маршрута по умолчанию и, если тот
# пропал, поднимает сеть заново. Ничего не трогает, пока маршрут на месте.
#
# Установка (от root):
#   chmod +x /root/zabeg_bot/scripts/net-watchdog.sh
#   crontab -e
#   * * * * * /root/zabeg_bot/scripts/net-watchdog.sh
#
# Что делал сторож — видно в системном журнале:
#   journalctl -t net-watchdog --no-pager
set -eu

# Без ip маршрут не проверить, а пустой вывод несуществующей команды выглядит
# ровно как «маршрута нет» — сторож начал бы дёргать сеть на ровном месте.
if ! command -v ip >/dev/null 2>&1; then
    logger -t net-watchdog "команда ip недоступна, проверка пропущена" || true
    exit 0
fi

if [ -n "$(ip -4 route show default 2>/dev/null)" ]; then
    exit 0
fi

logger -t net-watchdog "маршрут по умолчанию для IPv4 пропал, поднимаю сеть"

if command -v netplan >/dev/null 2>&1 && netplan apply; then
    :
else
    logger -t net-watchdog "netplan не справился, перезапускаю systemd-networkd"
    systemctl restart systemd-networkd || true
fi

# Адрес выдаётся по DHCP, ответ приходит не мгновенно.
sleep 5

if [ -n "$(ip -4 route show default 2>/dev/null)" ]; then
    logger -t net-watchdog "маршрут восстановлен: $(ip -4 route show default)"
else
    logger -t net-watchdog "ВОССТАНОВИТЬ НЕ УДАЛОСЬ — нужны руки"
fi
