"""Услуги пользователя: список, карточка, удаление и тарифы.

Баланса звёзд в интерфейсе больше нет: оплата и продление — только донатом
(`services/bot/handlers/donations.py`).
"""

from aiogram import Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import (
    DONATION_ALERTS_CURRENCY,
    DONATION_ALERTS_ENABLED,
    DONATION_ALERTS_PLANS,
)
from db.repositories import (
    ServiceManager,
    ServiceRepository,
    UserRepository,
)
from services.bot.utils.db_helpers import get_db_session
from services.bot.utils.navigation import (
    page_from_callback,
    paginate,
    pagination_row,
    show_screen,
)

router = Router()

# Префикс пагинации списка услуг
SERVICES_PREFIX = "my_services_page"


# ---- Вспомогательные функции клавиатур ----
def get_service_actions_kb(service_id: int):
    """Клавиатура для управления конкретным сервисом.

    Продление — только донатом: отдельной кнопки оплаты звёздами нет.
    """
    kb = InlineKeyboardBuilder()
    kb.button(text="💳 Оплатить донатом", callback_data="donate")
    kb.button(text="🗑 Удалить", callback_data=f"delete_service_{service_id}")
    kb.button(text="🔙 Назад к сервисам", callback_data="my_services")
    kb.adjust(1)
    return kb.as_markup()


async def _render_services(callback: CallbackQuery, page: int) -> bool:
    """Единый экран со списком услуг пользователя и пагинацией.

    Возвращает False, если пользователь не авторизован (ответ уже отправлен).
    """
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return False
        services = await ServiceRepository.get_by_user(db, user.id)

    if not services:
        kb = InlineKeyboardBuilder()
        kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))
        await show_screen(
            callback,
            "📋 <b>Ваши услуги</b>\n\n"
            "У вас пока нет услуг. Создайте новую услугу в главном меню.",
            kb.as_markup(),
        )
        return True

    page_services, page, total_pages = paginate(services, page)
    kb = InlineKeyboardBuilder()
    for srv in page_services:
        status_icon = "✅" if srv.is_active else "⛔️"
        name = srv.name or f"{srv.service_type} #{srv.id}"
        expires = srv.expiration_date.strftime("%d.%m.%Y") if srv.expiration_date else "—"
        kb.button(
            text=f"{status_icon} {name} (до {expires})",
            callback_data=f"service_detail_{srv.id}",
        )
    kb.adjust(1)

    pager = pagination_row(SERVICES_PREFIX, page, total_pages)
    if pager:
        kb.row(*pager)
    kb.row(InlineKeyboardButton(text="🔄 Обновить", callback_data="refresh_services"))
    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))

    text = f"📋 <b>Ваши услуги</b>\n\nВсего услуг: <b>{len(services)}</b>"
    if total_pages > 1:
        text += f"\nСтраница {page + 1}/{total_pages}"
    text += "\n\nВыберите услугу для управления:"
    await show_screen(callback, text, kb.as_markup())
    return True


# ---- Обработчики ----
@router.callback_query(lambda c: c.data == "my_services")
async def show_services(callback: CallbackQuery):
    if await _render_services(callback, 0):
        await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith(f"{SERVICES_PREFIX}_"))
async def services_page(callback: CallbackQuery):
    if not callback.data:
        await callback.answer()
        return
    if await _render_services(callback, page_from_callback(callback.data)):
        await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("service_detail_"))
async def service_detail(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    service_id = page_from_callback(callback.data)
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Пользователь не найден", show_alert=True)
            return

        service = await ServiceRepository.get_by_id(db, service_id, user_id=user.id)
        if not service:
            await callback.answer("Услуга не найдена", show_alert=True)
            return

        # Собираем информацию
        type_names = {
            'wireguard': '🔐 NuxGuard (WireGuard)',
            'remnawave': '🌐 NuxVLESS (Remnawave)',
        }
        type_display = type_names.get(service.service_type, service.service_type)

        status_text = "Активна" if service.is_active else "Неактивна"
        expires = service.expiration_date.strftime("%d.%m.%Y %H:%M") if service.expiration_date else "—"
        server_info = f"Сервер: {service.server_ip}" if service.server_ip else "Сервер не указан"

        text = (
            f"📌 <b>{service.name}</b>\n"
            f"Тип: {type_display}\n"
            f"Статус: {status_text}\n"
            f"Действует до: {expires}\n"
            f"{server_info}\n"
            f"Ссылка: {service.link or '—'}"
        )

        await show_screen(
            callback,
            text,
            get_service_actions_kb(service.id),
        )
    await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("delete_service_"))
async def delete_service(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    service_id = page_from_callback(callback.data)
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Пользователь не найден", show_alert=True)
            return

        service = await ServiceRepository.get_by_id(db, service_id, user_id=user.id)
        if not service:
            await callback.answer("Услуга не найдена", show_alert=True)
            return

        # Удаляем через ServiceManager (удаляет и внешний ресурс)
        success = await ServiceManager.delete_service_by_params(
            db, user.id, service.name, service.service_type
        )
        if not success:
            await callback.answer("❌ Ошибка удаления услуги", show_alert=True)
            return

    # Возвращаемся к обновлённому списку услуг в том же сообщении
    await callback.answer("✅ Услуга удалена")
    await _render_services(callback, 0)


@router.callback_query(lambda c: c.data == "refresh_services")
async def refresh_services(callback: CallbackQuery):
    if await _render_services(callback, 0):
        await callback.answer("🔄 Список обновлён")


@router.callback_query(lambda c: c.data == "tariffs")
async def show_tariffs(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    donation_available = bool(DONATION_ALERTS_ENABLED and DONATION_ALERTS_PLANS)
    text = (
        "📋 <b>Тарифы NuxClub</b>\n\n"
        "🔐 <b>NuxGuard (WireGuard)</b>\n"
        "• Безлимитный тариф\n"
        "• Без ограничений по трафику\n\n"
        "🌐 <b>NuxVLESS (Remnawave)</b>\n"
        "• Подписка VLESS по запросу\n\n"
        "💳 <b>Оплата донатом</b>\n"
    )
    if donation_available:
        for plan in DONATION_ALERTS_PLANS:
            text += (
                f"• {plan['days']} дней — "
                f"{plan['amount']:g} {DONATION_ALERTS_CURRENCY}\n"
            )
        text += "Дни добавляются к выбранной услуге."
    else:
        text += "Временно недоступна — обратитесь к администратору."
    kb = InlineKeyboardBuilder()
    if donation_available:
        kb.button(text="💳 Оплатить донатом", callback_data="donate")
    kb.button(text="🔙 Назад", callback_data="back_to_menu")
    kb.adjust(1)
    await show_screen(callback, text, kb.as_markup())
    await callback.answer()
