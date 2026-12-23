from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.roles import ROLE_USER
from db.database import Base


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    username: Mapped[str | None] = mapped_column(String(100), unique=True, index=True, nullable=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    invite_code_used: Mapped[str | None] = mapped_column(String(36), nullable=True)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    telegram_registered: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Явный признак админа сайта: позволяет назначить админа прямо в БД,
    # не привязывая его Telegram к ADMIN_TG.
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # Роль аккаунта: `user` — обычная подписка, `lifetime` — услуги бессрочные
    # (см. `core/roles.py`). Права админа роли не заменяют: это `is_admin`.
    role: Mapped[str] = mapped_column(
        String(20), default=ROLE_USER, server_default=ROLE_USER
    )
    invite_quota: Mapped[int] = mapped_column(Integer, default=5)
    balance_stars: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(), onupdate=datetime.now())

    # Связи
    services = relationship("Service", back_populates="user", cascade="all, delete-orphan")
    invites_created = relationship("Invite", foreign_keys="Invite.creator_user_id", back_populates="creator")
    invites_used = relationship("Invite", foreign_keys="Invite.used_by_user_id", back_populates="used_by")
    payments = relationship("Payment", back_populates="user", cascade="all, delete-orphan")
    donation_payments = relationship(
        "DonationPayment", back_populates="user", cascade="all, delete-orphan"
    )
    feedbacks = relationship(
        "Feedback", back_populates="user", cascade="all, delete-orphan"
    )

class Invite(Base):
    __tablename__ = "invites"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(36), unique=True, index=True, nullable=False)
    creator_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    used_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now())
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    creator = relationship("User", foreign_keys=[creator_user_id], back_populates="invites_created")
    used_by = relationship("User", foreign_keys=[used_by_user_id], back_populates="invites_used")

class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    telegram_payment_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    amount_stars: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user = relationship("User", back_populates="payments")


def _utc_now() -> datetime:
    """Naive UTC — в таком виде пишем даты в БД (см. AGENTS.md)."""
    return datetime.now(UTC).replace(tzinfo=None)


class DonationPayment(Base):
    """Оплата подписки через DonationAlerts.

    Пользователь переводит `amount` в валюте `currency` на страницу донатов и
    указывает в сообщении код `code`. Пока донат не найден в API, платёж висит
    в статусе `pending`. После подтверждения к услуге добавляются `days` дней,
    а id доната сохраняется в `external_id`, чтобы один донат не зачли дважды.

    Донатов с одним кодом может быть несколько: все они зачитываются (см.
    `DonationPaymentDonation`), а `credited_days` хранит сумму начисленных дней.
    """
    __tablename__ = "donation_payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    # Услуга, к которой добавить дни. NULL у новых платежей: донат покрывает
    # все услуги пользователя (оплата по количеству услуг), а также у старых
    # платежей, где услугу успели удалить.
    service_id: Mapped[int | None] = mapped_column(
        ForeignKey("services.id", ondelete="SET NULL"), nullable=True
    )
    # Платёж покрывает все услуги пользователя, а не одну выбранную.
    all_services: Mapped[bool | None] = mapped_column(
        Boolean, default=False, nullable=True
    )
    # Код, который пользователь вписывает в сообщение к донату
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="RUB")
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    # Сколько дней начислено по факту: донатов с одним кодом может быть
    # несколько, тогда это больше `days`. NULL — платёж ещё не подтверждён.
    credited_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # id доната в DonationAlerts — заполняется при подтверждении
    external_id: Mapped[str | None] = mapped_column(String(50), unique=True, nullable=True)
    # Текст сообщения из доната (для разбора спорных случаев)
    message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user = relationship("User", back_populates="donation_payments")
    service = relationship("Service")


class DonationPaymentDonation(Base):
    """Донат, зачтённый платежу.

    С одним кодом может прийти несколько донатов: пользователь отправил
    несколько раз или донат задвоился. Каждый зачитывается один раз, поэтому
    его id лежит отдельной строкой: в `DonationPayment.external_id` помещается
    только первый донат. Так же защищаемся от зачёта одного доната двум
    платежам.
    """
    __tablename__ = "donation_payment_donations"
    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("donation_payments.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # id доната в DonationAlerts — уникален: один донат — один зачёт
    donation_id: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    # Сколько дней начислено за этот донат (пропорционально его сумме)
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)


