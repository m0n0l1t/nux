"""Уведомления о скором окончании подписки.

Фоновая задача запускается в lifespan приложения (`main.py`) и раз в
`EXPIRY_NOTICE_INTERVAL_MINUTES` минут пишет в Telegram владельцам сервисов,
которым осталось `EXPIRY_NOTICE_DAYS` дней и меньше. Повторно об одном и том же
сервисе не сообщаем: отметка хранится в `services.expiry_notified_at` и
сбрасывается при продлении.
"""

import asyncio
import logging
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import (
    EXPIRY_NOTICE_DAYS,
    EXPIRY_NOTICE_INTERVAL_MINUTES,
    SUBSCRIPTION_PERIOD_DAYS,
)
from core.utils import days_left
from db.database import AsyncSessionLocal
from db.repositories import ServiceRepository

logger = logging.getLogger(__name__)


def _days_word(days: int) -> str:
    """Русская форма слова «день» для указанного числа."""
    if days % 100 in (11, 12, 13, 14):
        return "дней"
    return {1: "день", 2: "дня", 3: "дня", 4: "дня"}.get(days % 10, "дней")


def expiry_notice_text(service) -> str:
    """Текст предупреждения о том, что дни подписки заканчиваются."""
    days = max(days_left(service.expiration_date), 0)
    left = f"<b>{days}</b> {_days_word(days)}" if days > 0 else "меньше суток"
    return (
        "⏳ <b>Подписка заканчивается</b>\n\n"
        f"Сервис: <b>{escape(service.name or str(service.id))}</b>\n"
        f"Осталось: {left}\n"
        f"Дата окончания: {service.expiration_date.strftime('%d.%m.%Y %H:%M')}\n\n"
        "Продлите подписку, чтобы доступ не прервался."
    )


def expiry_notice_kb(service_id: int) -> InlineKeyboardMarkup:
    """Кнопки под уведомлением: продление и список сервисов."""
    kb = InlineKeyboardBuilder()
    kb.button(
        text=f"⏳ Продлить на {SUBSCRIPTION_PERIOD_DAYS} дней",
        callback_data=f"renew_service_{service_id}",
    )
    kb.button(text="📋 Мои сервисы", callback_data="my_services")
    kb.adjust(1)
    return kb.as_markup()


async def notify_expiring_services(bot: Bot) -> int:
    """Один проход проверки сроков. Возвращает число отправленных уведомлений."""
    sent = 0
    async with AsyncSessionLocal() as db:
        services = await ServiceRepository.get_expiring(db, EXPIRY_NOTICE_DAYS)
        for service in services:
            telegram_id = service.user.telegram_id if service.user else None
            if not telegram_id:
                continue
            try:
                await bot.send_message(
                    telegram_id,
                    expiry_notice_text(service),
                    reply_markup=expiry_notice_kb(service.id),
                    parse_mode="HTML",
                )
            except TelegramForbiddenError as e:
                # Пользователь заблокировал бота или не начинал с ним диалог:
                # повторять бессмысленно, поэтому помечаем сервис проверенным.
                logger.warning(
                    "Пользователь telegram_id=%s недоступен в боте: %s",
                    telegram_id,
                    e,
                )
            except TelegramAPIError as e:
                # Временная ошибка Telegram — повторим на следующей итерации.
                logger.error(
                    "Не удалось уведомить telegram_id=%s о сервисе %s: %s",
                    telegram_id,
                    service.id,
                    e,
                )
                continue
            else:
                sent += 1
            await ServiceRepository.mark_expiry_notified(db, service)
    if sent:
        logger.info("📨 Уведомлений об окончании подписки отправлено: %s", sent)
    return sent


async def run_expiry_notifier(bot: Bot) -> None:
    """Бесконечный цикл уведомлений (отменяется при остановке приложения)."""
    interval = max(EXPIRY_NOTICE_INTERVAL_MINUTES, 1) * 60
    logger.info(
        "✅ Проверка сроков подписки запущена (раз в %s мин, порог %s дн.)",
        EXPIRY_NOTICE_INTERVAL_MINUTES,
        EXPIRY_NOTICE_DAYS,
    )
    while True:
        try:
            await notify_expiring_services(bot)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - фоновая задача не должна падать
            logger.error(f"Ошибка проверки сроков подписки: {e}")
        await asyncio.sleep(interval)
