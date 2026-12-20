import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware

from core.config import BOT_USERNAME, LOCAL_MODE, RUN_BOT
from core.logger import logger
from db.database import (
    AsyncSessionLocal,
    ensure_donation_alert_tokens_table,
    ensure_donation_payment_donations_table,
    ensure_donation_payments_table,
    ensure_expiry_notified_column,
    ensure_invites_table,
    init_db,
)
from db.init_servers import init_servers
from routers import (
    admin_router,
    auth_router,
    billing_router,
    donations_router,
    invites_router,
    oauth_router,
    remnawave_router,
    telegram_router,
    wireguard_router,
)

if TYPE_CHECKING:
    from aiogram import Bot

load_dotenv()


class NoCacheMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static/") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response


async def _log_bot_identity(bot: "Bot") -> None:
    """Пишет в лог, каким ботом приложение реально работает.

    LOCAL_MODE говорит лишь о том, какой токен выбран, но не о том, кому он
    принадлежит: в серверном окружении однажды оказался токен тестового бота,
    и заметить это удалось только по TelegramConflictError.
    """
    mode = "локальный (тестовый бот)" if LOCAL_MODE else "боевой"
    try:
        me = await bot.get_me()
    except Exception as exc:  # noqa: BLE001 — любая ошибка getMe не должна ронять старт
        logger.warning("⚠️  Не удалось проверить токен через getMe: %s", exc)
        logger.info("✅ Telegram bot started в режиме: %s", mode)
        return

    logger.info(
        "✅ Telegram bot started: @%s (id=%s), режим: %s", me.username, me.id, mode
    )
    if BOT_USERNAME and me.username and me.username.lower() != BOT_USERNAME.lower():
        logger.warning(
            "⚠️  Токен принадлежит @%s, а BOT_USERNAME=%s: deep-link ведёт на "
            "другого бота, проверьте env-файл",
            me.username,
            BOT_USERNAME,
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    logger.info("✅ Database initialized")

    # Серверы из SERVERS_IP_LIST — без них не выбрать сервер при создании NuxGuard.
    async with AsyncSessionLocal() as session:
        await init_servers(session)

    # Миграции лежат в .gitignore: страхуемся, что колонка для уведомлений есть
    await ensure_expiry_notified_column()
    # Таблица платежей DonationAlerts — по той же причине
    await ensure_donation_payments_table()
    # Токены DonationAlerts: refresh_token одноразовый, живёт в БД
    await ensure_donation_alert_tokens_table()
    # Зачёты донатов по платежу: донатов с одним кодом может быть несколько
    await ensure_donation_payment_donations_table()
    # Инвайты: без таблицы не работает регистрация по ссылке-приглашению
    await ensure_invites_table()

    tasks: list[asyncio.Task] = []
    tg_bot = None

    if not RUN_BOT:
        if LOCAL_MODE:
            logger.info(
                "🏠 Локальный режим: BOT_TOKEN_LOCAL не задан — бот и уведомления отключены"
            )
        else:
            logger.warning(
                "⚠️  Токен бота не задан — бот и уведомления отключены"
            )
    else:
        # Импорт внутри ветки: без токена приложение не падает при старте.
        from services.bot.bot import init_bot
        from services.bot.notifications import run_expiry_notifier

        tg_bot, dp = await init_bot()
        tasks.append(asyncio.create_task(dp.start_polling(tg_bot)))
        # Логируем фактического бота: подмена токена в env иначе незаметна.
        await _log_bot_identity(tg_bot)
        if LOCAL_MODE and BOT_USERNAME == "your_bot":
            logger.warning(
                "BOT_USERNAME_LOCAL не задан — deep-link привязки Telegram "
                "будет вести на 'your_bot'"
            )

        # Предупреждения о скором окончании подписки
        tasks.append(asyncio.create_task(run_expiry_notifier(tg_bot)))

    yield

    # Shutdown
    logger.info("🛑 Shutting down background tasks...")
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass
    if tg_bot is not None:
        await tg_bot.session.close()
    logger.info("✅ All background tasks stopped")


app = FastAPI(
    title="Nux Service API",
    description="API для управления Nux сервисами",
    version="1.0.0",
    lifespan=lifespan
)

# Указываем папку, где лежат наши HTML-файлы
templates = Jinja2Templates(directory="templates")

# Монтируем статические файлы (CSS, JS, изображения)
app.mount("/static", StaticFiles(directory="static"), name="static")

# app.add_middleware(NoCacheMiddleware)

# Подключаем роутеры
app.include_router(auth_router, prefix="/auth", tags=["Authentication"])
app.include_router(telegram_router, tags=["Telegram"])
app.include_router(wireguard_router, tags=["WireGuard"])
app.include_router(remnawave_router, tags=["Remnawave"])
app.include_router(invites_router, tags=["Invites"])
app.include_router(admin_router, tags=["Admin"])
app.include_router(billing_router, tags=["Billing"])
app.include_router(donations_router, tags=["Donations"])
app.include_router(oauth_router, tags=["OAuth"])

@app.get("/health")
async def health_check():
    """Health check эндпоинт для проверки работоспособности приложения"""
    return {"status": "ok", "message": "Application is running"}

@app.get("/")
async def root():
    return FileResponse("static/index.html")


@app.get("/config/bot")
async def get_bot_config():
    """Возвращает конфиг для фронтенда (username бота)"""
    return {"bot_username": BOT_USERNAME}
