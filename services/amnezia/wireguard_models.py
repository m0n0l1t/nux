import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from core.config import WG_CONFIG_ENDPOINT_HOST
from core.logger import logger
from services.amnezia.decoder import decode_vpn_config

# Параметры обфускации AmneziaWG. В awg3 H1..H4 — диапазоны вида
# «1342440977-1775568289», а I1..I5 — строки-спецификации пакетов, поэтому
# они хранятся текстом, а не числами: int() съедал их и .conf выходил битым.
OBFUSCATION_FIELDS = (
    "jc",
    "jmin",
    "jmax",
    "s1",
    "s2",
    "s3",
    "s4",
    "h1",
    "h2",
    "h3",
    "h4",
    "i1",
    "i2",
    "i3",
    "i4",
    "i5",
)
INT_OBFUSCATION_FIELDS = frozenset({"jc", "jmin", "jmax", "s1", "s2", "s3", "s4"})

_INTERFACE_KEYS = {
    "address": "address",
    "dns": "dns",
    "privatekey": "private_key",
    **{name: name for name in OBFUSCATION_FIELDS},
}

_PEER_KEYS = {
    "publickey": "public_key",
    "presharedkey": "preshared_key",
    "allowedips": "allowed_ips",
    "endpoint": "endpoint",
    "persistentkeepalive": "persistent_keepalive",
}


def transform_endpoint(endpoint: str, host_mapping: dict[str, str]) -> str:
    """
    Заменяет хосты в endpoint согласно mapping.
    
    :param endpoint: исходный endpoint (например, 'old-host.com:51820')
    :param host_mapping: словарь замен, например {'old-host.com': 'new-host.com'}
    :return: трансформированный endpoint
    """
    result = endpoint
    for old_host, new_host in host_mapping.items():
        if old_host in result:
            result = result.replace(old_host, new_host)
    return result


def parse_config_sections(config_str: str) -> dict[str, dict[str, str]]:
    """Разбирает .conf в словарь секций: {'Interface': {'Address': '...'}}."""
    sections: dict[str, dict[str, str]] = {}
    current: str | None = None

    for raw_line in config_str.strip().splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            sections.setdefault(current, {})
        elif current is not None and "=" in line:
            key, value = line.split("=", 1)
            sections[current][key.strip()] = value.strip()

    return sections


def _interface_data(raw: dict[str, str]) -> dict[str, Any]:
    """Приводит секцию [Interface] к полям InterfaceConfig."""
    data: dict[str, Any] = {}
    for key, value in raw.items():
        field = _INTERFACE_KEYS.get(key.lower())
        if field is None:
            continue
        if field in INT_OBFUSCATION_FIELDS:
            try:
                data[field] = int(value)
            except ValueError:
                continue
        else:
            data[field] = value
    return data


def _peer_data(raw: dict[str, str]) -> dict[str, Any]:
    """Приводит секцию [Peer] к полям PeerConfig."""
    data: dict[str, Any] = {}
    for key, value in raw.items():
        field = _PEER_KEYS.get(key.lower())
        if field is None:
            continue
        if field == "persistent_keepalive":
            try:
                data[field] = int(value)
            except ValueError:
                continue
        else:
            data[field] = value
    return data


def _join(value: str | list[str]) -> str:
    if isinstance(value, list):
        return ", ".join(value)
    return value


class InterfaceConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    address: str | list[str] | None = None
    dns: str | list[str] | None = None
    private_key: str | None = Field(None, alias='PrivateKey')
    jc: int | None = None
    jmin: int | None = None
    jmax: int | None = None
    s1: int | None = None
    s2: int | None = None
    s3: int | None = None
    s4: int | None = None
    h1: str | None = None
    h2: str | None = None
    h3: str | None = None
    h4: str | None = None
    i1: str | None = None
    i2: str | None = None
    i3: str | None = None
    i4: str | None = None
    i5: str | None = None

    @field_validator('address', mode='before')
    def split_address(cls, v):
        if isinstance(v, str) and ',' in v:
            return [addr.strip() for addr in v.split(',')]
        return v

    @field_validator('dns', mode='before')
    def split_dns(cls, v):
        if v is not None and isinstance(v, str) and ',' in v:
            return [dns.strip() for dns in v.split(',')]
        return v

    @field_validator('private_key')
    def validate_private_key(cls, v):
        if v is not None and len(v) != 44:
            raise ValueError('PrivateKey must be 44 characters base64 string')
        return v

    @field_validator('h1', 'h2', 'h3', 'h4', 'i1', 'i2', 'i3', 'i4', 'i5', mode='before')
    def as_text(cls, v):
        # H1..H4 — диапазоны, I1..I5 — спецификации пакетов: это не числа.
        if v is None:
            return None
        return str(v)


class PeerConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    public_key: str = Field(..., alias='PublicKey')
    preshared_key: str | None = Field(None, alias='PresharedKey')
    allowed_ips: str | list[str] = Field(..., alias='AllowedIPs')
    endpoint: str = Field(..., alias='Endpoint')
    persistent_keepalive: int | None = Field(None, alias='PersistentKeepalive')

    @field_validator('public_key', 'preshared_key')
    def validate_base64_key(cls, v):
        if v is not None and len(v) != 44:
            raise ValueError('Key must be 44 characters base64 string')
        return v

    @field_validator('allowed_ips', mode='before')
    def split_allowed_ips(cls, v):
        if isinstance(v, str) and ',' in v:
            return [ip.strip() for ip in v.split(',')]
        return v

    @field_validator('endpoint')
    def validate_endpoint(cls, v):
        if not re.match(r'^([a-zA-Z0-9.-]+|\d+\.\d+\.\d+\.\d+|\:[a-fA-F0-9:]+):\d+$', v):
            raise ValueError('Invalid endpoint format')
        return v

    @field_validator('persistent_keepalive')
    def validate_keepalive(cls, v):
        if v is not None and v <= 0:
            raise ValueError('PersistentKeepalive must be positive integer')
        return v


class AmneziaServerConfig(BaseModel):
    """Параметры AmneziaWG-сервера, нужные для сборки клиентских .conf.

    Хранится в `servers.config_data`. Приватный ключ сервера и адреса
    конкретных клиентов сюда не попадают.
    """

    public_key: str | None = None
    preshared_key: str | None = None
    # Порт прослушивания сервера — справочно: в .conf остаётся порт из
    # клиентского конфига (за NAT он может отличаться от ListenPort).
    listen_port: int | None = None
    interface: InterfaceConfig | None = None

    @classmethod
    def from_backup(
        cls,
        wg_config: str | None,
        server_public_key: str | None = None,
        preshared_key: str | None = None,
    ) -> 'AmneziaServerConfig':
        """Собирает параметры из `wgConfig` бэкапа Amnesia (серверный .conf)."""
        interface = None
        listen_port = None

        if wg_config:
            interface_raw = parse_config_sections(wg_config).get('Interface', {})
            lowered = {key.lower(): value for key, value in interface_raw.items()}

            port_value = lowered.get('listenport')
            if port_value and port_value.isdigit():
                listen_port = int(port_value)

            data = _interface_data(interface_raw)
            # Ключ сервера и адрес его интерфейса клиенту не нужны.
            data.pop('private_key', None)
            data.pop('address', None)
            try:
                interface = InterfaceConfig(**data)
            except ValidationError as error:
                logger.warning("Не удалось разобрать wgConfig сервера: %s", error)

        return cls(
            public_key=server_public_key,
            preshared_key=preshared_key,
            listen_port=listen_port,
            interface=interface,
        )


class WireGuardConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    interface: InterfaceConfig
    peer: PeerConfig

    @classmethod
    def from_link(cls, link: str) -> 'WireGuardConfig':
        return WireGuardConfig.from_str(decode_vpn_config(link))

    @classmethod
    def from_str(cls, config_str: str) -> 'WireGuardConfig':
        sections = parse_config_sections(config_str)

        interface = InterfaceConfig(**_interface_data(sections.get('Interface', {})))
        peer = PeerConfig(**_peer_data(sections.get('Peer', {})))
        return cls(interface=interface, peer=peer)

    def to_config_str(self) -> str:
        """Преобразует объект в строку конфигурации WireGuard/AmneziaWG."""
        lines = []

        # Секция Interface
        lines.append("[Interface]")
        if self.interface.address is not None:
            lines.append(f"Address = {_join(self.interface.address)}")

        if self.interface.dns is not None:
            lines.append(f"DNS = {_join(self.interface.dns)}")

        if self.interface.private_key is not None:
            lines.append(f"PrivateKey = {self.interface.private_key}")

        # AmneziaWG дополнительные поля
        if self.interface.jc is not None:
            lines.append(f"Jc = {self.interface.jc}")
        if self.interface.jmin is not None:
            lines.append(f"Jmin = {self.interface.jmin}")
        if self.interface.jmax is not None:
            lines.append(f"Jmax = {self.interface.jmax}")
        if self.interface.s1 is not None:
            lines.append(f"S1 = {self.interface.s1}")
        if self.interface.s2 is not None:
            lines.append(f"S2 = {self.interface.s2}")
        if self.interface.s3 is not None:
            lines.append(f"S3 = {self.interface.s3}")
        if self.interface.s4 is not None:
            lines.append(f"S4 = {self.interface.s4}")
        if self.interface.h1 is not None:
            lines.append(f"H1 = {self.interface.h1}")
        if self.interface.h2 is not None:
            lines.append(f"H2 = {self.interface.h2}")
        if self.interface.h3 is not None:
            lines.append(f"H3 = {self.interface.h3}")
        if self.interface.h4 is not None:
            lines.append(f"H4 = {self.interface.h4}")

        # I1..I5 Amnezia-клиент ожидает все пять строк, пустые — тоже.
        for index, value in enumerate(
            (
                self.interface.i1,
                self.interface.i2,
                self.interface.i3,
                self.interface.i4,
                self.interface.i5,
            ),
            start=1,
        ):
            lines.append(f"I{index} = {value or ''}")

        lines.append("")  # пустая строка между секциями

        # Секция Peer
        lines.append("[Peer]")
        lines.append(f"PublicKey = {self.peer.public_key}")

        if self.peer.preshared_key is not None:
            lines.append(f"PresharedKey = {self.peer.preshared_key}")

        lines.append(f"AllowedIPs = {_join(self.peer.allowed_ips)}")
        lines.append(f"Endpoint = {self.peer.endpoint}")

        if self.peer.persistent_keepalive is not None:
            lines.append(f"PersistentKeepalive = {self.peer.persistent_keepalive}")

        return "\n".join(lines)

    def with_endpoint(self, host: str | None = None, port: int | None = None) -> 'WireGuardConfig':
        """Копия конфига с подменённым хостом и/или портом в Endpoint пира."""
        old_host, sep, old_port = self.peer.endpoint.rpartition(":")
        if not sep or not old_host:
            return self

        new_host = host or old_host
        new_port = str(port) if port else old_port
        if new_host == old_host and new_port == old_port:
            return self

        peer = self.peer.model_copy(update={"endpoint": f"{new_host}:{new_port}"})
        return self.model_copy(update={"peer": peer})

    def with_endpoint_host(self, host: str) -> 'WireGuardConfig':
        """Копия конфига с подменённым хостом в Endpoint пира (порт сохраняется)."""
        return self.with_endpoint(host=host, port=None)

    def apply_server(self, server: AmneziaServerConfig) -> 'WireGuardConfig':
        """Накладывает параметры сервера: обфускацию, DNS и ключи пира."""
        interface = self.interface
        if server.interface is not None:
            updates = {
                field: getattr(server.interface, field)
                for field in OBFUSCATION_FIELDS
                if getattr(server.interface, field) is not None
            }
            if server.interface.dns is not None:
                updates["dns"] = server.interface.dns
            if updates:
                interface = interface.model_copy(update=updates)

        peer_updates = {}
        if server.public_key:
            peer_updates["public_key"] = server.public_key
        if server.preshared_key:
            peer_updates["preshared_key"] = server.preshared_key
        peer = self.peer.model_copy(update=peer_updates) if peer_updates else self.peer

        return self.model_copy(update={"interface": interface, "peer": peer})

    def save_to_file(self, filepath: str) -> None:
        """Сохраняет конфигурацию в файл с расширением .conf."""
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(self.to_config_str())


