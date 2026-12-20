from pydantic import BaseModel, ConfigDict


class Donation(BaseModel):
    """Один донат из ответа DonationAlerts.

    API отдаёт заметно больше полей, лишние игнорируются. `id` бывает и
    числом, и строкой — для сверки с платежом он всё равно приводится к строке.
    """

    model_config = ConfigDict(extra="ignore")

    id: int | str
    name: str | None = None
    username: str | None = None
    message: str | None = None
    amount: float = 0.0
    currency: str | None = None
    # Формат даты в ответе API нестабилен (в доках `HH.MM.SS`, в примерах —
    # `HH:MM:SS`), а для сверки платежа она не используется: храним как есть.
    created_at: str | None = None
