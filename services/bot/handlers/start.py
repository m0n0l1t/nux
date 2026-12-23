from datetime import datetime

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import is_admin_telegram_id
from db.repositories import InviteRepository, UserRepository
from services.bot.keyboards import get_back_kb, get_main_menu_kb
from services.bot.states import AuthState
from services.bot.utils.db_helpers import get_db_session, logger
from services.bot.utils.navigation import (
    remember_screen,
    show_saved_screen,
    show_screen,
)
from services.bot.utils.summary import services_summary

router = Router()

# Текст ошибки для неверного/истёкшего/чужого инвайта
INVITE_ERROR_TEXT = (
    "❌ <b>Неверный или истёкший инвайт-код</b>\n\n"
    "Проверьте правильность и попробуйте снова."
)

REGISTRATION_ERROR_TEXT = (
    "❌ <b>Ошибка при регистрации</b>\n\n"
    "Попробуйте позже или обратитесь к администратору."
)


def registered_screen(
    user, tid: int, auto_registered: bool = False, summary: str = ""
) -> tuple[str, InlineKeyboardMarkup]:
    """Экран авторизованного пользователя: приветствие + главное меню.

    `summary` — необязательная строка-сводка по услугам над меню.
    """
    if auto_registered:
        greeting = "✅ <b>Вы автоматически зарегистрированы как администратор!</b>\n\n"
    else:
        greeting = f"👋 <b>С возвращением, {user.username}!</b>\n\n"
    summary_line = f"{summary}\n\n" if summary else ""
    text = (
        f"{greeting}"
        f"📅 Аккаунт создан: {user.created_at.strftime('%d.%m.%Y')}\n\n"
        f"{summary_line}"
        f"Используйте меню ниже 👇"
    )
    return text, get_main_menu_kb(tid)


def auth_screen() -> tuple[str, InlineKeyboardMarkup]:
    """Экран неавторизованного пользователя: выбор действия."""
    kb = InlineKeyboardBuilder()
    kb.button(text="🔑 У меня есть инвайт", callback_data="auth_invite")
    kb.button(text="ℹ️ Как получить инвайт?", callback_data="auth_help")
    kb.adjust(1)
    text = (
        "👋 <b>Добро пожаловать в NuxClub!</b>\n\n"
        "🔐 Это закрытый клуб: вход по инвайт-коду.\n\n"
        "Выберите действие:"
    )
    return text, kb.as_markup()


def _invite_error_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🔄 Попробовать снова", callback_data="auth_invite")
    kb.button(text="🏠 На главную", callback_data="back_to_start")
    kb.adjust(1)
    return kb.as_markup()


def _linked_screen(username: str | None, tid: int) -> tuple[str, InlineKeyboardMarkup]:
    """Результат привязки Telegram к существующему аккаунту сайта."""
    target = f"аккаунту {username}" if username else "аккаунту сайта"
    text = (
        f"🔗 <b>Telegram привязан к {target}!</b>\n\n"
        f"Теперь на сайт можно входить по логину и паролю, а услугами "
        f"пользоваться здесь, в боте.\n\n"
        f"Используйте меню ниже 👇"
    )
    return text, get_main_menu_kb(tid)


async def _resolve_invite(db, from_user, invite_code: str) -> tuple[str, InlineKeyboardMarkup, bool]:
    """Обрабатывает код из бота: регистрация нового или привязка Telegram.

    Возвращает `(текст, клавиатура, успешно)`. При `успешно = False` сценарий
    ввода кода не завершается, чтобы пользователь мог попробовать снова.
    """
    try:
        invite = await InviteRepository.get_by_code(db, invite_code)
        if not invite or (invite.expires_at and invite.expires_at < datetime.now()):
            return INVITE_ERROR_TEXT, _invite_error_kb(), False

        # Инвайт уже привязан к аккаунту — связываем Telegram с ним
        if invite.used_by_user_id:
            existing_user = await UserRepository.get_by_id(db, invite.used_by_user_id)
            if not existing_user:
                return INVITE_ERROR_TEXT, _invite_error_kb(), False

            if existing_user.telegram_id is None:
                # Нельзя привязать Telegram, который уже занят другим аккаунтом
                tg_owner = await UserRepository.get_by_telegram_id(db, from_user.id)
                if tg_owner and tg_owner.id != existing_user.id:
                    return INVITE_ERROR_TEXT, _invite_error_kb(), False
                linked = await UserRepository.link_telegram_id(
                    db, existing_user.id, from_user.id
                )
                if not linked:
                    return INVITE_ERROR_TEXT, _invite_error_kb(), False
                return (*_linked_screen(existing_user.username, from_user.id), True)

            if existing_user.telegram_id != from_user.id:
                return INVITE_ERROR_TEXT, _invite_error_kb(), False

            already_text = (
                f"✅ <b>Вы уже зарегистрированы как {existing_user.username}!</b>\n\n"
                f"Используйте меню ниже 👇"
            )
            return already_text, get_main_menu_kb(from_user.id), True

        existing = await UserRepository.get_by_telegram_id(db, from_user.id)
        if existing:
            already_text = (
                f"✅ <b>Вы уже зарегистрированы!</b>\n\n"
                f"👤 Пользователь: <b>{existing.username}</b>\n\n"
                f"Теперь используйте меню 👇"
            )
            return already_text, get_main_menu_kb(from_user.id), True

        tg_id = from_user.id
        username = from_user.username or f"user_{tg_id}"
        user = await UserRepository.create_from_telegram(db, username, tg_id, invite_code)
        invite.used_by_user_id = user.id
        invite.used_at = datetime.now()
        await db.commit()
        success_text = (
            "🎉 <b>Регистрация успешна!</b>\n\n"
            "💡 Чтобы входить на сайт без Telegram, зарегистрируйтесь на сайте\n"
            "с этим же инвайт-кодом и задайте логин и пароль.\n\n"
            "Используйте меню 👇"
        )
        return success_text, get_main_menu_kb(from_user.id), True
    # Ошибка обработки не должна ронять обработчик
    except Exception as e:  # noqa: BLE001
        logger.error(f"Invite processing error: {e}")
        return REGISTRATION_ERROR_TEXT, get_back_kb("back_to_start"), False


