"""Мобильный: подписки VLESS через Remnawave.

Пользователь создаёт подписку VLESS прямо из бота, получает ссылку на
подписку и может удалить её. Все обращения к Remnawave идут через
`RemnawaveRepository`; наружу — только экраны и кнопки.
"""

from html import escape

from aiogram import Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.roles import is_lifetime_expiration
from core.utils import days_left
from db.repositories import (
    RemnawaveRepository,
    ServiceRepository,
    UserRepository,
)
from services.bot.keyboards import get_back_kb, get_vless_options
from services.bot.utils.db_helpers import get_db_session, logger
from services.bot.utils.navigation import (
    page_from_callback,
    paginate,
    pagination_row,
    show_screen,
)

router = Router()

# Префикс пагинации списка подписок
VLESS_LIST_PREFIX = "vless_list_page"


def _expires_in(service) -> str:
    """Срок подписки строкой: «бессрочно», «12 дн.» или заглушка."""
    if not service.expiration_date:
        return "—"
    if is_lifetime_expiration(service.expiration_date):
        return "бессрочно"
    return f"{days_left(service.expiration_date)} дн."


async def _render_list(callback: CallbackQuery, page: int) -> bool:
    """Экран со списком подписок пользователя и пагинацией.

    Возвращает False, если пользователь не авторизован (ответ уже отправлен).
    """
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return False
        services = await ServiceRepository.get_by_telegram_id(
            db, callback.from_user.id, "remnawave"
        )

    if not services:
        await show_screen(
            callback,
            "📱 <b>Мобильный</b>\n\n"
            "У вас нет подписок. Создайте первую через меню.",
            get_vless_options(),
        )
        return True

    page_services, page, total_pages = paginate(services, page)
    kb = InlineKeyboardBuilder()
    for s in page_services:
        status_icon = "✅" if s.is_active else "⛔️"
        kb.button(
            text=f"{status_icon} {s.name or s.id} · {_expires_in(s)}",
            callback_data=f"vless_detail_{s.id}",
        )
    kb.adjust(1)

    pager = pagination_row(VLESS_LIST_PREFIX, page, total_pages)
    if pager:
        kb.row(*pager)
    kb.row(InlineKeyboardButton(text="➕ Создать подписку", callback_data="vless_create"))
    kb.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))

    text = f"📱 <b>Мобильный</b>\n\nВсего подписок: <b>{len(services)}</b>"
    if total_pages > 1:
        text += f"\nСтраница {page + 1}/{total_pages}"
    text += "\n\nВыберите подписку:"
    await show_screen(callback, text, kb.as_markup())
    return True


def _detail_text(service) -> str:
    link = (
        f"<code>{escape(service.link)}</code>"
        if service.link
        else "—"
    )
    status = "✅ Активна" if service.is_active else "⛔️ Неактивна"
    return (
        f"📱 <b>{escape(service.name)}</b>\n\n"
        f"Статус: {status}\n"
        f"⏳ Осталось: <b>{_expires_in(service)}</b>\n"
        f"🔗 Ссылка на подписку:\n{link}"
    )


def _detail_kb(service) -> InlineKeyboardBuilder:
    kb = InlineKeyboardBuilder()
    if service.link:
        kb.row(
            InlineKeyboardButton(text="🚀 Открыть подписку", url=service.link)
        )
    kb.button(text="🗑 Удалить", callback_data=f"vless_delete_{service.id}")
    kb.adjust(1)
    kb.row(InlineKeyboardButton(text="🔙 К списку", callback_data="vless_list"))
    return kb


@router.callback_query(lambda c: c.data == "vless")
async def show_vless_options(callback: CallbackQuery):
    await show_screen(
        callback,
        "📱 <b>Мобильный</b>\n\n"
        "Подписка VLESS через Remnawave. Выберите действие:",
        get_vless_options(),
    )
    await callback.answer()


@router.callback_query(lambda c: c.data == "vless_create")
async def create_vless(callback: CallbackQuery):
    """Создаёт подписку с забавным названием — вводить его не нужно."""
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return

        try:
            svc = await RemnawaveRepository.create_for_user(db, user.id)
        except Exception as e:  # noqa: BLE001 - ошибка внешнего API Remnawave
            logger.exception("Не удалось создать подписку Remnawave: %s", e)
            # Текст ошибки может содержать угловые скобки и ломает HTML
            await show_screen(
                callback,
                f"❌ Ошибка создания подписки: {escape(str(e)[:300])}",
                get_back_kb("vless"),
            )
        else:
            await show_screen(
                callback,
                f"✅ <b>Подписка «{escape(svc.name)}» создана!</b>\n\n"
                + _detail_text(svc),
                _detail_kb(svc).as_markup(),
            )
    await callback.answer()


@router.callback_query(lambda c: c.data == "vless_list")
async def list_vless(callback: CallbackQuery):
    if await _render_list(callback, 0):
        await callback.answer()


@router.callback_query(
    lambda c: c.data and c.data.startswith(f"{VLESS_LIST_PREFIX}_")
)
async def list_vless_page(callback: CallbackQuery):
    if not callback.data:
        await callback.answer()
        return
    if await _render_list(callback, page_from_callback(callback.data)):
        await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("vless_detail_"))
async def vless_detail(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    service_id = page_from_callback(callback.data)
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return
        svc = await ServiceRepository.get_by_id(db, service_id, user.id)
        if not svc:
            await callback.answer("Подписка не найдена", show_alert=True)
            return
        await show_screen(callback, _detail_text(svc), _detail_kb(svc).as_markup())
    await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("vless_delete_"))
async def vless_delete_ask(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    service_id = page_from_callback(callback.data)
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return
        svc = await ServiceRepository.get_by_id(db, service_id, user.id)
        if not svc:
            await callback.answer("Подписка не найдена", show_alert=True)
            return

        kb = InlineKeyboardBuilder()
        kb.button(
            text="✅ Да, удалить",
            callback_data=f"vless_confirm_{svc.id}",
        )
        kb.button(
            text="↩️ Отмена",
            callback_data=f"vless_detail_{svc.id}",
        )
        kb.adjust(1)
        await show_screen(
            callback,
            "⚠️ <b>Удаление подписки</b>\n\n"
            f"Подписка «{escape(svc.name)}» будет удалена из Remnawave и из базы.\n\n"
            "Действие необратимо.",
            kb.as_markup(),
        )
    await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("vless_confirm_"))
async def vless_delete(callback: CallbackQuery):
    if not callback.data:
        await callback.answer()
        return
    service_id = page_from_callback(callback.data)
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return
        svc = await ServiceRepository.get_by_id(db, service_id, user.id)
        if not svc:
            await callback.answer("Подписка не найдена", show_alert=True)
            return
        try:
            await RemnawaveRepository.delete(db, svc)
        except Exception as e:  # noqa: BLE001 - ошибка внешнего API Remnawave
            logger.exception("Не удалось удалить подписку Remnawave: %s", e)
            await callback.answer(
                "❌ Не удалось удалить подписку. Попробуйте позже.",
                show_alert=True,
            )
            return
    await callback.answer("✅ Подписка удалена")
    await _render_list(callback, 0)
