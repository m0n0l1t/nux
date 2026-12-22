"""Публичный коллбэк OAuth DonationAlerts.

DonationAlerts возвращает `?code=` только на заранее указанный `redirect_uri`.
Раньше код приходилось вручную тащить из адресной строки в терминал сервера;
теперь это делает само приложение: страница меняет код на токены и сразу
кладёт пару в БД (`donation_alert_tokens`), откуда её берёт
`DonationRepository`.

Страница публичная, но токены наружу не отдаёт: код одноразовый и живёт
минуты, а всё, что видит браузер, — факт успеха. Адрес без `?code=`
открывается только с админским ключом (`?key=<ADMIN_UUID>`): иначе страница
выдавала бы анонимному гостю ссылку авторизации DonationAlerts.
"""

import html
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    ADMIN_UUID,
    DONATION_ALERTS_CLIENT_ID,
    DONATION_ALERTS_CLIENT_SECRET,
    DONATION_ALERTS_OAUTH_URL,
    DONATION_ALERTS_REDIRECT_URI,
    DONATION_ALERTS_SCOPE,
)
from core.logger import logger
from db.database import get_db
from db.repositories import DonationTokenRepository
from services.donation_alerts.oauth import (
    OAuthError,
    authorize_url,
    exchange_code,
    token_expires_at,
)

router = APIRouter(prefix="/oauth", tags=["OAuth"])

PROVIDER = "donationalerts"

# Плейсхолдеры вместо `str.format`: в CSS фигурные скобки, и format их съест.
_PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ — Nux</title>
<!-- Тему ставим до отрисовки: страница самостоятельная, без style.css -->
<script src="/static/theme.js?v=1"></script>
<style>
    /* Токены те же, что в style.css: тёмная тема — другие значения */
    :root {
        color-scheme: light;
        --bg: #f8fafc;
        --surface: #ffffff;
        --surface-sunken: #f1f5f9;
        --text: #333333;
        --text-strong: #0f172a;
        --text-secondary: #334155;
        --text-muted: #475569;
        --accent: #1a73e8;
        --accent-solid: #1a73e8;
        --accent-contrast: #ffffff;
        --accent-soft: #e8f0fe;
        --shadow-card: 0 10px 40px rgba(15, 23, 42, 0.08);
    }

    :root[data-theme="dark"] {
        color-scheme: dark;
        --bg: #0b1120;
        --surface: #131c31;
        --surface-sunken: #1b2740;
        --text: #dbe4f3;
        --text-strong: #f1f5fb;
        --text-secondary: #bcc9df;
        --text-muted: #93a4c0;
        --accent: #79b0ff;
        --accent-solid: #2f7ae5;
        --accent-contrast: #ffffff;
        --accent-soft: rgba(79, 141, 255, 0.18);
        --shadow-card: 0 10px 40px rgba(0, 0, 0, 0.5);
    }

    * { box-sizing: border-box; }
    body {
        margin: 0;
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
        line-height: 1.6;
        color: var(--text);
        background: var(--bg);
        min-height: 100vh;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 1.5rem;
    }
    .card {
        background: var(--surface);
        border-radius: 16px;
        box-shadow: var(--shadow-card);
        padding: 2.5rem 2rem;
        width: 100%;
        max-width: 460px;
        text-align: center;
    }
    .icon {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 88px;
        height: 88px;
        border-radius: 50%;
        background: var(--accent-soft);
        font-size: 2.75rem;
        margin-bottom: 1rem;
    }
    h1 { font-size: 1.35rem; margin: 0 0 0.75rem; color: var(--text-strong); }
    p { margin: 0 0 1rem; color: var(--text-muted); }
    .detail {
        text-align: left;
        background: var(--surface-sunken);
        border-radius: 10px;
        padding: 0.75rem 1rem;
        font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        font-size: 0.8rem;
        color: var(--text-secondary);
        white-space: pre-wrap;
        word-break: break-word;
        margin: 0 0 1rem;
    }
    .btn {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        padding: 0.75rem 1.25rem;
        border: none;
        border-radius: 10px;
        font-size: 0.95rem;
        font-weight: 600;
        font-family: inherit;
        background: var(--accent-solid);
        color: var(--accent-contrast);
        text-decoration: none;
    }
</style>
</head>
<body>
    <div class="card">
        <div class="icon">__ICON__</div>
        <h1>__TITLE__</h1>
        __BODY__
    </div>
