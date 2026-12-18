from datetime import datetime


def days_left(expiration_date: datetime) -> int:
    """Сколько полных дней осталось до `expiration_date`.

    В БД дата хранится без таймзоны (naive UTC), но функция терпима и к
    aware-значениям: «сейчас» берётся в той же таймзоне.
    """
    return (expiration_date - datetime.now(expiration_date.tzinfo)).days
