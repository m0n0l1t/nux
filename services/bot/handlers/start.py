from datetime import datetime

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import is_admin_telegram_id
from db.repositories import InviteRepository, UserRepository
from services.bot.keyboards import get_back_kb, get_main_menu_kb
from services.bot.states import AuthState
from services.bot.utils.db_helpers import get_db_session, logger

router = Router()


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
async def cmd_start(message: Message, state: FSMContext):
    """Главная команда — проверяет авторизацию"""
    from_user = message.from_user
    if from_user is None:
        return
    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, from_user.id)
        auto_registered = False

        # Администратор регистрируется автоматически по Telegram ID из .env
        if not user and is_admin_telegram_id(from_user.id):
            user = await _auto_register_admin(db, message)
            auto_registered = user is not None

        if user:
            greeting = (
                "✅ <b>Вы автоматически зарегистрированы как администратор!</b>\n\n"
                if auto_registered
                else f"👋 <b>С возвращением, {user.username}!</b>\n\n"
            )
            await message.answer(
                f"{greeting}"
                f"💰 Баланс: <b>{user.balance_stars:.1f} ⭐️</b>\n"
                f"📅 Аккаунт создан: {user.created_at.strftime('%d.%m.%Y')}\n\n"
                f"Используйте меню ниже 👇",
                parse_mode="HTML",
                reply_markup=get_main_menu_kb(from_user.id)
            )
            await state.clear()
        else:
            kb = InlineKeyboardBuilder()
            kb.button(text="🔑 У меня есть инвайт", callback_data="auth_invite")
            kb.button(text="ℹ️ Как получить инвайт?", callback_data="auth_help")
            kb.adjust(1)
            await message.answer(
                "👋 <b>Добро пожаловать в NuxClub!</b>\n\n"
                "🔐 Для доступа к услугам необходим инвайт-код.\n\n"
                "Выберите действие:",
                parse_mode="HTML",
                reply_markup=kb.as_markup()
            )


@router.callback_query(lambda c: c.data == "auth_invite")
async def auth_invite_handler(callback: CallbackQuery, state: FSMContext):
    """Начинаем процесс регистрации через инвайт"""
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    await callback.message.edit_text(
        "🔑 <b>Регистрация</b>\n\n"
        "Введите ваш <b>инвайт-код</b>:\n"
        "<i>(его вы получали при регистрации на сайте или от друга)</i>",
        parse_mode="HTML"
    )
    await state.set_state(AuthState.waiting_for_invite_code)
    await callback.answer()


@router.callback_query(lambda c: c.data == "auth_help")
async def auth_help_handler(callback: CallbackQuery):
    """Помощь по получению инвайта"""
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    await callback.message.edit_text(
        "ℹ️ <b>Как начать?</b>\n\n"
        "1️⃣ Получите инвайт-код от друга или администратора\n"
        "2️⃣ Введите инвайт здесь — вы зарегистрируетесь автоматически\n"
        "3️⃣ (Опционально) Зарегистрируйтесь на сайте с тем же инвайтом,\n"
        "   чтобы установить логин и пароль для веб-кабинета\n\n"
        "💡 Один инвайт = один пользователь!",
        parse_mode="HTML",
        reply_markup=get_back_kb("back_to_start")
    )
    await callback.answer()


@router.callback_query(lambda c: c.data == "back_to_start")
async def back_to_start(callback: CallbackQuery, state: FSMContext):
    """Возврат к начальному экрану"""
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    await state.clear()
    await cmd_start(callback.message, state)
    await callback.answer()


@router.message(AuthState.waiting_for_invite_code)
async def process_invite_code(message: Message, state: FSMContext):
    """Обработка введённого инвайт-кода"""
    from_user = message.from_user
    if from_user is None or not message.text:
        return
    invite_code = message.text.strip()
    async with (get_db_session() as db):
        invite = await InviteRepository.get_by_code(db, invite_code)
        if not invite or (invite.expires_at and invite.expires_at < datetime.now()):
            kb = InlineKeyboardBuilder()
            kb.button(text="🔄 Попробовать снова", callback_data="auth_invite")
            kb.button(text="🏠 На главную", callback_data="back_to_start")
            kb.adjust(1)
            await message.answer(
                "❌ <b>Неверный или истёкший инвайт-код</b>\n\n"
                "Проверьте правильность и попробуйте снова.",
                parse_mode="HTML",
                reply_markup=kb.as_markup()
            )
            return

        if invite.used_by_user_id:
            existing_user = await UserRepository.get_by_id(db,invite.used_by_user_id)
            if existing_user:
                if existing_user.telegram_id is None:
                    await UserRepository.link_telegram_id(db, invite.used_by_user_id, from_user.id)

                if existing_user.telegram_id != from_user.id:
                    kb = InlineKeyboardBuilder()
                    kb.button(text="🔄 Попробовать снова", callback_data="auth_invite")
                    kb.button(text="🏠 На главную", callback_data="back_to_start")
                    kb.adjust(1)
                    await message.answer(
                        "❌ <b>Неверный или истёкший инвайт-код</b>\n\n"
                        "Проверьте правильность и попробуйте снова.",
                        parse_mode="HTML",
                        reply_markup=kb.as_markup()
                    )
                    return

                await message.answer(
                    f"✅ <b>Вы уже зарегистрированы как {existing_user.username}!</b>\n\n"
                    f"💰 Баланс: <b>{existing_user.balance_stars:.1f} ⭐️</b>",
                    parse_mode="HTML",
                    reply_markup=get_main_menu_kb(from_user.id)
                )
                await state.clear()
                return

        existing = await UserRepository.get_by_telegram_id(db, from_user.id)
        if existing:
            await message.answer(
                f"✅ <b>Вы уже зарегистрированы!</b>\n\n"
                f"👤 Пользователь: <b>{existing.username}</b>\n"
                f"💰 Баланс: <b>{existing.balance_stars:.1f} ⭐️</b>\n\n"
                f"Теперь используйте меню 👇",
                parse_mode="HTML",
                reply_markup=get_main_menu_kb(from_user.id)
            )
            await state.clear()
            return

        try:
            tg_id = from_user.id
            username = from_user.username or f'user_{tg_id}'
            user = await UserRepository.create_from_telegram(db, username,
                                                        tg_id, invite_code)
            invite.used_by_user_id = user.id
            invite.used_at = datetime.now()
            await db.commit()
            await message.answer(
                f"🎉 <b>Регистрация успешна!</b>\n\n"                
                f"💰 Баланс: <b>{user.balance_stars:.1f} ⭐️</b>\n\n"
                f"💡 Теперь вы можете зарегистрироваться на сайте с этим же инвайт-кодом,\n"
                f"чтобы установить логин и пароль.\n\n"
                f"Используйте меню 👇",
                parse_mode="HTML",
                reply_markup=get_main_menu_kb(from_user.id)
            )
        # Ошибка регистрации не должна ронять обработчик
        except Exception as e:  # noqa: BLE001
            logger.error(f"Registration error: {e}")
            await message.answer(
                "❌ <b>Ошибка при регистрации</b>\n\n"
                "Попробуйте позже или обратитесь к администратору.",
                parse_mode="HTML",
                reply_markup=get_back_kb("back_to_start")
            )
        await state.clear()