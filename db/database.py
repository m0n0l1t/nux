from collections.abc import AsyncGenerator

from dotenv import load_dotenv
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from core.config import DATABASE_URL

load_dotenv()


engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

if engine.dialect.name == "sqlite":
    @event.listens_for(engine.sync_engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        """В SQLite внешние ключи по умолчанию выключены."""
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

Base = declarative_base()

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def init_db():
    """Готовит схему БД.

    Для SQLite (локальный режим) применяем `create_all`: миграции Alembic
    написаны под PostgreSQL (`ADD COLUMN IF NOT EXISTS`). Для PostgreSQL
    по-прежнему запускаем `alembic upgrade head`.
    """
    import asyncio
    import logging
    import sys

    logger = logging.getLogger(__name__)

    if engine.dialect.name == "sqlite":
        # Модели регистрируются в Base.metadata при импорте.
        import db.models  # noqa: F401

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("✅ SQLite schema initialized (create_all)")
        return

    # Путь к python в venv
    venv_python = sys.executable

    try:
        # Запускаем alembic upgrade head
        process = await asyncio.create_subprocess_exec(
            venv_python, "-m", "alembic", "upgrade", "head",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        _, stderr = await process.communicate()

        if process.returncode == 0:
            logger.info("✅ Alembic migrations applied")
        else:
            logger.error(f"Alembic error: {stderr.decode()}")
    except (OSError, RuntimeError) as e:
        logger.warning(f"Alembic not available, using create_all fallback: {e}")
        # Fallback: создаём таблицы если alembic не работает
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)


async def ensure_expiry_notified_column():
    """Добавляет `services.expiry_notified_at`, если её ещё нет.

    `migrations/versions/` в `.gitignore`, поэтому на развёрнутой базе файла
    миграции может не быть, а `create_all` новые колонки в существующие
    таблицу не добавляет. Вызывается после `init_db()` (таблицы уже есть).
    """
    if engine.dialect.name == "sqlite":
        # `create_all` уже создаёт таблицу с этой колонкой.
        return

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "ALTER TABLE services "
                "ADD COLUMN IF NOT EXISTS expiry_notified_at TIMESTAMP"
            )
        )