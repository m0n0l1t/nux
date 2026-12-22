"""Агрегаты для админской панели сайта.

Отдельный модуль, потому что статистика собирает данные сразу из нескольких
таблиц (пользователи, услуги, платежи, донаты) и не относится ни к одному из
предметных репозиториев.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import String, and_, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import DonationPayment, Payment, Service, User


def _utc_now() -> datetime:
    """Naive UTC — в таком виде даты лежат в БД (см. `models._utc_now`)."""
    return datetime.now(UTC).replace(tzinfo=None)


class AdminStatsRepository:
    @staticmethod
    async def get_overview(
        db: AsyncSession, expiring_days: int = 3
    ) -> dict[str, Any]:
        """Сводка по пользователям, услугам и оплатам.

        «Активная» услуга — включённая и не просроченная: именно такие реально
        используются в данный момент. Истёкшие остаются в базе, пока их не
        удалят, поэтому считаются отдельно.
        """
        now = _utc_now()
        soon = now + timedelta(days=expiring_days)

        users = (
            await db.execute(
                select(
                    func.count(User.id),
                    func.coalesce(
                        func.sum(case((User.is_active.is_(True), 1), else_=0)), 0
                    ),
                    func.coalesce(
                        func.sum(case((User.telegram_id.is_not(None), 1), else_=0)), 0
                    ),
                    func.coalesce(
                        func.sum(
                            case((User.created_at >= now - timedelta(days=7), 1), else_=0)
                        ),
                        0,
                    ),
                    func.coalesce(func.sum(User.balance_stars), 0.0),
                )
            )
        ).one()
        (
            users_total,
            users_active,
            users_with_telegram,
            users_new_week,
            balance_total,
        ) = users

        is_running = and_(Service.is_active.is_(True), Service.expiration_date > now)
        services = (
            await db.execute(
                select(
                    func.count(Service.id),
                    func.coalesce(func.sum(case((is_running, 1), else_=0)), 0),
                    func.coalesce(
                        func.sum(case((Service.expiration_date <= now, 1), else_=0)), 0
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (and_(is_running, Service.service_type == "wireguard"), 1),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (and_(is_running, Service.service_type == "remnawave"), 1),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (and_(is_running, Service.expiration_date <= soon), 1),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                )
            )
        ).one()
        (
            services_total,
            services_active,
            services_expired,
            services_wireguard,
            services_remnawave,
            services_expiring_soon,
        ) = services

        stars_total, stars_payments = (
            await db.execute(
                select(
                    func.coalesce(func.sum(Payment.amount_stars), 0.0),
                    func.count(Payment.id),
                ).where(Payment.status == "success")
            )
        ).one()

        # Валюты донатов могут отличаться, поэтому суммы группируем по валюте,
        # а не складываем в одно число.
        donations = (
            await db.execute(
                select(
                    DonationPayment.currency,
                    func.coalesce(func.sum(DonationPayment.amount), 0.0),
                    func.count(DonationPayment.id),
                )
                .where(DonationPayment.status == "success")
                .group_by(DonationPayment.currency)
                .order_by(func.sum(DonationPayment.amount).desc())
            )
        ).all()

        return {
            "users_total": int(users_total or 0),
            "users_active": int(users_active or 0),
            "users_with_telegram": int(users_with_telegram or 0),
            "users_new_week": int(users_new_week or 0),
            "balance_total": float(balance_total or 0.0),
            "services_total": int(services_total or 0),
            "services_active": int(services_active or 0),
            "services_expired": int(services_expired or 0),
            "services_expiring_soon": int(services_expiring_soon or 0),
            "services_wireguard": int(services_wireguard or 0),
            "services_remnawave": int(services_remnawave or 0),
            "stars_total": float(stars_total or 0.0),
            "stars_payments": int(stars_payments or 0),
            "donations": [
                {"currency": currency, "amount": float(amount or 0.0), "count": int(count)}
                for currency, amount, count in donations
            ],
        }

    @staticmethod
    async def list_users(
        db: AsyncSession,
        search: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[tuple[User, int, int]]]:
        """Пользователи с числом услуг: всего и активных.

        Возвращает `(общее_количество, [(пользователь, услуг_всего, услуг_активных)])`.
        `search` ищет по логину, инвайт-коду и Telegram ID.
        """
        now = _utc_now()
        is_running = and_(Service.is_active.is_(True), Service.expiration_date > now)
        services_total = func.count(Service.id)
        services_active = func.coalesce(
            func.sum(case((is_running, 1), else_=0)), 0
        )

        condition = None
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            condition = or_(
                User.username.ilike(pattern),
                User.invite_code_used.ilike(pattern),
                cast(User.telegram_id, String).like(pattern),
            )

        query = select(User, services_total, services_active).outerjoin(
            Service, Service.user_id == User.id
        )
        total_query = select(func.count(User.id))
        if condition is not None:
            query = query.where(condition)
            total_query = total_query.where(condition)

        query = (
            query.group_by(User.id)
            .order_by(services_total.desc(), User.id)
            .limit(limit)
            .offset(offset)
        )

        result = await db.execute(query)
        rows = [
            (user, int(total or 0), int(active or 0))
            for user, total, active in result.all()
        ]

        total = (await db.execute(total_query)).scalar() or 0
        return int(total), rows
