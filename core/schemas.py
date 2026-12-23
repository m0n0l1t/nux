from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from core.config import build_invite_link


# ---- Auth Schemas ----
class UserRegisterRequest(BaseModel):
    invite_code: str = Field(..., min_length=1, description="Invite code")
    username: str = Field(..., min_length=3, max_length=100, description="Username")
    password: str = Field(..., min_length=6, description="Password")


class UserLoginRequest(BaseModel):
    username: str = Field(..., description="Username")
    password: str = Field(..., description="Password")


class TelegramRegisterRequest(BaseModel):
    invite_code: str = Field(..., min_length=1, description="Invite code для регистрации через Telegram")


class LinkCredentialsRequest(BaseModel):
    invite_code: str = Field(..., min_length=1, description="Инвайт-код, с которым аккаунт зарегистрирован в боте")
    username: str = Field(..., min_length=3, max_length=100, description="Username")
    password: str = Field(..., min_length=6, description="Password")


class TelegramConnectResponse(BaseModel):
    """Код и deep-link для привязки Telegram к аккаунту сайта."""
    code: str
    bot_username: str
    deep_link: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class RegisterResponse(BaseModel):
    message: str
    user_id: int


# ---- WireGuard Schemas ----
class WireGuardCreateRequest(BaseModel):
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Название услуги; если не задано — сгенерируем забавное",
    )


class WireGuardResponse(BaseModel):
    id: int
    name: str
    expiration_date: datetime
    days_left: int
    lifetime: bool = Field(
        False, description="Услуга бессрочная (роль владельца — lifetime)"
    )
    address: str | None = None
    public_key: str | None = None


class WireGuardListResponse(BaseModel):
    id: int
    name: str
    expiration_date: datetime
    days_left: int
    lifetime: bool = Field(
        False, description="Услуга бессрочная (роль владельца — lifetime)"
    )
    address: str | None
    public_key: str | None


# ---- Remnawave (раздел «Мобильный») Schemas ----
class RemnawaveCreateRequest(BaseModel):
    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Название подписки; если не задано — сгенерируем забавное",
    )


class RemnawaveResponse(BaseModel):
    id: int
    name: str
    link: str | None = None
    expiration_date: datetime | None = None
    days_left: int = 0
    lifetime: bool = Field(
        False, description="Подписка бессрочная (роль владельца — lifetime)"
    )
    is_active: bool = True


# ---- Invite Schemas ----
class InviteCreateRequest(BaseModel):
    expires_at: datetime | None = None


