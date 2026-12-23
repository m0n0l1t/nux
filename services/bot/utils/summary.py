"""Сводка для шапки главного меню: услуги и дни до ближайшего окончания.

Строка появляется над кнопками главного меню (и на экране `/start`), чтобы
пользователь сразу видел, сколько у него услуг и когда истекает ближайшая:
именно эта дата определяет, когда пропадёт доступ.
"""

from core.utils import days_left
from db.repositories import ServiceRepository


async def services_summary(db, user) -> str:
    """HTML-строка со сводкой по услугам пользователя.

    `db` — открытая сессия, `user` — пользователь из `UserRepository`. Считаем
    все услуги, а дни берём по самому близкому сроку среди активных: у
    отключённых услуг сроки не важны.
    """
    services = await ServiceRepository.get_by_user(db, user.id)
    if not services:
        return "📦 Услуг пока нет"

    total = f"📦 Услуг: <b>{len(services)}</b>"
    expirations = [
        service.expiration_date
        for service in services
        if service.is_active and service.expiration_date
    ]
    if not expirations:
        return f"{total} · ⛔️ все отключены"

    nearest = min(days_left(date) for date in expirations)
    if nearest < 0:
        return f"{total} · ⛔️ есть просроченные"
    if nearest == 0:
        return f"{total} · ⏳ истекает сегодня"
    return f"{total} · ⏳ осталось: <b>{nearest}</b> дн."
