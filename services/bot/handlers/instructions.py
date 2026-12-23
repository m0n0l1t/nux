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
    kb.button(text="📱 Мобильный", callback_data="help_vless")
    kb.button(text="💻 Компьютер", callback_data="help_guard")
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
        "📱 <b>Мобильный</b> — подписка VLESS\n\n"
        "Одна ссылка-подписка на все телефоны и планшеты: клиент сам подтягивает "
        "из неё список серверов. Конфиг для компьютера — в разделе "
        "«💻 Компьютер».\n\n"
        "<b>1. Получите ссылку</b>\n"
        "/menu → «📱 Мобильный» → «➕ Создать подписку». В карточке подписки "
        "нажмите «🚀 Открыть подписку» и скопируйте адрес — это и есть подписка.\n\n"
        "<b>2. Установите клиент на телефон</b>\n"
        "• Android: v2rayNG, NekoBox, Hiddify, v2rayTun\n"
        "• iOS: Streisand, v2rayTun, Hiddify, V2Box\n\n"
        "<b>3. Добавьте подписку</b>\n"
        "Клиент → «Подписки» → «+» (или «Импорт из буфера обмена») → вставьте "
        "ссылку → «Обновить» → выберите сервер и подключитесь. После продления "
        "достаточно обновить подписку в клиенте.\n\n"
        "<b>4. Российские сайты — мимо туннеля</b>\n"
        "В правилах маршрутизации отправьте <code>.ru</code>, <code>.рф</code> и "
        "<code>geoip:ru</code> в direct (bypass): банки и госуслуги увидят "
        "обычный IP. Как это включить в каждом клиенте — «🧭 Советы».\n\n"
        "<b>Ссылки:</b>\n"
        "<a href=\"https://github.com/2dust/v2rayNG\">v2rayNG (Android)</a>, "
        "<a href=\"https://github.com/MatsuriDayo/NekoBoxForAndroid\">NekoBox "
        "(Android)</a>, "
        "<a href=\"https://hiddify.com\">Hiddify (Android, iOS)</a>"
    )
    await show_screen(callback, text, _help_nav_kb("vless", "К «Мобильному»"))
    await callback.answer()


@router.callback_query(lambda c: c.data == "help_guard")
async def help_guard(callback: CallbackQuery):
    if not isinstance(callback.message, Message):
        await callback.answer()
        return
    text = (
        "💻 <b>Компьютер</b> — конфиг AmneziaWG\n\n"
        "Файл .conf на одно устройство: AmneziaVPN маскирует трафик под обычный. "
        "Доступ с телефона — в разделе «📱 Мобильный».\n\n"
        "<b>1. Создайте конфиг</b>\n"
        "/menu → «💻 Компьютер» → «➕ Создать новый конфиг». Название придумаем "
        "сами, а файл придёт кнопкой «📥 Скачать конфиг».\n\n"
        "<b>2. Установите AmneziaVPN</b>\n"
        "• Windows, macOS, Linux: <a href=\"https://amnezia.org\">amnezia.org</a>\n"
        "Обычный WireGuard-клиент не подойдёт: он игнорирует маскировку "
        "Jc/S1/H1… и соединение не поднимется.\n\n"
        "<b>3. Импортируйте .conf</b>\n"
        "AmneziaVPN → «+» → «Импорт из файла» → выберите скачанный .conf → "
        "подключитесь. Один конфиг — одно устройство: на второй компьютер "
        "создайте новый.\n\n"
        "<b>4. Российские сайты — мимо туннеля</b>\n"
        "В AmneziaVPN включите раздельное туннелирование (split tunneling) и "
        "вынесите банки, госуслуги и другие российские сервисы. Подробности — "
        "«🧭 Советы».\n\n"
        "<b>Ссылки:</b>\n"
        "<a href=\"https://amnezia.org\">amnezia.org</a> — приложение и "
        "документация"
    )
    await show_screen(callback, text, _help_nav_kb("wg", "К «Компьютеру»"))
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
        "• Не используйте официальный WireGuard-клиент с конфигами раздела "
        "«Компьютер» — он не понимает маскировку AmneziaWG.\n"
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
        "1️⃣ /menu → '💳 Пополнить'\n"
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
