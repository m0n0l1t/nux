import logging
from html import escape

from aiogram import Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.config import (
    DONATION_ALERTS_CURRENCY,
    DONATION_ALERTS_DONATION_URL,
    DONATION_ALERTS_ENABLED,
    DONATION_ALERTS_PLANS,
    SITE_URL,
    get_donation_plan,
)
from db.repositories import DonationRepository, ServiceRepository, UserRepository
from services.bot.utils.db_helpers import get_db_session
from services.bot.utils.navigation import page_from_callback, show_screen

router = Router()
logger = logging.getLogger(__name__)

# Префиксы callback_data раздела
PLAN_PREFIX = "donate_plan_"
SERVICE_PREFIX = "donate_svc_"
CHECK_PREFIX = "donate_check_"


def _format_amount(amount: float) -> str:
    """Сумма без лишних нулей: 100.0 -> «100», 99.5 -> «99.5»."""
    return f"{amount:g}"


async def _render_intent(callback: CallbackQuery, db, user, service, plan) -> None:
    """Показывает код для доната и ссылку на страницу оплаты."""
    try:
        payment = await DonationRepository.create_intent(
            db, user.id, service.id, plan["id"]
        )
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    text = (
        "💳 <b>Оплата через DonationAlerts</b>\n\n"
        f"Услуга: <b>{escape(service.name)}</b>\n"
        f"Сумма: <b>{_format_amount(payment.amount)} {payment.currency}</b>\n"
        f"Даёт дней: <b>{payment.days}</b>\n\n"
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
async def show_donation_plans(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    if not DONATION_ALERTS_ENABLED or not DONATION_ALERTS_PLANS:
        await callback.answer(
            "Оплата через DonationAlerts пока недоступна", show_alert=True
        )
        return

    kb = InlineKeyboardBuilder()
    for plan in DONATION_ALERTS_PLANS:
        kb.button(
            text=(
                f"💳 {plan['days']} дней — "
                f"{_format_amount(plan['amount'])} {DONATION_ALERTS_CURRENCY}"
            ),
            callback_data=f"{PLAN_PREFIX}{plan['id']}",
        )
    kb.adjust(1)
    kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="back_to_menu"))

    text = (
        "💳 <b>Оплата через DonationAlerts</b>\n\n"
        "Выберите тариф — покажем ссылку и код для сообщения к донату.\n"
        "Дни добавятся к услуге автоматически после проверки платежа."
    )
    await show_screen(callback, text, kb.as_markup())
    await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith(PLAN_PREFIX))
async def choose_plan(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return

    plan = get_donation_plan(callback.data[len(PLAN_PREFIX):])
    if plan is None:
        await callback.answer("Тариф не найден", show_alert=True)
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

        if len(services) > 1:
            kb = InlineKeyboardBuilder()
            for srv in services:
                status_icon = "✅" if srv.is_active else "⛔️"
                kb.button(
                    text=f"{status_icon} {srv.name}",
                    callback_data=f"{SERVICE_PREFIX}{plan['id']}_{srv.id}",
                )
            kb.adjust(1)
            kb.row(InlineKeyboardButton(text="🔙 Назад", callback_data="donate"))
            await show_screen(
                callback, "🎯 К какой услуге добавить дни?", kb.as_markup()
            )
            await callback.answer()
            return

        await _render_intent(callback, db, user, services[0], plan)

    await callback.answer()


@router.callback_query(lambda c: c.data and c.data.startswith(SERVICE_PREFIX))
async def choose_service(callback: CallbackQuery):
    if not isinstance(callback.message, Message) or not callback.data:
        await callback.answer()
        return

    # Формат: donate_svc_<plan_id>_<service_id>
    plan_id, _, service_raw = callback.data[len(SERVICE_PREFIX):].rpartition("_")
    plan = get_donation_plan(plan_id)
    try:
        service_id = int(service_raw)
    except ValueError:
        service_id = 0

    if plan is None or service_id <= 0:
        await callback.answer("Услуга не найдена", show_alert=True)
        return

    async with get_db_session() as db:
        user = await UserRepository.get_by_telegram_id(db, callback.from_user.id)
        if not user:
            await callback.answer("Авторизуйтесь через /start", show_alert=True)
            return

        service = await ServiceRepository.get_by_id(db, service_id, user.id)
        if not service:
            await callback.answer("Услуга не найдена", show_alert=True)
            return

        await _render_intent(callback, db, user, service, plan)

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

        service = None
        if payment.service_id is not None:
            service = await ServiceRepository.get_by_id(db, payment.service_id, user.id)

    if service is not None:
        expires = service.expiration_date.strftime("%d.%m.%Y")
        text = (
            "✅ <b>Оплата получена!</b>\n\n"
            f"Начислено дней: <b>{DonationRepository.credited_days(payment)}</b>\n"
            f"Услуга «{escape(service.name)}» действует до <b>{expires}</b>."
        )
    else:
        text = (
            "✅ <b>Оплата получена!</b>\n\n"
            f"Начислено дней: <b>{DonationRepository.credited_days(payment)}</b>, "
            "но услуга уже удалена — напишите администратору."
        )

    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="💳 Ещё оплата", callback_data="donate"))
    kb.row(InlineKeyboardButton(text="🔙 В меню", callback_data="back_to_menu"))
    await show_screen(callback, text, kb.as_markup())
    await callback.answer("✅ Оплата зачислена")
