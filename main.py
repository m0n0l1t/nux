import asyncio
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from core.config import BOT_USERNAME, LOCAL_MODE, RUN_BOT
from core.logger import logger
from db.database import (
    AsyncSessionLocal,
    ensure_donation_alert_tokens_table,
    ensure_donation_payment_donations_table,
    ensure_donation_payments_table,
    ensure_expiry_notified_column,
    ensure_feedbacks_table,
    ensure_invites_table,
    ensure_notifications_tables,
    ensure_users_admin_column,
    ensure_users_role_column,
    init_db,
)
from db.init_servers import init_servers
from routers import (
    admin_router,
    auth_router,
    billing_router,
    cabinet_router,
    donations_router,
    invites_router,
    notifications_router,
    oauth_router,
    remnawave_router,
    telegram_router,
    wireguard_router,
)
from services.bot.runtime import set_bot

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


# Публичные адреса: лендинг, его статика, вход/регистрация и страница оплаты
# по коду (её открывают из бота по ссылке, без JWT).
_PUBLIC_PATHS = {"/", "/health", "/favicon.ico"}
_PUBLIC_PREFIXES = (
    "/static/",
    "/auth/register",
    "/auth/token",
    "/auth/link-credentials",
    "/donations/pay/",
    "/oauth/callback",
)
# В локальном режиме документация остаётся доступной — удобно для отладки.
_DEV_PATHS = {"/docs", "/redoc", "/openapi.json"} if LOCAL_MODE else set()


class AnonymousMaskMiddleware(BaseHTTPMiddleware):
    """Скрывает API от анонимных запросов: без токена отвечаем 404, а не 401.

    401 сам по себе выдаёт существование разделов (услуги, баланс, оплата).
    Гость без токена видит только лендинг, статику лендинга и вход/регистрацию;
    с просроченным токеном (заголовок есть) работают обычные 401/403.
    """

    async def dispatch(self, request, call_next):
        if request.method == "OPTIONS" or self._is_public(request):
            return await call_next(request)
        return JSONResponse({"detail": "Not Found"}, status_code=404)

    @staticmethod
    def _is_public(request) -> bool:
        path = request.url.path

        if path in _PUBLIC_PATHS or path in _DEV_PATHS:
            return True
        if any(path.startswith(prefix) for prefix in _PUBLIC_PREFIXES):
            return True

        # Страница админки сама проверяет ключ из query; её запросы к /admin/*
        # ходят с админским заголовком, а не с JWT.
        if path in ("/admin", "/admin/"):
            return True
        if path.startswith("/admin") and request.headers.get("x-admin-uuid"):
            return True

        return bool(request.headers.get("authorization"))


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

    # Серверы из SERVERS_IP_LIST — без них не выбрать сервер при создании конфига
    # «Компьютер».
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
    # Явный признак админа сайта: админа можно назначить прямо в БД
    await ensure_users_admin_column()
    # Роль аккаунта: бессрочные услуги выдаются через неё
    await ensure_users_role_column()
    # Объявления админа: кабинет на сайте и рассылка в Telegram
    await ensure_notifications_tables()
    # Предложения по улучшению сервиса из бота
    await ensure_feedbacks_table()

    tasks: list[asyncio.Task] = []
    tg_bot = None

    if not RUN_BOT:
        # Ссылка на бота могла остаться от предыдущего запуска в том же процессе
        set_bot(None)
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
        # Ссылка на бота для админки: через неё уходит рассылка объявлений
        set_bot(tg_bot)
        # Логируем фактического бота: подмена токена в env иначе незаметна.
        await _log_bot_identity(tg_bot)
        if LOCAL_MODE and BOT_USERNAME == "your_bot":
            logger.warning(
                "BOT_USERNAME_LOCAL не задан — deep-link привязки Telegram "
                "будет вести на 'your_bot'"
            )

        # Предупреждения о скором окончании подписки
        tasks.append(asyncio.create_task(run_expiry_notifier(tg_bot)))

    # Удаление просроченных услуг (конфиг + подписка) работает и без бота:
    # бот нужен только чтобы предупредить владельца после удаления.
    from services.bot.cleanup import run_expired_cleanup

    tasks.append(asyncio.create_task(run_expired_cleanup(tg_bot)))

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
    # После остановки рассылать объявления некому
    set_bot(None)
    logger.info("✅ All background tasks stopped")


app = FastAPI(
    title="Nux",
    version="1.0.0",
    lifespan=lifespan,
    # Документация описывает все разделы (услуги, оплата) — снаружи её нет.
    # Локально оставляем: без неё неудобно проверять API вручную.
    docs_url="/docs" if LOCAL_MODE else None,
    redoc_url="/redoc" if LOCAL_MODE else None,
    openapi_url="/openapi.json" if LOCAL_MODE else None,
)

# Монтируем статические файлы (CSS, JS, изображения)
app.mount("/static", StaticFiles(directory="static"), name="static")

# app.add_middleware(NoCacheMiddleware)
# Маскировка API: аноним видит только лендинг, статику и вход
app.add_middleware(AnonymousMaskMiddleware)

# Подключаем роутеры
app.include_router(auth_router, prefix="/auth", tags=["Authentication"])
app.include_router(cabinet_router, tags=["Cabinet"])
app.include_router(telegram_router, tags=["Telegram"])
app.include_router(wireguard_router, tags=["WireGuard"])
app.include_router(remnawave_router, tags=["Remnawave"])
app.include_router(invites_router, tags=["Invites"])
app.include_router(notifications_router, tags=["Notifications"])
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
