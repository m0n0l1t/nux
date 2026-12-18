from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


# === Вспомогательные модели ===
class Traffic(BaseModel):
    received: int
    sent: int


class Peer(BaseModel):
    id: str = Field(description="Идентификатор (PublicKey)")
    name: str | None = Field(None, description="Название peer'а")
    status: Literal["active", "disabled"] = Field(description="Статус ключа")
    allowedIps: list[str] = Field(description="Список разрешённых IP/подсетей")
    lastHandshake: int = Field(description="Время последнего рукопожатия")
    traffic: Traffic
    endpoint: str | None = Field(None, description="Адрес и порт подключения")
    online: bool
    expiresAt: int | None = Field(None, description="Дата окончания доступа")
    protocol: Literal["amneziawg", "amneziawg3", "xray"] = Field(
        description="Протокол подключения"
    )


class Client(BaseModel):
    username: str = Field(description="Имя клиента")
    peers: list[Peer] = Field(description="Список peer'ов клиента")


class ClientsResponse(BaseModel):
    total: int = Field(description="Количество всех элементов")
    items: list[Client]


# === Модели для создания клиента ===
class CreateClientRequest(BaseModel):
    clientName: str = Field(description="Имя клиента")
    protocol: Literal["amneziawg", "amneziawg3", "xray"] = Field(
        default="amneziawg3",
        description="Протокол подключения",
    )
    expiresAt: int | None = Field(default=None, description="Дата окончания доступа")


class ClientInfo(BaseModel):
    """Модель для валидации данных клиента."""
    id: str
    config: str
    protocol: str

    @field_validator("config")
    def config_must_start_with_vpn(cls, v: str) -> str:
        """Проверяет, что конфигурация начинается с 'vpn://'."""
        if not v.startswith("vpn://"):
            raise ValueError('config must start with "vpn://"')
        return v

    @field_validator("protocol")
    def protocol_must_be_allowed(cls, v: str) -> str:
        """Проверяет, что протокол входит в список допустимых."""
        allowed = {"amneziawg", "amneziawg3", "xray"}
        if v not in allowed:
            raise ValueError(f"protocol must be one of {allowed}")
        return v


class CreateClientResponse(BaseModel):
    message: str
    client: ClientInfo  # содержит id, config, protocol


# === Модели для обновления/удаления клиента ===
class UpdateClientRequest(BaseModel):
    clientId: str = Field(description="Идентификатор (PublicKey)")
    protocol: Literal["amneziawg", "amneziawg3", "xray"] | None = Field(
        default="amneziawg3"
    )
    expiresAt: int | None = None
    status: Literal["active", "disabled"] | None = None


class DeleteClientRequest(BaseModel):
    clientId: str = Field(description="Идентификатор (PublicKey)")
    protocol: Literal["amneziawg", "amneziawg3", "xray"] = Field(
        default="amneziawg3"
    )


class ActionResponse(BaseModel):
    message: str


# === Модели для информации о сервере ===
class ServerInfo(BaseModel):
    id: str
    region: str
    weight: float
    maxPeers: int
    totalPeers: int
    protocols: list[Literal["amneziawg", "amneziawg3", "xray"]]


# === Модели для метрик нагрузки ===
class CpuInfo(BaseModel):
    cores: int


class MemoryInfo(BaseModel):
    totalBytes: int
    freeBytes: int
    usedBytes: int


class DiskInfo(BaseModel):
    totalBytes: int
    usedBytes: int
    availableBytes: int
    usedPercent: float


class NetworkInfo(BaseModel):
    rxBytes: int
    txBytes: int


class DockerContainerMetrics(BaseModel):
    name: str
    cpuPercent: float | None = None
    memUsageBytes: int | None = None
    memLimitBytes: int | None = None
    netRxBytes: int | None = None
    netTxBytes: int | None = None
    pids: int | None = None


class DockerInfo(BaseModel):
    containers: list[DockerContainerMetrics]


class ServerLoad(BaseModel):
    timestamp: str = Field(description="Время формирования ответа (ISO)")
    uptimeSec: float
    loadavg: list[float] = Field(..., min_length=3, max_length=3)
    cpu: CpuInfo
    memory: MemoryInfo
    disk: DiskInfo | None = None
    network: NetworkInfo | None = None
    docker: DockerInfo | None = None


# === Модели для резервного копирования ===
class BackupClientInfo(BaseModel):
    clientId: str
    publicKey: str
    userData: dict[str, Any] = Field(
        ..., description="Содержит clientName, creationDate, expiresAt"
    )


class BackupProtocolAmnezia(BaseModel):
    wgConfig: str
    presharedKey: str
    serverPublicKey: str
    clients: list[BackupClientInfo]


class BackupProtocolXray(BaseModel):
    serverConfig: str
    uuid: str
    publicKey: str
    privateKey: str
    shortId: str


class Backup(BaseModel):
    generatedAt: datetime
    serverId: str | None = None
    protocols: list[Literal["amneziawg", "amneziawg3", "xray"]]
    amnezia: BackupProtocolAmnezia | None = None
    amneziaWg2: BackupProtocolAmnezia | None = None
    xray: BackupProtocolXray | None = None

    @model_validator(mode="after")
    def validate_protocol_presence(self):
        for proto in self.protocols:
            if proto == "amneziawg" and self.amnezia is None:
                raise ValueError(
                    "amnezia must be provided when protocol 'amneziawg' is in protocols"
                )
            if proto == "amneziawg3" and self.amneziaWg2 is None:
                raise ValueError(
                    "amneziaWg2 must be provided when protocol 'amneziawg3' is in protocols"
                )
            if proto == "xray" and self.xray is None:
                raise ValueError(
                    "xray must be provided when protocol 'xray' is in protocols"
                )
        return self


# Для POST запроса на импорт бэкапа используем ту же модель
BackupRequest = Backup


# === Модель ошибки ===
class ErrorResponse(BaseModel):
    message: str