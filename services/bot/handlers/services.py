from html import escape

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    Message,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.utils import days_left
from db.repositories import (
    ProxyRepository,
    ServiceRepository,
    UserRepository,
    WireGuardRepository,
)
from services.amnezia.wireguard_models import (
    client_config_text,
    parse_connection_info,
)
from services.bot.keyboards import get_back_kb, get_wg_options
from services.bot.states import CreateWGState
from services.bot.utils.db_helpers import get_db_session, logger
from services.bot.utils.navigation import (
    page_from_callback,
    paginate,
    pagination_row,
    remember_screen,
    show_saved_screen,
    show_screen,
)

router = Router()

# Префикс пагинации списка NuxGuard-конфигов
WG_LIST_PREFIX = "wg_list_page"


def _expires_in(service) -> str:
    """Сколько дней осталось у сервиса, с заглушкой для пустой даты."""
    if not service.expiration_date:
        return "—"
    return str(days_left(service.expiration_date))


async def _render_wg_list(callback: CallbackQuery, page: int) -> bool:
    """Единый экран со списком NuxGuard-конфигов и пагинацией.

    Возвращает False, если пользователь не авторизован (ответ уже отправлен).
    """
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return False
        services = await ServiceRepository.get_by_telegram_id(
            db, callback.from_user.id, "wireguard"
        )

    if not services:
        await show_screen(
            callback,
            "🔐 <b>NuxGuard</b>\n\n"
            "У вас нет конфигов. Создайте первый через меню.",
            get_wg_options(),
        )
        return True

    page_services, page, total_pages = paginate(services, page)
    kb = InlineKeyboardBuilder()
    for s in page_services:
        status_icon = "✅" if s.is_active else "⛔️"
        kb.button(
            text=f"{status_icon} {s.name or s.id} · {_expires_in(s)} дн.",
            callback_data=f"wg_detail_{s.id}",
        )
    kb.adjust(1)

    pager = pagination_row(WG_LIST_PREFIX, page, total_pages)
    if pager:
        kb.row(*pager)
    kb.row(InlineKeyboardButton(text="➕ Создать новый конфиг", callback_data="wg_create"))
    kb.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))

    text = f"🔐 <b>NuxGuard</b>\n\nВсего конфигов: <b>{len(services)}</b>"
    if total_pages > 1:
        text += f"\nСтраница {page + 1}/{total_pages}"
    text += "\n\nВыберите конфиг:"
    await show_screen(callback, text, kb.as_markup())
    return True


@router.callback_query(lambda c: c.data == "wg")
async def show_wg_options(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await show_screen(
        callback,
        "🔐 <b>NuxGuard</b>\n\nВыберите действие:",
        get_wg_options(),
    )
    await callback.answer()


@router.callback_query(lambda c: c.data == "proxy")
async def show_proxy(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return
        name = f'{callback.from_user.username}_proxy'
        proxy = await ServiceRepository.get_by_user_name_type(db,  user.id, name, 'proxy')
        if not proxy:
            try:
                proxy = await ProxyRepository.create(db, user.id, name)
            except Exception as e:  # noqa: BLE001 - внешний API Telemt
                logger.error(f"Proxy create error: {e}")
                await callback.answer(
                    "❌ Не удалось создать прокси. Попробуйте позже.",
                    show_alert=True,
                )
                return
        text = (
            f"📡 <b>NuxTunnel</b>\n\n"
            f"📛 Название: {proxy.name}\n"
            f"⏳ Осталось дней: {_expires_in(proxy)}\n\n"
            f"Нажмите кнопку ниже, чтобы подключить прокси."
        )
        kb = InlineKeyboardBuilder()
        if proxy.link:
            kb.row(
                InlineKeyboardButton(text="🚀 Подключить прокси", url=proxy.link)
            )
        kb.row(InlineKeyboardButton(text="🔙 Назад в меню", callback_data="back_to_menu"))
        await show_screen(callback, text, kb.as_markup())
    await callback.answer()


@router.callback_query(lambda c: c.data == "wg_list")
async def list_wg(callback: CallbackQuery):
    if await _render_wg_list(callback, 0):
        await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith(f"{WG_LIST_PREFIX}_"))
async def list_wg_page(callback: CallbackQuery):
    if not callback.data:
        await callback.answer()
        return
    if await _render_wg_list(callback, page_from_callback(callback.data)):
        await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("wg_detail_"))