class DonationAlertToken(Base):
    """Пара токенов приложения в DonationAlerts.

    `refresh_token` одноразовый: при каждом обновлении DonationAlerts выдаёт
    новый и аннулирует старый. Держать его только в env нельзя — после первого
    же обмена там остаётся мёртвое значение, и API отвечает 401.
    """
    __tablename__ = "donation_alert_tokens"
    # Провайдер; пока он один — `donationalerts`
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Когда истекает access_token (naive UTC). NULL — бессрочный на вид.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)


class Server(Base):
    """Таблица для учёта серверов и их лимитов"""
    __tablename__ = "servers"
    id: Mapped[int] = mapped_column(primary_key=True)
    ip: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    max_services: Mapped[int] = mapped_column(Integer, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # URL Amnesia API этого сервера; если пусто — общий AMNESIA_URL из .env
    api_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Что подставлять в Endpoint .conf клиентов этого сервера (каскад/входной хост)
    endpoint_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    endpoint_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Параметры AmneziaWG сервера (обфускация, ключи) из Amnesia API
    config_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(), onupdate=datetime.now())

    # Опционально: можно добавить регион, тип и т.д.

class Service(Base):
    """Единая таблица для всех видов сервисов (wireguard, remnawave)"""
    __tablename__ = "services"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    service_type: Mapped[str] = mapped_column(String(50), nullable=False)  # 'wireguard', 'remnawave'
    name: Mapped[str] = mapped_column(String(100), nullable=False, default="Service")
    link: Mapped[str | None] = mapped_column(String(2000), nullable=True)   # Основная ссылка/конфиг
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)  # ID во внешней системе (для удаления/обновления)
    server_ip: Mapped[str | None] = mapped_column(String(50), nullable=True)     # IP сервера, где размещён сервис
    # Разобранный конфиг клиента из Amnesia API: из него собирается .conf на выдачу
    config_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    expiration_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # Когда пользователю отправлено уведомление о скором окончании подписки.
    # NULL — ещё не уведомляли; сбрасывается при продлении.
    expiry_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now(), onupdate=datetime.now())

    user = relationship("User", back_populates="services")


class Notification(Base):
    """Объявление администратора.

    Пишется в админке сайта и уходит двумя путями: в кабинет на сайте (пока
    пользователь не подтвердит прочтение) и в Telegram всем, кто привязал
    бота. Счётчики рассылки сохраняются здесь же, чтобы в админке было видно,
    дошло ли сообщение.
    """
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    # Заголовок необязателен: короткие объявления можно писать без него
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)
    # Сколько адресатов было, сколько дошло и сколько отвалилось
    telegram_total: Mapped[int] = mapped_column(Integer, default=0)
    telegram_sent: Mapped[int] = mapped_column(Integer, default=0)
    telegram_failed: Mapped[int] = mapped_column(Integer, default=0)


class NotificationRead(Base):
    """Отметка «Понятно»: объявление прочитано конкретным пользователем.

    Одна запись на пару «объявление — пользователь», иначе повторное нажатие
    плодило бы дубли и объявление могло бы вернуться в кабинет.
    """
    __tablename__ = "notification_reads"
    __table_args__ = (
        UniqueConstraint(
            "notification_id",
            "user_id",
            name="uq_notification_reads_notification_user",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    notification_id: Mapped[int] = mapped_column(
        ForeignKey("notifications.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    read_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)


class Feedback(Base):
    """Предложение по улучшению сервиса из бота.

    Пользователь пишет идею текстом в разделе «💡 Предложить идею»: текст
    сохраняется здесь и сразу уходит администратору в Telegram. Раздел
    «💡 Идеи» в админке бота показывает накопленные предложения, чтобы
    мгновенное сообщение не потерялось в переписке; кнопка «✅ Обработано»
    переводит `status` в `processed`.
    """
    __tablename__ = "feedbacks"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    # `new` — предложение ещё не разобрано, `processed` — обработано админом
    status: Mapped[str] = mapped_column(String(20), default="new")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utc_now)

    user = relationship("User", back_populates="feedbacks")