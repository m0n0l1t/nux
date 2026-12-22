"""Уведомления администратора: показ в кабинете и рассылка в Telegram."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from aiogram.exceptions import TelegramForbiddenError

from db.repositories import NotificationRepository
from services.bot import broadcast as broadcast_module
from services.bot.broadcast import broadcast_notification


def _notification(**overrides) -> SimpleNamespace:
    """Объявление в том виде, в каком из него собирается ответ API."""
    data = {
        "id": 1,
        "title": "Плановые работы",
        "message": "Ночью возможны перерывы",
        "created_at": datetime(2026, 1, 1, 12, 0, 0),
        "telegram_total": 0,
        "telegram_sent": 0,
        "telegram_failed": 0,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


# ========== Кабинет ==========


async def test_cabinet_lists_unread_notifications(client, mocker):
    list_unread = mocker.patch.object(
        NotificationRepository, "list_unread", AsyncMock(return_value=[_notification()])
    )

    response = await client.get("/notifications")

    assert response.status_code == 200
    body = response.json()
    assert body["notifications"][0]["title"] == "Плановые работы"
    assert body["notifications"][0]["message"] == "Ночью возможны перерывы"
    # Запрос ушёл за объявлениями текущего пользователя (id=1 из conftest)
    assert list_unread.await_args.args[1] == 1


async def test_mark_notification_read(client, mocker):
    mark_read = mocker.patch.object(
        NotificationRepository, "mark_read", AsyncMock(return_value=True)
    )

    response = await client.post("/notifications/7/read")

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    # И объявление, и пользователь дошли до репозитория
    assert mark_read.await_args.args[1:] == (7, 1)


# ========== Админка ==========


async def test_admin_notifications_require_valid_uuid(client):
    response = await client.get(
        "/admin/notifications", headers={"X-Admin-UUID": "wrong"}
    )

    assert response.status_code == 403


async def test_admin_lists_sent_notifications(client, mocker, admin_headers):
    list_recent = mocker.patch.object(
        NotificationRepository,
        "list_recent",
        AsyncMock(return_value=[_notification(telegram_total=2, telegram_sent=2)]),
    )

    response = await client.get("/admin/notifications", headers=admin_headers)

    assert response.status_code == 200
    assert response.json()["notifications"][0]["telegram_sent"] == 2
    assert list_recent.await_args.kwargs == {"limit": 50}


async def test_admin_send_without_bot_saves_notification(client, mocker, admin_headers):
    """Без запущенного бота объявление всё равно попадает в кабинет."""
    create = mocker.patch.object(
        NotificationRepository, "create", AsyncMock(return_value=_notification(id=3))
    )
    mocker.patch.object(
        NotificationRepository,
        "list_telegram_recipients",
        AsyncMock(return_value=[10, 20]),
    )
    save = mocker.patch.object(
        NotificationRepository,
        "save_delivery_stats",
        AsyncMock(return_value=_notification(id=3, telegram_total=2)),
    )
    mocker.patch("routers.admin.get_bot", return_value=None)

    response = await client.post(
        "/admin/notifications",
        json={"title": " Тест ", "message": "  Текст  "},
        headers=admin_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["telegram_configured"] is False
    assert body["notification"]["telegram_total"] == 2
    # Текст и заголовок обрезаны по краям
    assert create.await_args.args[1] == "Текст"
    assert create.await_args.kwargs == {"title": "Тест"}
    # Рассылки не было, но аудитория посчитана
    assert save.await_args.kwargs == {"total": 2, "sent": 0, "failed": 0}


async def test_admin_send_broadcasts_through_bot(client, mocker, admin_headers):
    mocker.patch.object(
        NotificationRepository, "create", AsyncMock(return_value=_notification(id=4))
    )
    mocker.patch.object(
        NotificationRepository,
        "list_telegram_recipients",
        AsyncMock(return_value=[10, 20]),
    )
    mocker.patch.object(
        NotificationRepository,
        "save_delivery_stats",
        AsyncMock(
            return_value=_notification(
                id=4, telegram_total=2, telegram_sent=1, telegram_failed=1
            )
        ),
    )
    broadcast = mocker.patch(
        "routers.admin.broadcast_notification", AsyncMock(return_value=(1, 1))
    )
    mocker.patch("routers.admin.get_bot", return_value=MagicMock())

    response = await client.post(
        "/admin/notifications",
        json={"message": "Всем привет"},
        headers=admin_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["telegram_configured"] is True
    assert body["notification"]["telegram_sent"] == 1
    # Рассылка получила всех адресатов, заголовка в запросе не было
    assert broadcast.await_args.args[1] == [10, 20]
    assert broadcast.await_args.kwargs == {"title": None, "message": "Всем привет"}


async def test_admin_send_rejects_blank_message(client, admin_headers):
    response = await client.post(
        "/admin/notifications",
        json={"message": "   "},
        headers=admin_headers,
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Введите текст уведомления"


# ========== Рассылка ==========


async def test_broadcast_counts_forbidden_as_failed(mocker):
    """Заблокировавший бота не валит всю рассылку."""
    bot = MagicMock()
    bot.send_message = AsyncMock(
        side_effect=[None, TelegramForbiddenError(MagicMock(), "bot was blocked")]
    )
    mocker.patch.object(broadcast_module, "BROADCAST_DELAY_SECONDS", 0)

    sent, failed = await broadcast_notification(bot, [1, 2], "Заголовок", "Текст")

    assert (sent, failed) == (1, 1)
    assert bot.send_message.await_count == 2


async def test_broadcast_escapes_html(mocker):
    """`<` и `&` из текста админа иначе ломают HTML-разметку в Telegram."""
    bot = MagicMock()
    bot.send_message = AsyncMock()
    mocker.patch.object(broadcast_module, "BROADCAST_DELAY_SECONDS", 0)

    await broadcast_notification(bot, [1], "Заголовок", "a < b & c")

    assert bot.send_message.await_args.kwargs["parse_mode"] == "HTML"
    text = bot.send_message.await_args.args[1]
    assert "&lt;" in text
    assert "&amp;" in text
