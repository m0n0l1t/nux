"""Удаление просроченных услуг.

Фоновая задача запускается в lifespan приложения (`main.py`) и раз в
`EXPIRY_CLEANUP_INTERVAL_MINUTES` минут удаляет конфиги и подписки, срок
которых истёк (с учётом `EXPIRY_CLEANUP_GRACE_HOURS`). Удаление идёт через
`ServiceManager.delete_service`: сначала ресурс во внешней системе
(Amnesia/Remnawave), затем запись в БД. Если внешний сервис не ответил,
запись остаётся и будет удалена на следующем проходе.

Бот нужен только для уведомления владельца после удаления, поэтому задача
работает и без него (`bot is None`).
"""

import asyncio
import logging
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import (
    EXPIRY_CLEANUP_GRACE_HOURS,
    EXPIRY_CLEANUP_INTERVAL_MINUTES,
)
from db.database import AsyncSessionLocal
from db.repositories import ServiceManager, ServiceRepository

logger = logging.getLogger(__name__)


def expired_deletion_text(name: str) -> str:
    """Текст уведомления об удалении услуги после окончания срока."""
    return (
        "🗑 <b>Услуга удалена</b>\n\n"
        f"Срок действия услуги <b>{escape(name)}</b> истёк, "
        "конфиг и подписка удалены.\n\n"
        "Оформите новую услугу в меню, чтобы вернуть доступ."
    )


def expired_deletion_kb() -> InlineKeyboardMarkup:
    """Кнопка возврата в главное меню под уведомлением об удалении."""
    kb = InlineKeyboardBuilder()
    kb.button(text="🔙 В меню", callback_data="back_to_menu")
    return kb.as_markup()


async def delete_expired_services(bot: Bot | None) -> int:
    """Один проход: удаляет просроченные услуги. Возвращает число удалённых."""
    deleted = 0
    async with AsyncSessionLocal() as db:
        services = await ServiceRepository.get_expired(
            db, EXPIRY_CLEANUP_GRACE_HOURS
        )
        for service in services:
            # Данные для уведомления снимаем до удаления: после него записи уже нет.
            telegram_id = service.user.telegram_id if service.user else None
            name = service.name or f"{service.service_type} #{service.id}"
            service_id = service.id
            try:
                await ServiceManager.delete_service(db, service)
            except Exception as e:  # noqa: BLE001 — одна ошибка не должна рвать проход
                logger.error(
                    "Не удалось удалить просроченную услугу %s: %s", service_id, e
                )
                continue
            deleted += 1
            logger.info(
                "Удалена просроченная услуга %s (тип %s)",
                service_id,
                service.service_type,
            )
            if bot is None or not telegram_id:
                continue
            try:
                await bot.send_message(
                    telegram_id,
                    expired_deletion_text(name),
                    reply_markup=expired_deletion_kb(),
                    parse_mode="HTML",
                )
            except TelegramForbiddenError as e:
                # Заблокировал бота — услуга уже удалена, повторять незачем.
                logger.warning(
                    "Пользователь telegram_id=%s недоступен в боте: %s",
                    telegram_id,
                    e,
                )
            except TelegramAPIError as e:
                logger.error(
                    "Не удалось сообщить telegram_id=%s об удалении услуги %s: %s",
                    telegram_id,
                    service_id,
                    e,
                )
    if deleted:
        logger.info("🗑 Просроченных услуг удалено: %s", deleted)
    return deleted


async def run_expired_cleanup(bot: Bot | None) -> None:
    """Бесконечный цикл удаления просроченных услуг (отменяется при остановке)."""
    interval = max(EXPIRY_CLEANUP_INTERVAL_MINUTES, 1) * 60
    logger.info(
        "✅ Удаление просроченных услуг запущено (раз в %s мин, грейс %s ч.)",
        EXPIRY_CLEANUP_INTERVAL_MINUTES,
        EXPIRY_CLEANUP_GRACE_HOURS,
    )
    while True:
        try:
            await delete_expired_services(bot)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - фоновая задача не должна падать
            logger.error(f"Ошибка удаления просроченных услуг: {e}")
        await asyncio.sleep(interval)