async def _auto_register_admin(db, message: Message):
    """Автоматически регистрирует администратора по Telegram ID из ADMIN_TG.
    Не требует инвайта. Возвращает созданного пользователя или None при ошибке."""
    from_user = message.from_user
    if from_user is None:
        return None
    tg_id = from_user.id
    username = from_user.username or f"admin_{tg_id}"
    # username уникален — при занятости берём предсказуемый fallback
    if await UserRepository.get_by_username(db, username):
        username = f"admin_{tg_id}"
    try:
        user = await UserRepository.create_from_telegram(
            db, username=username, telegram_id=tg_id, invite_code=None
        )
        logger.info(f"✅ Администратор {tg_id} зарегистрирован автоматически")
        return user
    # Ловим любое исключение, чтобы отказ авторегистрации не ломал /start
    except Exception as e:  # noqa: BLE001
        logger.error(f"Admin auto-registration error: {e}")
        return None


@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext, command: CommandObject):
    """Главная команда — проверяет авторизацию.

    Если пришёл deep-link `/start <код>` (например, с кнопки «Привязать
    Telegram» на сайте), код обрабатывается как инвайт: бот либо регистрирует
    нового пользователя, либо привязывает Telegram к существующему аккаунту.
    """
    from_user = message.from_user
    if from_user is None:
        return

    async with get_db_session() as db:
        if command.args:
            text, markup, _ = await _resolve_invite(db, from_user, command.args.strip())
            await message.answer(text, parse_mode="HTML", reply_markup=markup)
            await state.clear()
            return

        user = await UserRepository.get_by_telegram_id(db, from_user.id)
        auto_registered = False

        # Администратор регистрируется автоматически по Telegram ID из .env
        if not user and is_admin_telegram_id(from_user.id):
            user = await _auto_register_admin(db, message)
            auto_registered = user is not None

        if user:
            summary = await services_summary(db, user)
            text, markup = registered_screen(
                user, from_user.id, auto_registered, summary
            )
        else:
            text, markup = auth_screen()
        await message.answer(text, parse_mode="HTML", reply_markup=markup)
    await state.clear()


@router.callback_query(lambda c: c.data == "auth_invite")
async def auth_invite_handler(callback: CallbackQuery, state: FSMContext):
    """Начинаем процесс регистрации через инвайт"""
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    # Запоминаем сообщение-меню: после ввода кода вернём его же к меню
    await remember_screen(state, callback.message)
    await show_screen(
        callback,
        "🔑 <b>Регистрация</b>\n\n"
        "Введите ваш <b>инвайт-код</b>:\n"
        "<i>(его вы получали при регистрации на сайте или от друга)</i>\n\n"
        "Отмена — /cancel",
        get_back_kb("back_to_start"),
    )
    await state.set_state(AuthState.waiting_for_invite_code)
    await callback.answer()


@router.callback_query(lambda c: c.data == "auth_help")
async def auth_help_handler(callback: CallbackQuery):
    """Помощь по получению инвайта"""
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    await show_screen(
        callback,
        "ℹ️ <b>Как начать?</b>\n\n"
        "1️⃣ Получите инвайт-код от друга или администратора\n"
        "2️⃣ Введите инвайт здесь — вы зарегистрируетесь автоматически\n"
        "3️⃣ (Опционально) Зарегистрируйтесь на сайте с тем же инвайтом,\n"
        "   чтобы установить логин и пароль для веб-кабинета\n\n"
        "💡 Один инвайт = один пользователь!",
        get_back_kb("back_to_start"),
    )
    await callback.answer()


@router.callback_query(lambda c: c.data == "back_to_start")
async def back_to_start(callback: CallbackQuery, state: FSMContext):
    """Возврат к начальному экрану"""
    await state.clear()
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if user:
            text, markup = registered_screen(
                user, callback.from_user.id, summary=await services_summary(db, user)
            )
        else:
            text, markup = auth_screen()
    await show_screen(callback, text, markup)
    await callback.answer()


@router.message(AuthState.waiting_for_invite_code)
async def process_invite_code(message: Message, state: FSMContext):
    """Обработка введённого инвайт-кода"""
    from_user = message.from_user
    if from_user is None or not message.text:
        return
    async with get_db_session() as db:
        text, markup, success = await _resolve_invite(db, from_user, message.text.strip())
    await show_saved_screen(state, message.bot, text, markup, fallback=message)
    if success:
        await state.clear()
