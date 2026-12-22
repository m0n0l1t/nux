"""Рассылка объявлений администратора в Telegram.

Админ пишет уведомление на сайте (`POST /admin/notifications`), оно
сохраняется в БД и уходит в бота всем пользователям с привязанным Telegram.
Тот же текст кабинет показывает на сайте, пока пользователь не нажмёт
«Понятно».
"""

import asyncio
import logging
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import SITE_URL

logger = logging.getLogger(__name__)

DEFAULT_TITLE = "Уведомление"

# Telegram ограничивает частоту сообщений от одного бота. Пауза между
# отправками (~20 сообщений в секунду) не даёт рассылке упереться в лимит.
BROADCAST_DELAY_SECONDS = 0.05


def notification_text(title: str | None, message: str) -> str:
    """HTML-текст сообщения: заголовок и текст экранируются.

    Текст админа может содержать `<` или `&` — без `escape` Telegram отбивает
    сообщение с `can't parse entities` (та же ловушка, что в `notifications.py`).
    """
    heading = escape(title.strip()) if title and title.strip() else DEFAULT_TITLE
    return f"🔔 <b>{heading}</b>\n\n{escape(message.strip())}"


def notification_keyboard() -> InlineKeyboardMarkup:
    """Кнопка на сайт: там объявление ждёт в кабинете."""
    kb = InlineKeyboardBuilder()
    kb.button(text="🌐 Открыть сайт", url=SITE_URL)
    return kb.as_markup()


async def broadcast_notification(
    bot: Bot,
    telegram_ids: list[int],
    title: str | None,
    message: str,
) -> tuple[int, int]:
    """Шлёт объявление всем адресатам. Возвращает `(доставлено, не доставлено)`.

    Заблокировавшие бота падают в `TelegramForbiddenError` — повторять им
    бессмысленно, но рассылка из-за одного такого адресата не прерывается.
    """
    text = notification_text(title, message)
    keyboard = notification_keyboard()
    sent = 0
    failed = 0

    for telegram_id in telegram_ids:
        try:
            await bot.send_message(
                telegram_id,
                text,
                parse_mode="HTML",
                reply_markup=keyboard,
                disable_web_page_preview=True,
            )
        except TelegramForbiddenError as exc:
            failed += 1
            logger.warning(
                "Пользователь telegram_id=%s недоступен в боте: %s", telegram_id, exc
            )
        except TelegramAPIError as exc:
            failed += 1
            logger.error(
                "Не удалось отправить объявление telegram_id=%s: %s", telegram_id, exc
            )
        else:
            sent += 1

        await asyncio.sleep(BROADCAST_DELAY_SECONDS)

    return sent, failed