class InviteResponse(BaseModel):
    id: int
    code: str
    creator_user_id: int
    used_by_user_id: int | None
    created_at: datetime
    used_at: datetime | None
    expires_at: datetime | None

    model_config = ConfigDict(from_attributes=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def registration_url(self) -> str:
        """Готовая ссылка на регистрацию с этим инвайтом."""
        return build_invite_link(self.code)


class InviteSummaryResponse(BaseModel):
    """Сводка по инвайтам вместо полного списка.

    Кабинету нужны только рабочие ссылки и остаток лимита: использованные
    ссылки уже мертвы, а список от них лишь растёт.
    """

    quota: int | None = Field(
        None, description="Лимит неиспользованных инвайтов; None — без лимита"
    )
    unused: int = Field(..., description="Неиспользованных инвайтов")
    used: int = Field(..., description="Инвайтов, уже приведших пользователя")
    invites: list[InviteResponse] = Field(
        default_factory=list, description="Неиспользованные инвайты (ссылки для друзей)"
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def remaining(self) -> int | None:
        """Сколько ещё инвайтов можно создать; None — лимита нет."""
        if self.quota is None:
            return None
        return max(0, self.quota - self.unused)


# ---- Admin Schemas ----
class AdminInviteCreateRequest(BaseModel):
    expires_at: datetime | None = None
    x_admin_uuid: str = Field(..., description="Admin UUID for authorization")


class AdminTopUpRequest(BaseModel):
    username: str | None = None
    user_id: int | None = None
    amount_stars: float = Field(..., gt=0, description="Amount to add in Telegram Stars")


class AdminCreateUserRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=100)
    password: str = Field(..., min_length=6)


# ---- Server Schemas ----
class ServerResponse(BaseModel):
    id: int
    ip: str
    max_services: int
    is_active: bool
    active_services: int = 0  # сколько активных услуг на сервере
    api_url: str | None = None  # URL Amnesia API этого сервера
    endpoint_host: str | None = None  # хост для Endpoint в .conf
    endpoint_port: int | None = None  # порт для Endpoint в .conf


class ServerUpsertRequest(BaseModel):
    ip: str = Field(..., min_length=1, max_length=50, description="IP-адрес сервера")
    max_services: int = Field(100, ge=1, description="Лимит услуг на сервере")
    is_active: bool = Field(True, description="Участвует ли сервер в выборе для новых услуг")
    api_url: str | None = Field(
        None, max_length=255, description="URL Amnesia API этого сервера"
    )
    endpoint_host: str | None = Field(
        None, max_length=255, description="Хост, который подставляется в Endpoint .conf"
    )
    endpoint_port: int | None = Field(
        None, ge=1, le=65535, description="Порт, который подставляется в Endpoint .conf"
    )


# ---- Admin Stats Schemas ----
class AdminDonationStats(BaseModel):
    """Сумма подтверждённых донатов в одной валюте."""

    currency: str
    amount: float
    count: int = Field(..., description="Сколько донатов учтено")


class AdminKeyResponse(BaseModel):
    """Админский ключ сайта — для админа, вошедшего по Telegram."""

    key: str = Field(..., description="Значение ADMIN_UUID")


class AdminStatsResponse(BaseModel):
    """Сводка для админской панели сайта."""

    users_total: int
    users_active: int
    users_with_telegram: int
    users_new_week: int = Field(..., description="Зарегистрировались за 7 дней")
    balance_total: float = Field(..., description="Сумма балансов пользователей в звёздах")
    services_total: int
    services_active: int = Field(..., description="Включены и не просрочены")
    services_expired: int
    services_expiring_soon: int = Field(..., description="Истекают в ближайшие дни")
    services_wireguard: int
    services_remnawave: int
    stars_total: float = Field(..., description="Сумма пополнений звёздами")
    stars_payments: int
    donations: list[AdminDonationStats]
    servers: list[ServerResponse]


class AdminUserItem(BaseModel):
    id: int
    username: str | None
    telegram_id: int | None
    is_active: bool
    is_admin: bool = False
    role: str = Field("user", description="Роль: user или lifetime (бессрочные услуги)")
    balance_stars: float
    invite_code_used: str | None
    created_at: datetime
    services_total: int
    services_active: int


class AdminUsersResponse(BaseModel):
    total: int = Field(..., description="Сколько пользователей подходит под фильтр")
    limit: int
    offset: int
    users: list[AdminUserItem]


class AdminUserOption(BaseModel):
    """Пользователь для выпадающего списка привязки внешнего конфига."""

    id: int
    username: str | None
    telegram_id: int | None


class AdminUserRoleRequest(BaseModel):
    """Смена роли пользователя в админке.

    `user` — обычная подписка, `lifetime` — услуги пользователя бессрочные.
    """

    role: Literal["user", "lifetime"] = Field(
        ..., description="user — обычная подписка, lifetime — бессрочные услуги"
    )


class AdminUserRoleResponse(BaseModel):
    """Итог смены роли: кому выдали и сколько услуг переставили."""

    id: int
    role: str
    services_updated: int = Field(..., description="Сколько услуг сменило срок")
    warnings: list[str] = Field(
        default_factory=list,
        description="Что не удалось обновить во внешней панели",
    )


class AdminUserOptionsResponse(BaseModel):
    total: int
    users: list[AdminUserOption]


class AdminServiceItem(BaseModel):
    id: int
    user_id: int
    username: str | None
    telegram_id: int | None
    service_type: str = Field(..., description="wireguard или remnawave")
    name: str
    expiration_date: datetime | None
    days_left: int = Field(..., description="Осталось дней; отрицательное — просрочена")
    lifetime: bool = Field(False, description="Услуга бессрочная")
    is_active: bool
    server_ip: str | None


class AdminServicesResponse(BaseModel):
    total: int = Field(..., description="Сколько услуг подходит под фильтр")
    limit: int
    offset: int
    services: list[AdminServiceItem]


class AdminExternalServiceItem(BaseModel):
    """Конфиг или подписка во внешнем сервисе без записи в базе Nux."""

    service_type: str = Field(..., description="wireguard (Компьютер) или remnawave (Мобильный)")
    external_id: str = Field(..., description="ID клиента в Amnesia или пользователя в Remnawave")
    name: str
    server: str | None = Field(None, description="IP-сервер Amnesia или адрес панели Remnawave")
    link: str | None = Field(None, description="Ссылка подписки (Remnawave); у Amnesia её нет")
    expiration_date: datetime | None = None
    is_active: bool = True
    details: str | None = Field(None, description="Протокол и адреса (Amnesia) или статус (Remnawave)")
    protocol: str | None = Field(
        default=None, description="Протокол клиента Amnesia — нужен для удаления"
    )


class AdminExternalServicesResponse(BaseModel):
    total: int
    services: list[AdminExternalServiceItem]
    warnings: list[str] = Field(
        default_factory=list, description="Что не удалось проверить (сервер или панель)"
    )


class AdminExternalDeleteRequest(BaseModel):
    """Удаление бесхозного конфига/подписки из внешнего сервиса."""

    service_type: str = Field(..., description="wireguard или remnawave")
    external_id: str = Field(..., min_length=1, max_length=100)
    server_ip: str | None = Field(
        None, max_length=255, description="IP сервера Amnesia (для wireguard)"
    )
    protocol: str | None = Field(
        None, max_length=50, description="Протокол клиента Amnesia (для wireguard)"
    )


class AdminExternalLinkRequest(BaseModel):
    """Привязка существующего внешнего конфига/подписки к пользователю сайта."""

    service_type: str = Field(..., description="wireguard или remnawave")
    external_id: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=255)
    user_id: int | None = Field(
        None, gt=0, description="Внутренний id пользователя из выпадающего списка"
    )
    user: str | None = Field(
        None,
        max_length=100,
        description="Логин, Telegram ID или id — если user_id не заполнен",
    )
    server_ip: str | None = Field(None, max_length=255, description="IP сервера Amnesia")
    link: str | None = Field(None, max_length=2000, description="Ссылка подписки Remnawave")
    expiration_date: datetime | None = None
    is_active: bool = True


