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
"""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

from core.config import (
    DONATION_ALERTS_CLIENT_ID,
    DONATION_ALERTS_CLIENT_SECRET,
    DONATION_ALERTS_OAUTH_URL,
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--authorize", action="store_true", help="напечатать ссылку для браузера"
    )
    parser.add_argument("--code", help="код из ?code= после редиректа")
    parser.add_argument("--redirect-uri", required=True, help="redirect_uri приложения")
    parser.add_argument(
        "--save", action="store_true", help="записать токены в БД приложения"
    )
    args = parser.parse_args()

    if not (DONATION_ALERTS_CLIENT_ID and DONATION_ALERTS_CLIENT_SECRET):
        raise SystemExit(
            "Не заданы DONATION_ALERTS_CLIENT_ID / DONATION_ALERTS_CLIENT_SECRET"
        )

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
