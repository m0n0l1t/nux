import os

from dotenv import load_dotenv

load_dotenv()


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

TELEMT_API_URL = f"http://{HOST_AMSTERDAM}:{os.getenv('TELE_PORT')}" if HOST_AMSTERDAM else None
TELEMT_AUTH_HEADER = os.getenv("TELEMT_AUTH_HEADER")
ADMIN_TG = os.getenv("ADMIN_TG")


def is_admin_telegram_id(telegram_id: int | str | None) -> bool:
    """Проверяет, является ли Telegram ID администратором (из ADMIN_TG)."""
    if not ADMIN_TG or telegram_id is None:
        return False
    return str(telegram_id).strip() == str(ADMIN_TG).strip()

POSTGRES_USER=os.getenv("POSTGRES_USER")
POSTGRES_PASSWORD=os.getenv("POSTGRES_PASSWORD")
POSTGRES_DB=os.getenv("POSTGRES_DB")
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
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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

# Токен и username бота (username нужен для deep-link привязки Telegram)
BOT_TOKEN = os.getenv("BOT_TOKEN")
BOT_USERNAME = os.getenv("BOT_USERNAME", "your_bot")

# ========== ТАРИФЫ И ЦЕНЫ ==========
# Цена WireGuard в звёздах за месяц
WIREGUARD_PRICE_STARS = 3

# Прокси бесплатен при наличии WireGuard
PROXY_PRICE_STARS = 0  # Бесплатно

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
    
    if not BOT_TOKEN:
        warnings.append("⚠️  BOT_TOKEN не установлен (бот не будет работать)")
    
    if not DOMAIN_NAME:
        warnings.append("⚠️  DOMAIN_NAME не установлен")
    
    if not AMNESIA_API_KEY:
        warnings.append("⚠️  AMNESIA_API_KEY не установлен (WireGuard не будет работать)")
    
    return {"warnings": warnings, "errors": errors}