# ---- Notification Schemas ----
class NotificationCreateRequest(BaseModel):
    """Объявление, которое админ пишет в админке сайта."""

    title: str | None = Field(
        None, max_length=120, description="Заголовок; пусто — будет «Уведомление»"
    )
    message: str = Field(
        ..., min_length=1, max_length=4000, description="Текст уведомления"
    )


class NotificationResponse(BaseModel):
    """Объявление для кабинета и истории админки."""

    id: int
    title: str | None
    message: str
    created_at: datetime
    telegram_total: int = Field(..., description="Сколько адресатов было в Telegram")
    telegram_sent: int = Field(..., description="Сколько сообщений дошло")
    telegram_failed: int = Field(..., description="Сколько не дошло")

    model_config = ConfigDict(from_attributes=True)


class NotificationListResponse(BaseModel):
    notifications: list[NotificationResponse]


class NotificationSendResponse(BaseModel):
    """Результат отправки: само объявление и была ли вообще рассылка."""

    notification: NotificationResponse
    telegram_configured: bool = Field(
        ..., description="Запущен ли бот, через который ушла рассылка"
    )


# ---- Billing Schemas ----
class BalanceResponse(BaseModel):
    balance_stars: float
    username: str


class PaymentRecord(BaseModel):
    id: int
    user_id: int
    telegram_payment_id: str | None
    amount_stars: float
    status: str
    description: str | None
    created_at: datetime
    completed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class PaymentHistoryResponse(BaseModel):
    payments: list[PaymentRecord]


class TopUpRequest(BaseModel):
    amount_stars: int = Field(..., ge=1, description="Amount in Telegram Stars")


# ---- Donation Alerts Schemas ----
class DonationPlanResponse(BaseModel):
    id: str = Field(..., description="Идентификатор тарифа: 30d, 90d, ...")
    days: int = Field(..., description="Сколько дней подписки даёт тариф")
    amount: float = Field(..., description="Сумма доната")
    currency: str = Field(..., description="Валюта доната")


class DonationPlansResponse(BaseModel):
    enabled: bool = Field(..., description="Настроена ли оплата через DonationAlerts")
    currency: str
    price_per_service: float = Field(
        0.0, description="Цена одной услуги за период подписки"
    )
    services_count: int = Field(0, description="Сколько услуг у пользователя")
    plans: list[DonationPlanResponse]


class DonationIntentResponse(BaseModel):
    id: int
    status: str
    code: str = Field(..., description="Код, который нужно указать в сообщении к донату")
    message: str = Field(..., description="Готовый текст сообщения с кодом")
    donation_url: str = Field(..., description="Страница донатов проекта")
    amount: float
    currency: str
    days: int
    all_services: bool = Field(
        False, description="Платёж покрывает все услуги пользователя"
    )


class DonationStatusResponse(BaseModel):
    id: int
    status: str
    days: int = Field(..., description="Сколько дней зачислено (0, пока не подтверждён)")
    expiration_date: datetime | None = None


class DonationPayStatusResponse(BaseModel):
    """Состояние платежа для публичной страницы оплаты (ищется по коду)."""

    code: str = Field(..., description="Код платежа")
    status: str = Field(..., description="pending — ждём донат, success — зачислен")
    amount: float
    currency: str
    days: int = Field(
        ..., description="Сколько дней даёт платёж (по факту — сколько начислено)"
    )
    message: str = Field(..., description="Готовый текст сообщения с кодом")
    donation_url: str = Field(..., description="Страница донатов проекта")
    service_name: str | None = Field(None, description="Услуга, которой добавятся дни")
    service_type: str | None = Field(
        None, description="Вид услуги: wireguard (Компьютер) или remnawave (Мобильный)"
    )
    expiration_date: datetime | None = Field(
        None, description="Новый срок услуги после подтверждения"
    )


class DonationPaymentRecord(BaseModel):
    id: int
    service_id: int | None
    all_services: bool | None = Field(
        None, description="Платёж покрывает все услуги пользователя"
    )
    amount: float
    currency: str
    days: int
    credited_days: int | None = Field(
        None, description="Сколько дней начислено по факту (NULL — ещё не подтверждён)"
    )
    status: str
    created_at: datetime
    completed_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


# ---- Cabinet Schemas ----
class CabinetBundleResponse(BaseModel):
    """Кабинет одним ответом: разметка и скрипт только для авторизованных."""

    html: str = Field(..., description="Фрагмент разметки кабинета")
    js: str = Field(..., description="Скрипт кабинета (внедряется после разметки)")
    username: str = Field("", description="Логин текущего пользователя")
    is_admin: bool = Field(
        False, description="Админ ли пользователь (Telegram привязан к ADMIN_TG)"
    )
