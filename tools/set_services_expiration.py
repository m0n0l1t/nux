"""Срок действия услуг: выставить «сейчас + N дней».

Пригодится, когда к аккаунтам привязали уже существующие подписки (например,
бесхозные пользователи Remnawave в админке) и надо дать им одинаковый срок.

Запускать в контейнере, чтобы попасть в боевую базу:

    # что изменится — без записи в БД
    docker compose exec -T fastapi_app python tools/set_services_expiration.py --dry-run

    # всем Remnawave-услугам — ровно 30 дней от текущего момента
    docker compose exec -T fastapi_app python tools/set_services_expiration.py --days 30

    # только тем, у кого осталось меньше 30 дней (не отнимает оплаченное время)
    docker compose exec -T fastapi_app python tools/set_services_expiration.py --only-shorter

    # заодно продлить срок в самой панели Remnawave
    docker compose exec -T fastapi_app python tools/set_services_expiration.py --panel

Без `--panel` панель не трогается: Nux хранит свой срок
(`services.expiration_date`), а панель — свой (`expireAt`), и подписка
перестаёт работать, если истёк срок именно в панели.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Скрипт лежит в `tools/`, а пакеты проекта — в корне: без этого запуск
# `python tools/set_services_expiration.py` не находит `db`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from db.models import Service


def _utc_now() -> datetime:
    """Naive UTC — в таком виде даты лежат в БД (см. AGENTS.md)."""
    return datetime.now(UTC).replace(tzinfo=None)


def _fmt(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else "—"


async def _update_panel(services: list[Service], expires_at: datetime) -> None:
    """Продлевает срок и в самой панели Remnawave (`expireAt`)."""
    from db.repositories.remnawave import RemnawaveRepository

    for service in services:
        if service.service_type != "remnawave" or not service.external_id:
            continue
        try:
            await RemnawaveRepository.update_panel_expiration(
                service.external_id, expires_at
            )
        except Exception as error:  # noqa: BLE001 — панель может быть недоступна
            print(f"[панель] #{service.id} {service.name}: ошибка — {error}")
        else:
            print(f"[панель] #{service.id} {service.name}: expireAt = {_fmt(expires_at)}")


async def _apply(args: argparse.Namespace) -> int:
    from db.database import AsyncSessionLocal

    target = _utc_now() + timedelta(days=args.days)

    async with AsyncSessionLocal() as db:
        query = select(Service).order_by(Service.id)
        if args.type != "all":
            query = query.where(Service.service_type == args.type)
        services = list((await db.execute(query)).scalars().all())

        if not services:
            print(f"Услуг с типом «{args.type}» нет")
            return 0

        updated: list[Service] = []
        skipped = 0
        for service in services:
            current = service.expiration_date
            if args.only_shorter and current is not None and current >= target:
                skipped += 1
                print(
                    f"[пропуск] #{service.id} {service.service_type} "
                    f"{service.name}: срок {_fmt(current)} уже не меньше "
                    f"{args.days} дн."
                )
                continue

            print(
                f"[{'изменится' if args.dry_run else 'обновлено'}] "
                f"#{service.id} {service.service_type} {service.name} "
                f"(user {service.user_id}): {_fmt(current)} → {_fmt(target)}"
            )
            if args.dry_run:
                continue

            service.expiration_date = target
            # Срок сдвинулся — напоминание об окончании должно прийти заново
            service.expiry_notified_at = None
            if args.activate:
                service.is_active = True
            updated.append(service)

        if args.dry_run:
            print(
                f"\nПробный прогон: в БД ничего не записано. "
                f"Подходит услуг — {len(services) - skipped}, пропущено — {skipped}"
            )
            return 0

        await db.commit()
        print(f"\nОбновлено услуг: {len(updated)}, пропущено — {skipped}")

    if args.panel and updated:
        await _update_panel(updated, target)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Выставить услугам срок «сейчас + N дней».",
    )
    parser.add_argument(
        "--type",
        choices=("remnawave", "wireguard", "all"),
        default="remnawave",
        help="какие услуги трогать (по умолчанию remnawave)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="срок в днях от текущего момента (по умолчанию 30)",
    )
    parser.add_argument(
        "--only-shorter",
        action="store_true",
        help="не сокращать срок тем, у кого осталось больше",
    )
    parser.add_argument(
        "--activate",
        action="store_true",
        help="включить услугу (is_active = true)",
    )
    parser.add_argument(
        "--panel",
        action="store_true",
        help="обновить expireAt в панели Remnawave",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="только показать, что изменится",
    )
    args = parser.parse_args()

    if args.days <= 0:
        raise SystemExit("--days должен быть положительным")

    raise SystemExit(asyncio.run(_apply(args)))


if __name__ == "__main__":
    main()
