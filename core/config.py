import os
from urllib.parse import quote

from dotenv import load_dotenv

# Корень проекта: относительные пути (static/, data/) считаются от него.
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resolve_env_file() -> str:
    """Выбирает файл окружения.

    Приоритет: переменная `ENV_FILE`, затем первый существующий файл из
    `.env.local` (локальные запуски), `.env.server` (сервер, пишется деплоем)
    и `.env` (fallback для CI и старых копий).
    """
    explicit = os.getenv("ENV_FILE")
    if explicit:
        return explicit
    for name in (".env.local", ".env.server", ".env"):
        candidate = os.path.join(BASE_DIR, name)
        if os.path.exists(candidate):
            return candidate
    return os.path.join(BASE_DIR, ".env")


ENV_FILE = resolve_env_file()
load_dotenv(ENV_FILE)


def get_required_env(key: str, default: str | None = None) -> str:
    """Получение обязательной переменной окружения"""
    value = os.getenv(key, default)
    if value is None:
        raise ValueError(f"Required environment variable '{key}' is not set")
    return value


# API URLs и ключи
HOST_MOSCOW = os.getenv("HOST_MOSCOW")
HOST_AMSTERDAM = os.getenv("HOST_AMSTERDAM")

# Не работает
AMNESIA_API_URL_TEMPLATE = os.getenv("AMNESIA_API_URL_TEMPLATE")
AMNESIA_API_KEY = os.getenv("AMNESIA_API_KEY")
AMNESIA_URL = os.getenv("AMNESIA_URL")

# Хост, который подставляется в Endpoint файлов конфигурации NuxGuard.
# Нужен для каскада: клиент создаётся на Amnesia, а подключается к входному серверу.
WG_CONFIG_ENDPOINT_HOST = os.getenv("WG_CONFIG_ENDPOINT_HOST")

ADMIN_TG = os.getenv("ADMIN_TG")

# Ключ админки сайта: заголовок X-Admin-UUID и параметр ?key= страницы админки.
# В режиме разработки допускается insecure default — о нём предупреждает routers/admin.py.
ADMIN_UUID = os.getenv("ADMIN_UUID") or os.getenv("ADMIN_UUID_DEV", "admin-secret-dev")


def is_admin_telegram_id(telegram_id: int | str | None) -> bool:
    """Проверяет, является ли Telegram ID администратором (из ADMIN_TG)."""
    if not ADMIN_TG or telegram_id is None:
        return False
    return str(telegram_id).strip() == str(ADMIN_TG).strip()


def _env_flag(key: str, default: bool = False) -> bool:
    """Читает булеву env-переменную: 1/true/yes/on — включено."""
    value = os.getenv(key)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


# Локальный режим: данные пишутся в отдельную SQLite-базу (data/nux_local.db)
# вместо PostgreSQL. Внешние сервисы — Amnesia и Remnawave — работают по боевым
# настройкам из env-файла, чтобы локально можно было проверять реальные сценарии.
LOCAL_MODE = _env_flag("LOCAL_MODE")

POSTGRES_USER=os.getenv("POSTGRES_USER")
POSTGRES_PASSWORD=os.getenv("POSTGRES_PASSWORD")
POSTGRES_DB=os.getenv("POSTGRES_DB")

# Путь к локальной SQLite-базе. LOCAL_DB_PATH может быть абсолютным или
# относительным корня проекта.
_local_db_path = os.getenv("LOCAL_DB_PATH") or os.path.join("data", "nux_local.db")
LOCAL_DB_PATH = (
    _local_db_path
    if os.path.isabs(_local_db_path)
    else os.path.join(BASE_DIR, _local_db_path)
)

DB: str | None = None
if LOCAL_MODE:
    os.makedirs(os.path.dirname(LOCAL_DB_PATH) or ".", exist_ok=True)
    _sqlite_path = LOCAL_DB_PATH.replace(os.sep, "/")
    DATABASE_URL = f"sqlite+aiosqlite:///{_sqlite_path}"
    SYNC_DATABASE_URL = f"sqlite:///{_sqlite_path}"
else:
    DB = f'{POSTGRES_USER}:{POSTGRES_PASSWORD}@db:5432/{POSTGRES_DB}'
    DATABASE_URL=f'postgresql+asyncpg://{DB}'
    SYNC_DATABASE_URL=f'postgresql+psycopg2://{DB}'

REMNAWAVE_API=os.getenv('REMNAWAVE_API')
REMNAWAVE_UUID=os.getenv('REMNAWAVE_UUID')
SQUAD=os.getenv('SQUAD')
REMNAWAVE_BASE_URL=os.getenv('REMNAWAVE_BASE_URL')
REMNAWAVE_SUB_URL=os.getenv('REMNAWAVE_SUB_URL')

SERVERS_IP_LIST = os.getenv("SERVERS_IP_LIST")

