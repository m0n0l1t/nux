from datetime import datetime


def days_left(expiration_date: datetime) -> int:
    """Сколько полных дней осталось до `expiration_date`.

    Дата может быть как timezone-aware (так её проставляет
    `WireGuardRepository`), так и naive (после чтения из колонки без
    таймзоны), поэтому «сейчас» берётся в той же таймзоне.
    """
    return (expiration_date - datetime.now(expiration_date.tzinfo)).days
