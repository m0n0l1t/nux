"""Базовые эндпоинты приложения (внешние сервисы замоканы в conftest)."""

from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

from aiogram import Bot
from httpx import AsyncClient

import main


async def test_health_check(client: AsyncClient):
    response = await client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "message" in data


async def test_root_endpoint_returns_index(client: AsyncClient):
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")


async def test_docs_hidden(guest_client: AsyncClient):
    """Схема API описывает услуги и оплату — снаружи её быть не должно."""
    response = await guest_client.get("/docs")

    assert response.status_code == 404


async def test_openapi_hidden(guest_client: AsyncClient):
    response = await guest_client.get("/openapi.json")

    assert response.status_code == 404


async def test_guest_sees_landing_and_health(guest_client: AsyncClient):
    assert (await guest_client.get("/")).status_code == 200
    assert (await guest_client.get("/health")).status_code == 200


async def test_theme_script_is_public(guest_client: AsyncClient):
    """Переключатель темы общий для страниц, поэтому лежит в публичной статике."""
    response = await guest_client.get("/static/theme.js")

    assert response.status_code == 200
    # Без атрибута на <html> не работает ни одна тёмная тема
    assert "data-theme" in response.text


async def test_api_masked_for_guest(guest_client: AsyncClient):
    """Без токена разделы отвечают 404, а не 401 — иначе видно их существование."""
    for path in (
        "/wireguard",
        "/remnawave",
        "/billing/balance",
        "/donations/plans",
        "/invites",
        "/invites/summary",
        "/notifications",
        "/telegram/connect",
        "/config/bot",
        "/app",
        "/admin/stats",
    ):
        response = await guest_client.get(path)
        assert response.status_code == 404, path
        assert response.json() == {"detail": "Not Found"}, path


async def test_landing_does_not_mention_services(guest_client: AsyncClient):
    """Исходники лендинга не должны выдавать, что за ним скрыто."""
    forbidden = (
        "nuxguard",
        "nuxvless",
        "wireguard",
        "remnawave",
        "donationalerts",
        "подписк",
        "оплат",
    )
    for path in ("/", "/static/landing.js", "/static/theme.js"):
        text = (await guest_client.get(path)).text.lower()
        for word in forbidden:
            assert word not in text, f"{word} найден в {path}"


async def test_private_pages_not_in_static(guest_client: AsyncClient):
    """Кабинет, админка и страница оплаты не должны лежать в публичной статике."""
    for path in (
        "/static/admin.html",
        "/static/admin.js",
        "/static/admin.css",
        "/static/donation_pay.html",
        "/static/script.js",
        "/static/app.js",
        "/static/app.html",
    ):
        assert (await guest_client.get(path)).status_code == 404, path


async def test_auth_required_for_cabinet(client: AsyncClient):
    """Авторизованному пользователю кабинет приходит одним ответом."""
    response = await client.get("/app")

    assert response.status_code == 200
    data = response.json()
    assert "Компьютер" in data["html"]
    assert "loadWireGuard" in data["js"]
    # Оплата донатом работает прямо в кабинете, без перехода в бота
    assert "Оплата донатом" in data["html"]
    assert "loadDonationPlans" in data["js"]
    # Стили кабинета приходят скриптом: тег стилей внутри фрагмента обрывается
    # на первом закрывающем теге и CSS вываливается в разметку
    assert "<style" not in data["html"]
    assert "CABINET_STYLES" in data["js"]
    # Переключатель темы есть и в кабинете: кнопку рисует общий style.css
    assert "data-theme-toggle" in data["html"]
    # Обычный пользователь админом не считается
    assert data["is_admin"] is False
    assert data["username"] == "tester"


async def test_cabinet_marks_telegram_admin(client, telegram_admin):
    """Кабинет сам знает, что вошёл админ: Telegram привязан к ADMIN_TG."""
    response = await client.get("/app")

    assert response.status_code == 200
    assert response.json()["is_admin"] is True


async def test_cabinet_marks_db_admin(client, fake_user):
    """Явный флаг users.is_admin делает админом без привязки Telegram."""
    fake_user.is_admin = True

    response = await client.get("/app")

    assert response.status_code == 200
    assert response.json()["is_admin"] is True
    # Кнопку раскрывает сервер, чтобы её вид не зависел от кэша landing.js
    html = response.json()["html"]
    assert 'id="adminPanelBtn" class="btn-small"' in html
    assert 'id="adminPanelBtn" class="btn-small hidden"' not in html


async def test_cabinet_hides_admin_button_for_regular_user(client):
    """Обычному пользователю кнопка админки остаётся скрытой."""
    data = (await client.get("/app")).json()

    assert 'id="adminPanelBtn" class="btn-small hidden"' in data["html"]


async def test_bot_config(client: AsyncClient):
    response = await client.get("/config/bot")

    assert response.status_code == 200
    data = response.json()
    assert "bot_username" in data
    assert isinstance(data["bot_username"], str)


def _fake_bot(username: str, bot_id: int = 1) -> Bot:
    """Бот с замоканным getMe."""
    return cast(
        Bot,
        SimpleNamespace(
            get_me=AsyncMock(return_value=SimpleNamespace(id=bot_id, username=username))
        ),
    )


async def test_bot_identity_logs_real_username(mocker):
    logger = mocker.patch("main.logger")
    mocker.patch("main.BOT_USERNAME", "nuxclub_bot")

    await main._log_bot_identity(_fake_bot("nuxclub_bot", 8782554394))

    assert "nuxclub_bot" in str(logger.info.call_args_list)
    logger.warning.assert_not_called()


async def test_bot_identity_warns_on_username_mismatch(mocker):
    """Токен тестового бота на сервере — именно так ломалась привязка."""
    logger = mocker.patch("main.logger")
    mocker.patch("main.BOT_USERNAME", "nuxclub_bot")

    await main._log_bot_identity(_fake_bot("nux_test_bot", 8688912923))

    warnings = str(logger.warning.call_args_list)
    assert "nux_test_bot" in warnings
    assert "nuxclub_bot" in warnings


async def test_bot_identity_survives_get_me_failure(mocker):
    """Недоступный Telegram не должен ронять старт приложения."""
    logger = mocker.patch("main.logger")
    bot = cast(
        Bot,
        SimpleNamespace(get_me=AsyncMock(side_effect=RuntimeError("telegram down"))),
    )

    await main._log_bot_identity(bot)

    logger.warning.assert_called_once()
    logger.info.assert_called_once()
