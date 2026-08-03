from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def make_engine(database_url: str) -> AsyncEngine:
    if database_url.startswith("sqlite"):
        engine = create_async_engine(database_url)
    else:
        # Бот живёт неделями, а соединения к postgres умирают молча: рестарт
        # контейнера БД, таймаут в docker-сети, idle-разрыв. Без pre_ping пул
        # раздаёт дохлые соединения — каждый апдейт падает, бот при этом жив
        # и продолжает polling, поэтому снаружи выглядит как «не отвечает».
        engine = create_async_engine(
            database_url,
            pool_pre_ping=True,   # проверять соединение перед выдачей из пула
            pool_recycle=1800,    # пересоздавать раз в 30 минут
        )
    if database_url.startswith("sqlite"):
        # WAL позволяет боту и планировщику писать в один файл без ошибок
        # "database is locked"; busy_timeout ждёт вместо мгновенной ошибки.
        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
