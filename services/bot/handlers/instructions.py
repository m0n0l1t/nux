from aiogram import Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.bot.keyboards import get_back_kb
from services.bot.utils.navigation import show_screen

router = Router()


def _help_nav_kb(
    section_callback: str, section_label: str
) -> InlineKeyboardMarkup:
    """Возврат в раздел продукта плюс остальные темы инструкций."""
    kb = InlineKeyboardBuilder()
    kb.button(text="📖 Другие инструкции", callback_data="instructions")
    kb.button(text=f"🔙 {section_label}", callback_data=section_callback)
    kb.adjust(1)
    return kb.as_markup()


@router.callback_query(lambda c: c.data == "instructions")
async def show_instructions(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="🌐 NuxVLESS", callback_data="help_vless")
    kb.button(text="🔐 NuxGuard", callback_data="help_guard")
    kb.button(text="🧭 Советы", callback_data="help_tips")
    kb.button(text="💳 Оплата", callback_data="help_payment")
    kb.button(text="🔙 Назад", callback_data="back_to_menu")
    kb.adjust(2)
    await show_screen(
        callback,
        "📖 <b>Инструкции</b>\n\nВыберите тему:",
        kb.as_markup(),
    )
    await callback.answer()


@router.callback_query(lambda c: c.data == "help_vless")
async def help_vless(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    text = (
        "🌐 <b>NuxVLESS</b>\n\n"
        "<b>1. Получите подписку</b>\n"
        "/menu → «🌐 NuxVLESS» → «➕ Создать подписку». Ссылка появится в "
        "карточке подписки (кнопка «🚀 Открыть подписку») — скопируйте её "
        "долгим нажатием. Это одна подписка на все устройства.\n\n"
        "<b>2. Установите клиент</b>\n"
        "• Android: v2rayNG, NekoBox, Hiddify, v2rayTun\n"
        "• iOS: Streisand, v2rayTun, Hiddify, V2Box\n"
        "• Windows: v2rayN, Nekoray, Hiddify\n"
        "• macOS: Hiddify, V2Box, Nekoray\n"
        "• Linux: Nekoray, Hiddify, v2rayA\n\n"
        "<b>3. Импортируйте подписку</b>\n"
        "Клиент → «Подписки» → «+» (или «Импорт из буфера обмена») → вставьте "
        "ссылку → «Обновить». Появятся конфиги: выберите любой и подключитесь.\n\n"
        "<b>4. Российские сайты — напрямую</b>\n"
        "В правилах маршрутизации уберите из туннеля <code>.ru</code>, "
        "<code>.рф</code>, <code>geoip:ru</code> и домашнюю сеть (direct/"
        "bypass), остальное оставьте через прокси. Так банки и госуслуги "
        "увидят обычный IP.\n\n"
        "<b>Ссылки:</b>\n"
        "<a href=\"https://github.com/2dust/v2rayNG\">v2rayNG (Android)</a>, "
        "<a href=\"https://github.com/2dust/v2rayN\">v2rayN (Windows)</a>, "
        "<a href=\"https://github.com/MatsuriDayo/NekoBoxForAndroid\">NekoBox</a>, "
        "<a href=\"https://github.com/MatsuriDayo/nekoray\">Nekoray</a>, "
        "<a href=\"https://hiddify.com\">Hiddify</a>"
    )
    await show_screen(callback, text, _help_nav_kb("vless", "К NuxVLESS"))
    await callback.answer()


@router.callback_query(lambda c: c.data == "help_guard")
async def help_guard(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    text = (
        "🔐 <b>NuxGuard (AmneziaWG)</b>\n\n"
        "<b>1. Создайте конфиг</b>\n"
        "/menu → «🔐 NuxGuard» → «➕ Создать новый конфиг». Название придумаем "
        "сами, файл скачивается кнопкой «📥 Скачать конфиг» в карточке конфига.\n\n"
        "<b>2. Установите клиент</b>\n"
        "NuxGuard — это AmneziaWG (WireGuard с маскировкой), поэтому обычный "
        "WireGuard-клиент не подойдёт: параметры Jc/S1/H1 он игнорирует и "
        "соединение не поднимется.\n"
        "• Windows/macOS/Linux: AmneziaVPN\n"
        "• Android: AmneziaVPN или приложение AmneziaWG\n"
        "• iOS: AmneziaVPN из App Store\n\n"
        "<b>3. Импортируйте .conf</b>\n"
        "AmneziaVPN → «+» → «Импорт из файла» → выберите скачанный .conf → "
        "подключитесь.\n\n"
        "<b>4. Российские сайты — напрямую</b>\n"
        "В настройках подключения включите раздельное туннелирование "
        "(split tunneling) и вынесите из туннеля банки, госуслуги и другие "
        "российские сервисы. Подробности — в разделе «🧭 Советы».\n\n"
        "<b>Ссылки:</b>\n"
        "<a href=\"https://amnezia.org\">amnezia.org</a> — приложение и "
        "документация"
    )
    await show_screen(callback, text, _help_nav_kb("wg", "К NuxGuard"))
    await callback.answer()


@router.callback_query(lambda c: c.data == "help_tips")
async def help_tips(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    text = (
        "🧭 <b>Что важно знать</b>\n\n"
        "<b>Российские сервисы</b>\n"
        "Банки, госуслуги, налоговая, операторы и маркетплейсы видят "
        "иностранный IP: доступ могут ограничить или потребовать "
        "подтверждение. Не ходите в них через VPN — либо выключите его на "
        "время, либо настройте раздельное туннелирование, чтобы их трафик "
        "шёл напрямую.\n\n"
        "<b>Как настроить раздельное туннелирование</b>\n"
        "• AmneziaVPN: откройте подключение → «Split tunneling» и отметьте "
        "сайты и приложения, которые должны работать без VPN.\n"
        "• Hiddify: «Настройки» → «Раздельное туннелирование» / правила "
        "маршрутизации: домены и приложения из списка идут напрямую.\n"
        "• v2rayN / v2rayNG / NekoBox: «Правила маршрутизации» — добавьте "
        "<code>.ru</code>, <code>.рф</code>, <code>geoip:ru</code> и "
        "домашнюю сеть в direct (bypass), остальное — proxy.\n\n"
        "<b>Чего лучше не делать</b>\n"
        "• Не используйте официальный WireGuard-клиент с NuxGuard — он не "
        "понимает маскировку AmneziaWG.\n"
        "• Не берите бесплатные VPN, «ускорители» и расширения браузера: они "
        "часто собирают трафик.\n"
        "• Не качайте клиенты со сторонних сайтов и из APK-сборок — только "
        "официальные сторы, GitHub и сайты разработчиков.\n"
        "• Не публикуйте ссылку подписки и не передавайте .conf: это доступ к "
        "вашему трафику. Один конфиг — одно устройство.\n\n"
        "<b>Ссылки</b>\n"
        "<a href=\"https://amnezia.org\">amnezia.org</a>, "
        "<a href=\"https://hiddify.com\">hiddify.com</a>, "
        "<a href=\"https://github.com/2dust/v2rayNG\">v2rayNG</a>, "
        "<a href=\"https://github.com/2dust/v2rayN\">v2rayN</a>"
    )
    await show_screen(callback, text, get_back_kb("instructions"))
    await callback.answer()


@router.callback_query(lambda c: c.data == "help_payment")
async def help_payment(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    text = (
        "💳 <b>Оплата донатом</b>\n\n"
        "<b>Как оплатить:</b>\n"
        "1️⃣ /menu → '💳 Донат'\n"
        "2️⃣ Выберите тариф и услугу\n"
        "3️⃣ Отправьте донат и укажите код в сообщении\n"
        "4️⃣ Нажмите '✅ Проверить оплату'\n\n"
        "<b>Важно:</b>\n"
        "• Без кода в сообщении платёж не найдётся\n"
        "• Дни добавляются к сроку выбранной услуги\n"
        "• Донат засчитывается, если сумма не меньше тарифа"
    )
    await show_screen(callback, text, get_back_kb("instructions"))
    await callback.answer()
