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


async def _add_sqlite_column_if_missing(table: str, column: str, ddl: str) -> None:
    """Добавляет колонку в существующую таблицу SQLite, если её там нет.

    `create_all` создаёт только отсутствующие таблицы и не трогает уже
    созданные, поэтому колонки, появившиеся позже, в локальной базе так и не
    появляются.
    """
    async with engine.begin() as conn:
        result = await conn.execute(text("PRAGMA table_info(" + table + ")"))
        columns = {row[1] for row in result.fetchall()}
        if not columns or column in columns:
            # Таблицы ещё нет — её создаст `create_all` уже с колонкой
            return
        await conn.execute(
            text("ALTER TABLE " + table + " ADD COLUMN " + column + " " + ddl)
        )


# Таблица платежей DonationAlerts. Миграции лежат в `.gitignore`, поэтому
# на развёрнутой базе её может не быть: создаём здесь.
DONATION_PAYMENTS_DDL = (
    "CREATE TABLE IF NOT EXISTS donation_payments ("
    " id SERIAL PRIMARY KEY,"
    " user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
    " service_id INTEGER REFERENCES services(id) ON DELETE SET NULL,"
    " all_services BOOLEAN,"
    " code VARCHAR(32) NOT NULL UNIQUE,"
    " amount DOUBLE PRECISION NOT NULL,"
    " currency VARCHAR(10) NOT NULL,"
    " days INTEGER NOT NULL,"
    " credited_days INTEGER,"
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
        # `create_all` уже создаёт таблицу с нужными колонками, но в базе,
        # созданной раньше, колонки `credited_days` может не быть.
        await _add_sqlite_column_if_missing(
            "donation_payments", "credited_days", "INTEGER"
        )
        await _add_sqlite_column_if_missing(
            "donation_payments", "all_services", "BOOLEAN"
        )
        return

    async with engine.begin() as conn:
        await conn.execute(text(DONATION_PAYMENTS_DDL))
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_donation_payments_user_id "
                "ON donation_payments (user_id)"
            )
        )
        # Таблица могла быть создана до появления суммы начисленных дней
        await conn.execute(
            text(
                "ALTER TABLE donation_payments "
                "ADD COLUMN IF NOT EXISTS credited_days INTEGER"
            )
        )
        # Признак «оплата за все услуги» появился с переходом на расчёт по
        # количеству услуг
        await conn.execute(
            text(
                "ALTER TABLE donation_payments "
                "ADD COLUMN IF NOT EXISTS all_services BOOLEAN"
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


# Зачёты донатов по платежу: с одним кодом их может прийти несколько, и каждый
# донат нужно зачесть ровно один раз.
DONATION_PAYMENT_DONATIONS_DDL = (
    "CREATE TABLE IF NOT EXISTS donation_payment_donations ("
    " id SERIAL PRIMARY KEY,"
    " payment_id INTEGER NOT NULL"
    "  REFERENCES donation_payments(id) ON DELETE CASCADE,"
    " donation_id VARCHAR(50) NOT NULL UNIQUE,"
    " days INTEGER NOT NULL,"
    " amount DOUBLE PRECISION,"
    " created_at TIMESTAMP NOT NULL"
    ")"
)


async def ensure_donation_payment_donations_table():
    """Создаёт `donation_payment_donations`, если её ещё нет."""
    if engine.dialect.name == "sqlite":
        # `create_all` уже создаёт таблицу с нужными колонками.
        return

    async with engine.begin() as conn:
        await conn.execute(text(DONATION_PAYMENT_DONATIONS_DDL))
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS "
                "ix_donation_payment_donations_payment_id "
                "ON donation_payment_donations (payment_id)"
            )
        )


# Инвайты: без этой таблицы регистрация по ссылке падает, а исправления
# лежат в `migrations/versions`, которые в `.gitignore` и на сервер не
# выкатываются. Создаём здесь, как и остальные новые таблицы.
INVITES_DDL = (
    "CREATE TABLE IF NOT EXISTS invites ("
    " id SERIAL PRIMARY KEY,"
    " code VARCHAR(36) NOT NULL,"
    " creator_user_id INTEGER NOT NULL REFERENCES users(id),"
    " used_by_user_id INTEGER REFERENCES users(id),"
    " created_at TIMESTAMP NOT NULL,"
    " used_at TIMESTAMP,"
    " expires_at TIMESTAMP"
    ")"
)