# Пути
DB_PATH = os.path.join(BASE_DIR, "bot.db")
CLIENTS_DIR = os.path.join(BASE_DIR, "data", "clients")
INSTRUCTION_PATH = os.path.join(BASE_DIR, "data", "instruction.pdf")
QR_IMAGE_PATH = os.path.join(BASE_DIR, "qr.png")


# Создаём папки, если их нет
os.makedirs(CLIENTS_DIR, exist_ok=True)
os.makedirs(os.path.dirname(INSTRUCTION_PATH), exist_ok=True)



# JWT настройки
# В режиме разработки используемdefault значения, но с предупреждением
SECRET_KEY = os.getenv("SECRET_KEY") or os.getenv("SECRET_KEY_DEV", "dev-secret-key-change-in-prod")
if "SECRET_KEY" not in os.environ and "SECRET_KEY_DEV" not in os.environ:
    print("⚠️  WARNING: SECRET_KEY не установлен. Используется insecure default!")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 дней

# Домен
DOMAIN_NAME = os.getenv("DOMAIN_NAME")


def _resolve_site_url() -> str:
    """Публичный адрес сайта — база для пользовательских ссылок.

    `DOMAIN_NAME` задаётся без схемы (её подставляет Caddy:
    `https://{$DOMAIN_NAME}`), но значение со схемой тоже принимается. Если
    домен не задан (локальный запуск, тесты), отдаём адрес локального сервера,
    чтобы ссылки оставались рабочими.
    """
    domain = (DOMAIN_NAME or "").strip().rstrip("/")
    if domain:
        if not domain.startswith(("http://", "https://")):
            domain = f"https://{domain}"
        return domain
    host = os.getenv("LOCAL_HOST", "127.0.0.1")
    port = os.getenv("LOCAL_PORT", "8000")
    return f"http://{host}:{port}"


SITE_URL = _resolve_site_url()


def build_invite_link(code: str) -> str:
    """Ссылка на регистрацию с уже подставленным инвайт-кодом.

    Открывая её, сайт заполняет поле «Код приглашения» и блокирует его
    (код из ссылки изменить нельзя), а также показывает форму регистрации:
    пользователю остаётся задать логин и пароль.
    """
    return f"{SITE_URL}/?invite={quote(code, safe='')}"


# Токен и username бота (username нужен для deep-link привязки Telegram)
BOT_TOKEN = os.getenv("BOT_TOKEN")
BOT_USERNAME = os.getenv("BOT_USERNAME", "your_bot")

# Отдельный бот для локального/тестового запуска. Боевой токен локально не
# запускаем: второй polling на нём конфликтует с продакшеном.
BOT_TOKEN_LOCAL = os.getenv("BOT_TOKEN_LOCAL")
BOT_USERNAME_LOCAL = os.getenv("BOT_USERNAME_LOCAL")

if LOCAL_MODE:
    BOT_TOKEN_ACTIVE = BOT_TOKEN_LOCAL
    # Deep-link должен вести на тестового бота, а не на боевого.
    BOT_USERNAME = BOT_USERNAME_LOCAL or "your_bot"
else:
    BOT_TOKEN_ACTIVE = BOT_TOKEN

# В локальном режиме бот поднимается только при заданном тестовом токене.
RUN_BOT = bool(BOT_TOKEN_ACTIVE)

# ========== ТАРИФЫ И ЦЕНЫ ==========
# Цена WireGuard в звёздах за месяц
WIREGUARD_PRICE_STARS = 3


# Типы тарифов: unlimited (безлимит) и limited (лимитный)
# Для limited можно настроить ограничения по трафику
TARIFF_TYPES = {
    "unlimited": {
        "name": "Безлимитный",
        "description": "Без ограничений по трафику",
        "price_stars": WIREGUARD_PRICE_STARS
    },
    "limited": {
        "name": "Лимитный", 
        "description": "С ограничением по трафику (в разработке)",
        "price_stars": WIREGUARD_PRICE_STARS  # Пока та же цена
    }
}

# Период оплаты (дней)
SUBSCRIPTION_PERIOD_DAYS = 30

