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


# Таблица платежей DonationAlerts. Миграции лежат в `.gitignore`, поэтому
# на развёрнутой базе её может не быть: создаём здесь.
DONATION_PAYMENTS_DDL = (
    "CREATE TABLE IF NOT EXISTS donation_payments ("
    " id SERIAL PRIMARY KEY,"
    " user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
    " service_id INTEGER REFERENCES services(id) ON DELETE SET NULL,"
    " code VARCHAR(32) NOT NULL UNIQUE,"
    " amount DOUBLE PRECISION NOT NULL,"
    " currency VARCHAR(10) NOT NULL,"
    " days INTEGER NOT NULL,"
    " status VARCHAR(20) NOT NULL,"
    " external_id VARCHAR(50) UNIQUE,"
    " message VARCHAR(255),"
    " created_at TIMESTAMP NOT NULL,"
    " completed_at TIMESTAMP"
    ")"
)


async def ensure_donation_payments_table():
    """Создаёт `donation_payments`, если её ещё нет.

    Повторяет каскад `ensure_expiry_notified_column`: `migrations/versions/`
    в `.gitignore`, а `create_all` новые таблицы в существующую базу не
    добавляет. Вызывается после `init_db()`.
    """
    if engine.dialect.name == "sqlite":
        # `create_all` уже создаёт таблицу с нужными колонками.
        return

    async with engine.begin() as conn:
        await conn.execute(text(DONATION_PAYMENTS_DDL))
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_donation_payments_user_id "
                "ON donation_payments (user_id)"
            )
        )


# Токены приложения в DonationAlerts: `refresh_token` одноразовый, поэтому
# актуальная пара живёт в БД, а не в env. Миграции в `.gitignore`, значит на
# развёрнутой базе таблицу создаём здесь.
DONATION_ALERT_TOKENS_DDL = (
    "CREATE TABLE IF NOT EXISTS donation_alert_tokens ("
    " provider VARCHAR(32) PRIMARY KEY,"
    " access_token TEXT NOT NULL,"
    " refresh_token TEXT,"
    " expires_at TIMESTAMP,"
    " updated_at TIMESTAMP NOT NULL"
    ")"
)


async def ensure_donation_alert_tokens_table():
    """Создаёт `donation_alert_tokens`, если её ещё нет."""
    if engine.dialect.name == "sqlite":
        # `create_all` уже создаёт таблицу с нужными колонками.
        return

    async with engine.begin() as conn:
        await conn.execute(text(DONATION_ALERT_TOKENS_DDL))
