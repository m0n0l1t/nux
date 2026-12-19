from core.config import BOT_TOKEN_ACTIVE

if not BOT_TOKEN_ACTIVE:
    raise ValueError(
        "BOT_TOKEN не задан (в локальном режиме — BOT_TOKEN_LOCAL)"
    )
BOT_TOKEN: str = BOT_TOKEN_ACTIVE