async def wg_detail(callback: CallbackQuery):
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
            await callback.answer("Услуга не найдена", show_alert=True)
            return
        address, public_key = parse_connection_info(svc.link)

        text = (
            f"🔐 <b>{svc.name}</b>\n"
            f"⏳ Осталось дней: <b>{_expires_in(svc)}</b>\n"
            f"🌐 Адрес: <code>{address or '—'}</code>\n"
            f"🔑 Ключ: <code>{public_key or '—'}</code>"
        )
        kb = InlineKeyboardBuilder()
        kb.button(text="📥 Скачать конфиг", callback_data=f"download_{svc.id}")
        kb.button(text="🗑 Удалить", callback_data=f"delete_wg_{svc.id}")
        kb.adjust(2)
        kb.row(InlineKeyboardButton(text="🔙 К списку", callback_data="wg_list"))
        await show_screen(callback, text, kb.as_markup())
    await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith("download_"))
async def download_config(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    service_id = page_from_callback(callback.data)
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь", show_alert=True)
            return
        svc = await ServiceRepository.get_by_id(db, service_id, user.id)
        if not svc or not svc.link:
            await callback.answer("Услуга не найдена", show_alert=True)
            return
        try:
            config = client_config_text(svc.link)
        except Exception as e:  # noqa: BLE001 - повреждённая ссылка-конфиг
            logger.error(f"WireGuard config decode error: {e}")
            await callback.answer(
                "❌ Не удалось подготовить конфиг. Обратитесь к администратору.",
                show_alert=True,
            )
            return
        file_data = config.encode('utf-8')
        await callback.message.answer_document(
            BufferedInputFile(file_data, filename=f"nuxguard_{callback.from_user.first_name}_{svc.name}.conf")
        )
    await callback.answer("📥 Конфиг отправлен")


@router.callback_query(lambda c: c.data and c.data.startswith("delete_wg_"))
async def delete_wg(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return
    service_id = page_from_callback(callback.data)
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь", show_alert=True)
            return
        svc = await ServiceRepository.get_by_id(db, service_id, user.id)
        if not svc:
            await callback.answer("Услуга не найдена", show_alert=True)
            return
        try:
            await WireGuardRepository.delete(db, svc)
        except Exception as e:  # noqa: BLE001 - ошибка внешнего API Amnesia
            logger.error(f"WireGuard delete error: {e}")
            await callback.answer("❌ Ошибка удаления услуги", show_alert=True)
            return
    await callback.answer("✅ Услуга удалена")
    await _render_wg_list(callback, 0)


@router.callback_query(lambda c: c.data == "wg_create")
async def create_wg_prompt(callback: CallbackQuery, state: FSMContext):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    # Возвращаемся в этот же экран после ввода названия
    await remember_screen(state, callback.message)
    await show_screen(
        callback,
        "➕ <b>Создание NuxGuard</b>\n\n"
        "Введите название услуги:\n<i>(например, 'Мой сервер')</i>\n\n"
        "Отмена — /cancel",
        get_back_kb("wg"),
    )
    await state.set_state(CreateWGState.waiting_for_name)
    await callback.answer()


@router.message(CreateWGState.waiting_for_name)
async def create_wg_name(message: Message, state: FSMContext):
    from_user = message.from_user
    if from_user is None or not message.text:
        return
    name = message.text.strip()
    if not name:
        await message.answer("Название не может быть пустым. Попробуйте ещё раз.")
        return
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, from_user.id)
        if not user:
            await message.answer("Ошибка авторизации. Используйте /start")
            await state.clear()
            return
        try:
            await WireGuardRepository.create(db, user.id, name)
            await show_saved_screen(
                state,
                message.bot,
                f"✅ <b>Услуга NuxGuard '{name}' создана!</b>\n\n"
                f"Выберите действие:",
                get_wg_options(),
                fallback=message,
            )
        except Exception as e:  # noqa: BLE001 - показываем пользователю причину сбоя
            logger.error(f"WireGuard create error: {e}")
            # Текст ошибки может содержать угловые скобки (например,
            # "<class 'asyncpg.Error'>") и ломает HTML-разметку сообщения.
            await show_saved_screen(
                state,
                message.bot,
                f"❌ Ошибка создания: {escape(str(e)[:300])}",
                get_back_kb("wg"),
                fallback=message,
            )
    await state.clear()