async def ensure_invites_table():
    """Создаёт `invites` и уникальный индекс по коду, если их ещё нет."""
    if engine.dialect.name == "sqlite":
        # `create_all` уже создаёт таблицу с нужными колонками.
        return

    async with engine.begin() as conn:
        await conn.execute(text(INVITES_DDL))
        await conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_invites_code "
                "ON invites (code)"
            )
        )


async def ensure_users_admin_column():
    """Добавляет `users.is_admin`, если колонки ещё нет.

    Миграции лежат в `.gitignore`, а `create_all` не меняет существующие
    таблицы, поэтому явный признак админа доращиваем на старте. Он нужен,
    чтобы админа сайта можно было назначить прямо в БД без привязки Telegram.
    """
    if engine.dialect.name == "sqlite":
        await _add_sqlite_column_if_missing(
            "users", "is_admin", "BOOLEAN NOT NULL DEFAULT 0"
        )
        return

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "ALTER TABLE users "
                "ADD COLUMN IF NOT EXISTS is_admin BOOLEAN NOT NULL DEFAULT FALSE"
            )
        )


async def ensure_users_role_column():
    """Добавляет `users.role` со значением `user` по умолчанию.

    Миграции лежат в `.gitignore`, а `create_all` не меняет существующие
    таблицы, поэтому колонку роли доращиваем на старте. Роль `lifetime` даёт
    админу сделать услуги пользователя бессрочными (`core/roles.py`).
    """
    if engine.dialect.name == "sqlite":
        await _add_sqlite_column_if_missing(
            "users", "role", "VARCHAR(20) NOT NULL DEFAULT 'user'"
        )
        return

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "ALTER TABLE users "
                "ADD COLUMN IF NOT EXISTS role VARCHAR(20) "
                "NOT NULL DEFAULT 'user'"
            )
        )


# Объявления администратора и отметки о прочтении. Миграции в `.gitignore`,
# поэтому таблицы создаём на старте, как и остальные новые.
NOTIFICATIONS_DDL = (
    "CREATE TABLE IF NOT EXISTS notifications ("
    " id SERIAL PRIMARY KEY,"
    " title VARCHAR(120),"
    " message TEXT NOT NULL,"
    " created_at TIMESTAMP NOT NULL,"
    " telegram_total INTEGER NOT NULL DEFAULT 0,"
    " telegram_sent INTEGER NOT NULL DEFAULT 0,"
    " telegram_failed INTEGER NOT NULL DEFAULT 0"
    ")"
)

NOTIFICATION_READS_DDL = (
    "CREATE TABLE IF NOT EXISTS notification_reads ("
    " id SERIAL PRIMARY KEY,"
    " notification_id INTEGER NOT NULL"
    "  REFERENCES notifications(id) ON DELETE CASCADE,"
    " user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
    " read_at TIMESTAMP NOT NULL,"
    " CONSTRAINT uq_notification_reads_notification_user"
    "  UNIQUE (notification_id, user_id)"
    ")"
)


async def ensure_notifications_tables():
    """Создаёт `notifications` и `notification_reads`, если их ещё нет."""
    if engine.dialect.name == "sqlite":
        # `create_all` уже создаёт таблицы с нужными колонками.
        return

    async with engine.begin() as conn:
        await conn.execute(text(NOTIFICATIONS_DDL))
        await conn.execute(text(NOTIFICATION_READS_DDL))
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_notification_reads_user_id "
                "ON notification_reads (user_id)"
            )
        )


# Предложения по улучшению сервиса из бота. Миграции в `.gitignore`, поэтому
# таблицу создаём на старте, как и остальные новые.
FEEDBACKS_DDL = (
    "CREATE TABLE IF NOT EXISTS feedbacks ("
    " id SERIAL PRIMARY KEY,"
    " user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
    " message TEXT NOT NULL,"
    " status VARCHAR(20) NOT NULL DEFAULT 'new',"
    " created_at TIMESTAMP NOT NULL"
    ")"
)


async def ensure_feedbacks_table():
    """Создаёт `feedbacks`, если её ещё нет."""
    if engine.dialect.name == "sqlite":
        # `create_all` уже создаёт таблицу с нужными колонками.
        return

    async with engine.begin() as conn:
        await conn.execute(text(FEEDBACKS_DDL))
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_feedbacks_user_id "
                "ON feedbacks (user_id)"
            )
        )
