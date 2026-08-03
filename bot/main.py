"""Точка входа бота (long polling)."""
import asyncio
import logging

from aiogram import Dispatcher
from aiogram.types import BotCommand, ErrorEvent

from bot.factory import make_bot
from bot.handlers import events, my_registrations, photos, profile, start, support
from bot.handlers.admin import admin_router
from bot.middlewares import DbSessionMiddleware, UserMiddleware
from config import load_config
from db.base import make_engine, make_sessionmaker

log = logging.getLogger(__name__)

COMMANDS = [
    BotCommand(command="start", description="Запуск бота"),
    BotCommand(command="menu", description="Главное меню"),
    BotCommand(command="events", description="Ближайшие мероприятия"),
    BotCommand(command="registrations", description="Мои записи"),
    BotCommand(command="support", description="Связь с поддержкой"),
]


async def on_error(event: ErrorEvent) -> bool:
    """Любая необработанная ошибка хендлера.

    Без этого aiogram глушит исключение в лог на уровне модуля, а пользователь
    видит только тишину: бот «принял» /start и ничего не ответил. Пишем полный
    traceback и честно говорим человеку, что сломалось не у него.
    """
    log.exception("Ошибка обработки апдейта", exc_info=event.exception)
    update = event.update
    target = update.message or (update.callback_query.message if update.callback_query else None)
    if target is not None:
        try:
            await target.answer("Что-то пошло не так. Попробуйте ещё раз через минуту.")
        except Exception:
            log.exception("Не удалось отправить сообщение об ошибке")
    return True


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = load_config()
    if not config.bot_token:
        raise SystemExit("Не задан BOT_TOKEN (см. .env.example)")

    engine = make_engine(config.database_url)
    sessionmaker = make_sessionmaker(engine)

    bot = make_bot(config.bot_token, config.telegram_proxy or None)
    if config.telegram_proxy:
        log.info("Telegram API через прокси")
    dp = Dispatcher()
    dp["config"] = config
    dp.update.outer_middleware(DbSessionMiddleware(sessionmaker))
    dp.update.outer_middleware(UserMiddleware())

    # Порядок важен: команды и сценарии — раньше catch-all поддержки.
    dp.include_routers(
        admin_router,
        start.router,
        events.router,
        my_registrations.router,
        photos.router,
        profile.router,
        support.router,
    )
    dp.errors.register(on_error)

    me = await bot.get_me()
    log.info("Подключились к Telegram как @%s (id=%s)", me.username, me.id)
    await bot.set_my_commands(COMMANDS)
    log.info("Бот запущен (polling)")
    try:
        await dp.start_polling(bot)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
