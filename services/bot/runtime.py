"""Ссылка на запущенного бота для HTTP-слоя.

Бот создаётся в `lifespan` (`main.py`), а админка сайта должна через него
разослать объявление (`routers/admin.py`). Храним `Bot` в модуле: роутеры не
зависят от `app.state`, а в тестах ссылку можно подменить.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiogram import Bot

_bot: "Bot | None" = None


def set_bot(bot: "Bot | None") -> None:
    """Запоминает запущенного бота (None — бот остановлен)."""
    global _bot
    _bot = bot


def get_bot() -> "Bot | None":
    """Текущий бот или None, если бот не запущен (нет токена/локальный режим)."""
    return _bot