</body>
</html>
"""


def _page(
    title: str,
    body: str,
    *,
    icon: str = "🔑",
    status_code: int = 200,
) -> HTMLResponse:
    """HTML-страница коллбэка; `body` — уже готовый HTML."""
    content = (
        _PAGE.replace("__TITLE__", html.escape(title))
        .replace("__ICON__", icon)
        .replace("__BODY__", body)
    )
    return HTMLResponse(
        content, status_code=status_code, headers={"Cache-Control": "no-store"}
    )


def _authorize_link() -> str | None:
    """Ссылка авторизации или `None`, если креды приложения не заданы."""
    if not DONATION_ALERTS_CLIENT_ID:
        return None
    return authorize_url(
        client_id=DONATION_ALERTS_CLIENT_ID,
        oauth_url=DONATION_ALERTS_OAUTH_URL,
        redirect_uri=DONATION_ALERTS_REDIRECT_URI,
        scope=DONATION_ALERTS_SCOPE,
    )


@router.get("/callback", response_class=HTMLResponse, include_in_schema=False)
async def donation_alerts_callback(
    db: Annotated[AsyncSession, Depends(get_db)],
    code: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
    key: str | None = None,
):
    """Принимает `?code=` от DonationAlerts и сохраняет пару токенов в БД.

    Без `?code=` и `?error=` страница бесполезна для обычного гостя: она лишь
    показывает ссылку авторизации DonationAlerts. Поэтому пустой адрес отдаётся
    только с админским ключом (`?key=<ADMIN_UUID>`), остальным — 404.
    """
    if not code and not error and key != ADMIN_UUID:
        raise HTTPException(404, "Not Found")

    if error:
        logger.warning(
            "DonationAlerts OAuth: доступ не выдан (%s: %s)", error, error_description
        )
        detail = html.escape(error_description or error)
        return _page(
            "Доступ не выдан",
            "<p>DonationAlerts не подтвердил авторизацию приложения.</p>"
            f'<div class="detail">{detail}</div>'
            "<p>Попробуйте войти ещё раз — ссылка ниже.</p>" + _authorize_anchor(),
            icon="⚠️",
            status_code=400,
        )

    if not code:
        link = _authorize_link()
        if not link:
            return _page(
                "Не настроено",
                "<p>Не заданы <code>DONATION_ALERTS_CLIENT_ID</code> и "
                "<code>DONATION_ALERTS_CLIENT_SECRET</code>.</p>",
                icon="⚠️",
                status_code=500,
            )
        return _page(
            "Авторизация DonationAlerts",
            "<p>Разрешите приложению доступ, чтобы обновить токены: "
            "DonationAlerts вернёт вас на эту страницу, и токены сохранятся "
            "сами.</p>"
            f'<p><a class="btn" href="{html.escape(link)}">Разрешить доступ</a></p>'
            + _redirect_note(),
        )

    if not (DONATION_ALERTS_CLIENT_ID and DONATION_ALERTS_CLIENT_SECRET):
        return _page(
            "Не настроено",
            "<p>Не заданы <code>DONATION_ALERTS_CLIENT_ID</code> и "
            "<code>DONATION_ALERTS_CLIENT_SECRET</code> — обменять код не на что.</p>",
            icon="⚠️",
            status_code=500,
        )

    try:
        payload = await exchange_code(
            code=code,
            client_id=DONATION_ALERTS_CLIENT_ID,
            client_secret=DONATION_ALERTS_CLIENT_SECRET,
            oauth_url=DONATION_ALERTS_OAUTH_URL,
            redirect_uri=DONATION_ALERTS_REDIRECT_URI,
        )
    except OAuthError as exc:
        logger.error(
            "DonationAlerts OAuth: не удалось обменять код (status=%s body=%r)",
            exc.status_code,
            exc.body[:300],
        )
        return _page(
            "Не удалось получить токены",
            "<p>DonationAlerts отклонил обмен кода. Тело ответа:</p>"
            f'<div class="detail">{html.escape(exc.body[:500])}</div>'
            "<p><code>invalid_grant</code> — код уже использован или истёк, "
            "нужен новый вход. <code>invalid_client</code> — неверные "
            "client_id/client_secret приложения.</p>"
            + _redirect_note()
            + _authorize_anchor(),
            icon="⚠️",
            status_code=502,
        )
    except httpx.HTTPError as exc:
        logger.error("DonationAlerts OAuth: сеть недоступна (%s)", exc)
        return _page(
            "DonationAlerts недоступен",
            "<p>Сайт DonationAlerts не ответил. Код живёт минуты — "
            "попробуйте войти заново.</p>" + _authorize_anchor(),
            icon="⚠️",
            status_code=502,
        )

    access_token = payload.get("access_token")
    if not access_token:
        logger.error("DonationAlerts OAuth: в ответе нет access_token")
        return _page(
            "Не удалось получить токены",
            "<p>DonationAlerts вернул ответ без <code>access_token</code>.</p>"
            + _authorize_anchor(),
            icon="⚠️",
            status_code=502,
        )

    expires_at = token_expires_at(payload)
    try:
        await DonationTokenRepository.save(
            db,
            PROVIDER,
            access_token=access_token,
            refresh_token=payload.get("refresh_token"),
            expires_at=expires_at,
        )
    except Exception as exc:  # noqa: BLE001 — страница публичная, детали только в лог
        logger.exception("DonationAlerts OAuth: не удалось сохранить токены: %s", exc)
        return _page(
            "Ошибка сохранения",
            "<p>Токены получены, но записать их в базу не удалось. "
            "Подробности в логе приложения.</p>",
            icon="⚠️",
            status_code=500,
        )

    logger.info(
        "DonationAlerts OAuth: токены сохранены (expires_at=%s, refresh_token=%s)",
        expires_at,
        "есть" if payload.get("refresh_token") else "нет",
    )
    expires_line = (
        f"<p>Access-токен действует до {expires_at:%d.%m.%Y %H:%M} UTC.</p>"
        if expires_at is not None
        else ""
    )
    return _page(
        "Токены обновлены",
        "<p>Приложение снова может читать донаты. Вернитесь на страницу "
        "оплаты и нажмите «Проверить оплату».</p>" + expires_line,
        icon="✅",
    )


def _authorize_anchor() -> str:
    """Кнопка повторного входа (пустая строка, если креды не заданы)."""
    link = _authorize_link()
    if not link:
        return ""
    return f'<p><a class="btn" href="{html.escape(link)}">Войти заново</a></p>'


def _redirect_note() -> str:
    """Фактический redirect_uri: его несовпадение — частая причина отказа."""
    return (
        '<div class="detail">redirect_uri: '
        f"{html.escape(DONATION_ALERTS_REDIRECT_URI)}</div>"
    )
