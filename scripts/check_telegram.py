"""Диагностика сети до Telegram: почему бот «принимает» сообщения и молчит.

Типичный симптом — в логах бота бесконечное
    Failed to fetch updates - TelegramNetworkError:
    Cannot connect to host api.telegram.org:443
Это отказ на уровне TCP: токен и БД тут ни при чём, до Telegram не доходит сеть.

Скрипт отвечает на три вопроса по очереди:
  1. резолвится ли api.telegram.org (DNS);
  2. открывается ли TCP-соединение до каждого полученного адреса по отдельности
     — Telegram отдаёт несколько IP, и заблокировать могут не все;
  3. проходит ли полноценный HTTPS-запрос (в том числе через TELEGRAM_PROXY,
     если он задан в окружении).

Запуск на хосте:      python scripts/check_telegram.py
Запуск в контейнере:  docker compose exec bot python scripts/check_telegram.py

Разные результаты на хосте и в контейнере означают проблему в docker-сети;
одинаковые отказы — блокировку выше, на стороне хостера или провайдера.
"""
import asyncio
import os
import socket
import ssl
import sys

HOST = "api.telegram.org"
PORT = 443
TIMEOUT = 10


def resolve() -> list[str]:
    print(f"[1/3] DNS: резолвим {HOST}")
    try:
        infos = socket.getaddrinfo(HOST, PORT, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        print(f"      ✗ не резолвится: {exc}")
        return []
    ips = sorted({info[4][0] for info in infos})
    for ip in ips:
        family = "IPv6" if ":" in ip else "IPv4"
        print(f"      ✓ {ip} ({family})")
    return ips


def probe_tcp(ips: list[str]) -> list[str]:
    print(f"\n[2/3] TCP: пробуем подключиться к каждому адресу, порт {PORT}")
    reachable = []
    for ip in ips:
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        sock = None
        try:
            # В контейнерах бота IPv6 выключен через sysctls, поэтому сокет
            # может не создаться вовсе — это не сбой сети, а ожидаемое.
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.settimeout(TIMEOUT)
            sock.connect((ip, PORT))
        except OSError as exc:
            print(f"      ✗ {ip}: {exc}")
        else:
            print(f"      ✓ {ip}: соединение открыто")
            reachable.append(ip)
        finally:
            if sock is not None:
                sock.close()
    return reachable


async def probe_https() -> bool:
    proxy = os.getenv("TELEGRAM_PROXY", "").strip()
    print("\n[3/3] HTTPS: запрос к https://%s/" % HOST, end="")
    print(f" через прокси {proxy}" if proxy else " напрямую")
    try:
        import aiohttp
    except ImportError:
        print("      ? aiohttp не установлен — шаг пропущен")
        return False

    if proxy:
        try:
            from aiohttp_socks import ProxyConnector

            connector = ProxyConnector.from_url(proxy)
        except ImportError:
            print("      ? aiohttp-socks не установлен — шаг пропущен")
            return False
        except ValueError as exc:
            print(f"      ✗ некорректный TELEGRAM_PROXY: {exc}")
            return False
    else:
        # так же, как в bot/factory.py: в docker-сети IPv6 недоступен
        connector = aiohttp.TCPConnector(family=socket.AF_INET)

    timeout = aiohttp.ClientTimeout(total=TIMEOUT)
    try:
        async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
            async with session.get(f"https://{HOST}/") as resp:
                # Важен сам факт ответа: любой HTTP-код значит, что TCP прошёл
                # и TLS завершился. Telegram отдаёт на корень 404.
                print(f"      ✓ ответ получен, HTTP {resp.status} "
                      f"(любой код = TLS прошёл)")
                return True
    # Прокси-коннекторы кидают свои классы ошибок мимо aiohttp.ClientError,
    # а скрипт диагностический — здесь важнее не упасть, а показать причину.
    except Exception as exc:  # noqa: BLE001
        print(f"      ✗ {type(exc).__name__}: {exc}")
        return False


def verdict(ips: list[str], reachable: list[str], https_ok: bool, proxy: str) -> int:
    print("\n" + "─" * 60)
    if not https_ok and proxy:
        # С прокси прямая доступность Telegram уже не важна: весь трафик идёт
        # через него, и виноват в отказе, скорее всего, сам прокси.
        print(f"Задан TELEGRAM_PROXY={proxy}, и запрос через него не прошёл.\n"
              "  Проверьте, что прокси жив и доступен из контейнера,\n"
              "  а логин/пароль и схема (socks5:// либо http://) верны.")
        return 1
    if https_ok:
        print("Telegram доступен. Если бот всё равно молчит — смотрите логи "
              "на ошибки БД и хендлеров: docker compose logs --tail=200 bot")
        return 0
    if not ips:
        print("Не работает DNS. Проверьте резолвер контейнера "
              "(docker compose exec bot cat /etc/resolv.conf).")
        return 1
    if not reachable:
        print("DNS работает, но ни один адрес Telegram не принимает соединение:\n"
              "  трафик режут выше — хостер, провайдер или DPI.\n"
              "  Лечится прокси: пропишите TELEGRAM_PROXY в .env и выполните\n"
              "  docker compose up -d bot scheduler")
        return 1
    print("Часть адресов Telegram доступна, но HTTPS-запрос не прошёл:\n"
          "  вероятен DPI, обрывающий TLS-handshake. Помогает тот же\n"
          "  TELEGRAM_PROXY в .env.")
    return 1


async def main() -> int:
    ips = resolve()
    reachable = probe_tcp(ips) if ips else []
    https_ok = await probe_https()
    return verdict(ips, reachable, https_ok, os.getenv("TELEGRAM_PROXY", "").strip())


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
