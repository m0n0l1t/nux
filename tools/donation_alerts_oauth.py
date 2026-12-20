"""Получение токенов DonationAlerts для приложения.

`refresh_token` одноразовый: DonationAlerts выдаёт новый при каждом обмене и
старый аннулирует. Если токен в env уже мёртв (API отвечает 401), нужен новый —
этот скрипт проходит OAuth-авторизацию и кладёт пару токенов в БД, откуда её
читает приложение.

Запускать в контейнере, чтобы запись попала в боевую базу:

    # 1. Печатает ссылку для браузера
    docker compose exec -T fastapi_app python tools/donation_alerts_oauth.py \\
        --authorize --redirect-uri https://<домен>/oauth/callback

    # 2. После редиректа в ссылке будет ?code=... — меняем код на токены
    docker compose exec -T fastapi_app python tools/donation_alerts_oauth.py \\
        --code <code> --redirect-uri https://<домен>/oauth/callback --save

`redirect_uri` должен совпадать с указанным в настройках приложения на
DonationAlerts. Без `--save` токены только печатаются.

Диагностика, когда API отвечает 401 (`--redirect-uri` не нужен):

    docker compose exec -T fastapi_app python tools/donation_alerts_oauth.py --check

Печатает статус и тело ответа на обмен текущего `refresh_token`; при успехе
сразу сохраняет новую пару в БД.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import httpx

# Скрипт лежит в `tools/`, а пакеты проекта — в корне: без этого запуск
# `python tools/donation_alerts_oauth.py` не находит `core`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import (
    DONATION_ALERTS_CLIENT_ID,
    DONATION_ALERTS_CLIENT_SECRET,
    DONATION_ALERTS_OAUTH_URL,
    DONATION_ALERTS_REFRESH_TOKEN,
    DONATION_ALERTS_SCOPE,
)

PROVIDER = "donationalerts"


def _authorize_url(redirect_uri: str) -> str:
    query = urlencode(
        {
            "client_id": DONATION_ALERTS_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": DONATION_ALERTS_SCOPE,
        }
    )
    return f"{DONATION_ALERTS_OAUTH_URL}/authorize?{query}"


async def _exchange_code(code: str, redirect_uri: str) -> dict:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{DONATION_ALERTS_OAUTH_URL}/token",
            data={
                "grant_type": "authorization_code",
                "client_id": DONATION_ALERTS_CLIENT_ID,
                "client_secret": DONATION_ALERTS_CLIENT_SECRET,
                "redirect_uri": redirect_uri,
                "code": code,
            },
            headers={"Accept": "application/json"},
        )
    if response.is_error:
        raise SystemExit(
            f"DonationAlerts вернул {response.status_code}: {response.text[:300]}"
        )
    return response.json()


async def _save(payload: dict) -> None:
    from db.database import AsyncSessionLocal, ensure_donation_alert_tokens_table
    from db.repositories.donation_token import DonationTokenRepository

    await ensure_donation_alert_tokens_table()

    expires_at = None
    expires_in = payload.get("expires_in")
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        expires_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(
            seconds=float(expires_in)
        )

    async with AsyncSessionLocal() as db:
        await DonationTokenRepository.save(
            db,
            PROVIDER,
            access_token=payload["access_token"],
            refresh_token=payload.get("refresh_token"),
            expires_at=expires_at,
        )
    print(f"✅ Токены сохранены в БД (провайдер {PROVIDER})")


async def _check() -> None:
    """Показывает ответ DonationAlerts на обмен сохранённого refresh_token.

    При успехе сразу сохраняет новую пару в БД: после обмена старый
    `refresh_token` уже не работает, и терять новый нельзя.
    """
    from db.database import AsyncSessionLocal
    from db.repositories.donation_token import DonationTokenRepository

    async with AsyncSessionLocal() as db:
        stored = await DonationTokenRepository.get(db, PROVIDER)

    refresh_token = (
        stored.refresh_token if stored is not None else None
    ) or DONATION_ALERTS_REFRESH_TOKEN
    if not refresh_token:
        raise SystemExit(
            "Нет refresh_token ни в БД, ни в env — пройдите авторизацию заново"
        )

    source = "БД" if stored is not None and stored.refresh_token else "env"
    print(f"refresh_token: из {source}")
    if stored is not None:
        print(f"expires_at:    {stored.expires_at}")

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{DONATION_ALERTS_OAUTH_URL}/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
                "client_id": DONATION_ALERTS_CLIENT_ID,
                "client_secret": DONATION_ALERTS_CLIENT_SECRET,
                "scope": DONATION_ALERTS_SCOPE,
            },
            headers={"Accept": "application/json"},
        )

    print(f"HTTP {response.status_code}: {response.text[:500]}")

    if response.is_error:
        print(
            "\ninvalid_grant  — refresh_token уже использован или отозван, "
            "нужен новый (--authorize)\n"
            "invalid_client — неверные client_id/client_secret приложения"
        )
        raise SystemExit(1)

    await _save(response.json())


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Токены DonationAlerts: авторизация, обмен кода, диагностика.",
    )
    parser.add_argument(
        "--authorize", action="store_true", help="напечатать ссылку для браузера"
    )
    parser.add_argument("--code", help="код из ?code= после редиректа")
    parser.add_argument("--redirect-uri", help="redirect_uri приложения")
    parser.add_argument(
        "--save", action="store_true", help="записать токены в БД приложения"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="проверить текущий refresh_token и показать ответ API",
    )
    args = parser.parse_args()

    if not (DONATION_ALERTS_CLIENT_ID and DONATION_ALERTS_CLIENT_SECRET):
        raise SystemExit(
            "Не заданы DONATION_ALERTS_CLIENT_ID / DONATION_ALERTS_CLIENT_SECRET"
        )

    if args.check:
        asyncio.run(_check())
        return

    if not args.redirect_uri:
        parser.error("--redirect-uri обязателен (кроме режима --check)")

    if args.authorize or not args.code:
        print("Откройте ссылку, разрешите доступ и заберите ?code= из редиректа:\n")
        print(_authorize_url(args.redirect_uri))
        return

    payload = asyncio.run(_exchange_code(args.code, args.redirect_uri))
    print(f"access_token:  {payload['access_token']}")
    print(f"refresh_token: {payload.get('refresh_token')}")
    print(f"expires_in:    {payload.get('expires_in')}")

    if args.save:
        asyncio.run(_save(payload))


if __name__ == "__main__":
    main()
