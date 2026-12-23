import logging
from html import escape

from aiogram import Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import (
    DONATION_ALERTS_CURRENCY,
    DONATION_ALERTS_DONATION_URL,
    DONATION_ALERTS_ENABLED,
    DONATION_SERVICE_PRICE,
    SITE_URL,
    SUBSCRIPTION_PERIOD_DAYS,
    donation_amount,
)
from db.repositories import DonationRepository, ServiceRepository, UserRepository
from services.bot.utils.db_helpers import get_db_session
from services.bot.utils.navigation import page_from_callback, show_screen

router = Router()
logger = logging.getLogger(__name__)

# Префикс callback_data проверки платежа
CHECK_PREFIX = "donate_check_"


def _format_amount(amount: float) -> str:
    """Сумма без лишних нулей: 100.0 -> «100», 99.5 -> «99.5»."""
    return f"{amount:g}"


async def _render_intent(callback: CallbackQuery, db, user, services_count: int) -> None:
    """Показывает код для доната и ссылку на страницу оплаты.

    Платёж покрывает все услуги пользователя: сумма считается по их числу, а
    дни после подтверждения получит каждая услуга.
    """
    try:
        payment = await DonationRepository.create_intent(db, user.id, services_count)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    text = (
        "💳 <b>Оплата через DonationAlerts</b>\n\n"
        f"Услуг: <b>{services_count}</b> — дни добавятся каждой\n"
        f"Сумма: <b>{_format_amount(payment.amount)} {payment.currency}</b>\n"
        f"Даёт дней: <b>{payment.days}</b> каждой услуге\n\n"
        "1. Перейдите по ссылке и отправьте донат.\n"
        "2. В сообщении к донату укажите код (нажмите, чтобы скопировать):\n"
        f"<code>{payment.code}</code>\n\n"
        "3. Вернитесь сюда и нажмите «✅ Проверить оплату».\n\n"
        "⚠️ Без кода в сообщении платёж не найдётся."
    )

    kb = InlineKeyboardBuilder()
    if DONATION_ALERTS_DONATION_URL:
        kb.row(
            InlineKeyboardButton(
                text="💳 Перейти к оплате", url=DONATION_ALERTS_DONATION_URL
            )
        )
    kb.row(
        InlineKeyboardButton(
            text="✅ Проверить оплату", callback_data=f"{CHECK_PREFIX}{payment.id}"
        )
    )
    # Та же проверка в браузере: кнопка не нужна, страница опрашивает статус сама
    kb.row(
        InlineKeyboardButton(
            text="🌐 Страница оплаты",
            url=f"{SITE_URL}/donations/pay/{payment.code}",
        )
    )
    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="donate"))
    await show_screen(callback, text, kb.as_markup())


@router.callback_query(lambda c: c.data == "donate")
async def show_donation_summary(callback: CallbackQuery):
    """Сводка оплаты: сумма считается по числу услуг пользователя."""
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    if not DONATION_ALERTS_ENABLED:
        await callback.answer(
            "Оплата через DonationAlerts пока недоступна", show_alert=True
        )
        return

    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return

        services = await ServiceRepository.get_by_user(db, user.id)
        if not services:
            await callback.answer(
                "Сначала создайте услугу — оплачивать пока нечего",
                show_alert=True,
            )
            return

        count = len(services)
        total = donation_amount(count)

    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=f"💳 Получить код на {_format_amount(total)} "
            f"{DONATION_ALERTS_CURRENCY}",
            callback_data="donate_pay",
        )
    )
    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))

    text = (
        "💳 <b>Оплата донатом</b>\n\n"
        f"Услуг: <b>{count}</b>\n"
        f"Цена: <b>{_format_amount(DONATION_SERVICE_PRICE)} "
        f"{DONATION_ALERTS_CURRENCY}</b> за услугу за {SUBSCRIPTION_PERIOD_DAYS} дней\n"
        f"К оплате: <b>{_format_amount(total)} {DONATION_ALERTS_CURRENCY}</b>\n\n"
        f"После проверки платежа <b>{SUBSCRIPTION_PERIOD_DAYS}</b> дней добавится "
        "каждой услуге."
    )
    await show_screen(callback, text, kb.as_markup())
    await callback.answer()


@router.callback_query(lambda c: c.data == "donate_pay")
async def create_donation(callback: CallbackQuery):
    """Создаёт платёж за все услуги и показывает код для доната."""
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return

        services = await ServiceRepository.get_by_user(db, user.id)
        if not services:
            await callback.answer(
                "Сначала создайте услугу — оплачивать пока нечего",
                show_alert=True,
            )
            return

        await _render_intent(callback, db, user, len(services))

    await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith(CHECK_PREFIX))
async def check_payment(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return

    payment_id = page_from_callback(callback.data)

    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return

        payment = await DonationRepository.get_by_id(db, payment_id, user.id)
        if not payment:
            await callback.answer("Платёж не найден", show_alert=True)
            return

        try:
            payment = await DonationRepository.verify(db, payment)
        except Exception:  # сеть и токены DonationAlerts
            logger.exception("DonationAlerts verify failed")
            await callback.answer(
                "Не удалось проверить оплату, попробуйте позже", show_alert=True
            )
            return

        if payment.status != "success":
            await callback.answer(
                "Донат не найден. Проверьте код в сообщении и попробуйте через минуту.",
                show_alert=True,
            )
            return

        all_services = bool(payment.all_services)
        service = None
        services_count = 0
        if all_services:
            services = await ServiceRepository.get_by_user(db, user.id)
            services_count = len(services)
        elif payment.service_id is not None:
            service = await ServiceRepository.get_by_id(db, payment.service_id, user.id)

    credited = DonationRepository.credited_days(payment)
    if all_services:
        text = (
            "✅ <b>Оплата получена!</b>\n\n"
            f"Начислено дней: <b>{credited}</b> каждой услуге\n"
            f"Услуг обновлено: <b>{services_count}</b>."
        )
    elif service is not None:
        expires = service.expiration_date.strftime("%d.%m.%Y")
        text = (
            "✅ <b>Оплата получена!</b>\n\n"
            f"Начислено дней: <b>{credited}</b>\n"
            f"Услуга «{escape(service.name)}» действует до <b>{expires}</b>."
        )
    else:
        text = (
            "✅ <b>Оплата получена!</b>\n\n"
            f"Начислено дней: <b>{credited}</b>, "
            "но услуга уже удалена — напишите администратору."
        )

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="💳 Ещё оплата", callback_data="donate"))
    kb.row(InlineKeyboardButton(text="🔙 В меню", callback_data="back_to_menu"))
    await show_screen(callback, text, kb.as_markup())
    await callback.answer("✅ Оплата зачислена")
