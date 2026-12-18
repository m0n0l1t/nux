from collections.abc import AsyncGenerator

from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import declarative_base

from core.config import DATABASE_URL

load_dotenv()


engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)

Base = declarative_base()

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


async def init_db():
    """Применяем миграции Alembic вместо create_all"""
    import asyncio
    import sys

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
            import logging
            logging.getLogger(__name__).info("✅ Alembic migrations applied")
        else:
            import logging
            logging.getLogger(__name__).error(f"Alembic error: {stderr.decode()}")
    except (OSError, RuntimeError) as e:
        import logging
        logging.getLogger(__name__).warning(f"Alembic not available, using create_all fallback: {e}")
        # Fallback: создаём таблицы если alembic не работает
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)


async def ensure_expiry_notified_column():
    """Добавляет `services.expiry_notified_at`, если её ещё нет.

    `migrations/versions/` в `.gitignore`, поэтому на развёрнутой базе файла
    миграции может не быть, а `create_all` новые колонки в существующие
    таблицы не добавляет. Вызывается после `init_db()` (таблицы уже есть).
    """
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "ALTER TABLE services "
                "ADD COLUMN IF NOT EXISTS expiry_notified_at TIMESTAMP"
            )
        )