def _load_config(
    link: str | None, config_data: dict[str, Any] | None
) -> WireGuardConfig:
    """Достаёт конфиг клиента: сначала из данных БД, затем из ссылки Amnesia."""
    if config_data:
        try:
            return WireGuardConfig.model_validate(config_data)
        except ValidationError as error:
            logger.warning(
                "Некорректный config_data сервиса, разбираем ссылку: %s", error
            )

    if not link:
        raise ValueError("У сервиса нет сохранённого конфига")

    return WireGuardConfig.from_link(link)


def _endpoint_override(server: dict[str, Any]) -> tuple[str | None, int | None]:
    """Хост и порт подключения конкретного сервера из БД."""
    host = (server.get("endpoint_host") or "").strip() or None
    port = server.get("endpoint_port") or None

    if host is None and port is None:
        # Совместимость: раньше хост был один на всех в .env.
        host = (WG_CONFIG_ENDPOINT_HOST or "").strip() or None

    return host, port


def client_config_text(
    link: str | None = None,
    *,
    config_data: dict[str, Any] | None = None,
    server: dict[str, Any] | None = None,
) -> str:
    """Текст .conf для выдачи клиенту.

    Конфиг собирается из сохранённых в БД данных сервиса (`config_data`) или,
    для старых записей, из ссылки Amnesia (`link`). Затем накладываются
    параметры сервера (`server`): обфускация, ключи пира и `Endpoint`
    того сервера, на котором выдан сервис.
    """
    config = _load_config(link, config_data)

    if server:
        server_config = server.get("config_data")
        if server_config:
            try:
                parsed = AmneziaServerConfig.model_validate(server_config)
            except ValidationError as error:
                logger.warning("Некорректные данные сервера в БД: %s", error)
            else:
                config = config.apply_server(parsed)

        host, port = _endpoint_override(server)
    else:
        # Старые записи без привязки к серверу — только общий хост из .env
        host, port = _endpoint_override({})

    if host or port:
        config = config.with_endpoint(host, port)

    return config.to_config_str()


def parse_client_config(config: str | None) -> dict[str, Any] | None:
    """Разбирает конфиг клиента из Amnesia API в JSON для хранения в БД."""
    if not config:
        return None

    try:
        return WireGuardConfig.from_link(config).model_dump(
            mode="json", exclude_none=True
        )
    except (ValidationError, ValueError, KeyError, IndexError) as error:
        # Конфиг — вспомогательные данные: сбой разбора не должен ронять выдачу.
        logger.warning("Не удалось разобрать конфиг клиента Amnesia: %s", error)
        return None


def parse_connection_info(link: str | None) -> tuple[str | None, str | None]:
    """Возвращает пару (Address, PublicKey) из ссылки-конфига сервиса.

    `Service` хранит только общую ссылку, поэтому адрес и ключ извлекаются
    из неё. Разбор не должен ломать выдачу списка услуг — при любой ошибке
    возвращаются None.
    """
    if not link:
        return None, None

    try:
        config = WireGuardConfig.from_link(link)
    except (ValueError, KeyError, IndexError):
        # Разбор — вспомогательная операция: битый конфиг не должен ронять
        # выдачу списка услуг.
        return None, None

    address = config.interface.address
    if isinstance(address, list):
        address = ", ".join(address)

    return address, config.peer.public_key