# ========== ОПЛАТА ЧЕРЕЗ DONATION ALERTS ==========
# Пользователь переводит донат на страницу проекта и указывает в сообщении
# сгенерированный код. Приложение через API DonationAlerts проверяет, что
# донат действительно был, и начисляет дни подписки.
DONATION_ALERTS_CLIENT_ID = os.getenv("DONATION_ALERTS_CLIENT_ID")
DONATION_ALERTS_CLIENT_SECRET = os.getenv("DONATION_ALERTS_CLIENT_SECRET")
# Токены приложения в DonationAlerts (scope: oauth-user-show oauth-donation-index).
# REFRESH_TOKEN получают один раз через OAuth и кладут в env-файл.
DONATION_ALERTS_REFRESH_TOKEN = os.getenv("DONATION_ALERTS_REFRESH_TOKEN")
DONATION_ALERTS_ACCESS_TOKEN = os.getenv("DONATION_ALERTS_ACCESS_TOKEN")
DONATION_ALERTS_SCOPE = os.getenv(
    "DONATION_ALERTS_SCOPE", "oauth-user-show oauth-donation-index"
)
# Адрес, на который DonationAlerts возвращает `?code=` после авторизации.
# Должен дословно совпадать с redirect_uri в настройках приложения на
# DonationAlerts. По умолчанию — публичный коллбэк приложения: он сам меняет
# код на токены и кладёт их в БД.
DONATION_ALERTS_REDIRECT_URI = os.getenv(
    "DONATION_ALERTS_REDIRECT_URI"
) or f"{SITE_URL}/oauth/callback"
# Официальные адреса из документации: API — /api/v1, OAuth-токен — /oauth/token.
DONATION_ALERTS_API_URL = os.getenv(
    "DONATION_ALERTS_API_URL", "https://www.donationalerts.com/api/v1"
)
DONATION_ALERTS_OAUTH_URL = os.getenv(
    "DONATION_ALERTS_OAUTH_URL", "https://www.donationalerts.com/oauth"
)
# Страница донатов проекта — ссылка, которую отдаём пользователю.
DONATION_ALERTS_DONATION_URL = os.getenv("DONATION_ALERTS_DONATION_URL")
DONATION_ALERTS_CURRENCY = os.getenv("DONATION_ALERTS_CURRENCY", "RUB")

DONATION_ALERTS_ENABLED = _env_flag(
    "DONATION_ALERTS_ENABLED",
    default=bool(
        DONATION_ALERTS_CLIENT_ID
        and DONATION_ALERTS_CLIENT_SECRET
        and (DONATION_ALERTS_REFRESH_TOKEN or DONATION_ALERTS_ACCESS_TOKEN)
        and DONATION_ALERTS_DONATION_URL
    ),
)


def _parse_donation_plans(raw: str) -> list[dict]:
    """Разбирает тарифы донатов из строки вида `100:30,250:90`.

    Формат: `сумма:дни` через запятую. Некорректные пары и повторы дней
    пропускаются, чтобы одна битая настройка не ломала все тарифы.
    """
    plans: list[dict] = []
    seen_days: set[int] = set()
    for chunk in raw.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            amount_raw, days_raw = chunk.split(":", 1)
            amount = float(amount_raw.strip())
            days = int(days_raw.strip())
        except ValueError:
            continue
        if amount <= 0 or days <= 0 or days in seen_days:
            continue
        seen_days.add(days)
        plans.append(
            {
                "id": f"{days}d",
                "days": days,
                "amount": amount,
                "currency": DONATION_ALERTS_CURRENCY,
            }
        )
    return plans


# Тарифы донатов: сколько денег (в валюте API) стоит сколько дней подписки.
DONATION_ALERTS_PLANS = _parse_donation_plans(
    os.getenv("DONATION_ALERTS_PLANS") or "100:30,250:90,450:180"
)


def get_donation_plan(plan_id: str) -> dict | None:
    """Тариф донатов по идентификатору (`30d`, `90d`, ...)."""
    for plan in DONATION_ALERTS_PLANS:
        if plan["id"] == plan_id:
            return plan
    return None


def build_donation_message(code: str) -> str:
    """Текст, который пользователь указывает в сообщении к донату.

    Платёж ищется по коду, поэтому сообщение может быть любым — важно лишь,
    чтобы код в нём присутствовал.
    """
    return f"Оплата Nux {code}"

# ========== УВЕДОМЛЕНИЯ ОБ ОКОНЧАНИИ ПОДПИСКИ ==========
# За сколько дней до окончания предупреждать пользователя в Telegram
EXPIRY_NOTICE_DAYS = int(os.getenv("EXPIRY_NOTICE_DAYS") or "3")

# Как часто проверять сроки подписки (минуты)
EXPIRY_NOTICE_INTERVAL_MINUTES = int(os.getenv("EXPIRY_NOTICE_INTERVAL_MINUTES") or "60")


def validate_config():
    """Проверка критичных настроек"""
    warnings = []
    errors = []
    
    if SECRET_KEY == "default-secret-change-me-in-production":
        warnings.append("⚠️  SECRET_KEY использует значение по умолчанию!")
    
    if not BOT_TOKEN_ACTIVE:
        warnings.append(
            "⚠️  Токен бота не задан (BOT_TOKEN/BOT_TOKEN_LOCAL) — бот не будет работать"
        )
    
    if not DOMAIN_NAME:
        warnings.append("⚠️  DOMAIN_NAME не установлен")
    
    if not AMNESIA_API_KEY:
        warnings.append("⚠️  AMNESIA_API_KEY не установлен (WireGuard не будет работать)")

    if DONATION_ALERTS_ENABLED and not DONATION_ALERTS_DONATION_URL:
        warnings.append(
            "⚠️  DONATION_ALERTS_DONATION_URL не задан — кнопка оплаты будет без ссылки"
        )
    
    return {"warnings": warnings, "errors": errors}
