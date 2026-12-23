"""Роли пользователей и «бессрочные» услуги.

Обычный аккаунт живёт по сроку подписки: `services.expiration_date` двигают
оплаты, а фоновая задача удаляет истёкшие услуги. Админ может выдать
пользователю роль `lifetime` — тогда услуги не истекают и не удаляются.

Срок бессрочной услуги хранится в той же колонке `expiration_date` далёкой
датой, а не отдельным флагом: фон проверки сроков, статистика и фильтры
остаются как есть. Отличить такую дату можно по году, поэтому старые записи
и уже отданные клиентам ответы API ничего не ломают.
"""

from datetime import datetime

# Обычный аккаунт: подписка по сроку
ROLE_USER = "user"
# Бессрочный аккаунт: услуги не истекают (роль выдаёт админ)
ROLE_LIFETIME = "lifetime"

ROLES = (ROLE_USER, ROLE_LIFETIME)

# С какого года дата окончания считается признаком бессрочности
LIFETIME_YEAR = 9000

# Что лежит в `services.expiration_date` у бессрочной услуги: максимум,
# который безопасно пишется в `TIMESTAMP` без таймзоны.
LIFETIME_EXPIRATION = datetime(9999, 12, 31, 23, 59, 59)


def is_lifetime_role(user) -> bool:
    """Выдана ли пользователю роль «бессрочный».

    `getattr` — чтобы тестовые заглушки без поля роли считались обычными.
    """
    return getattr(user, "role", ROLE_USER) == ROLE_LIFETIME


def is_lifetime_expiration(value: datetime | None) -> bool:
    """Бессрочная ли услуга: в дате окончания стоит далёкий год."""
    return value is not None and value.year >= LIFETIME_YEAR


def lifetime_expiration() -> datetime:
    """Дата окончания, которой помечается бессрочная услуга."""
    return LIFETIME_EXPIRATION
