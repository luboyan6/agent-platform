"""Strict startup configuration; secrets are loaded only from private files."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import stat
import tomllib
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator, model_validator


class ConfigError(ValueError):
    """Operator-safe error without configuration values or underlying exceptions."""


def _normalize_origin(value: str) -> str:
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        raise ValueError("invalid origin") from None
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or "?" in value
        or "#" in value
        or any(c.isspace() or ord(c) < 32 for c in value)
        or "\\" in value
    ):
        raise ValueError("invalid origin")
    return value.rstrip("/")


ApiOrigin = Annotated[str, AfterValidator(_normalize_origin)]


class ServiceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    api_origin: ApiOrigin
    discovery_token_file: str = Field(repr=False)
    query_token_file: str = Field(repr=False)
    operator: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[0-9]+$", repr=False)
    host: str = "127.0.0.1"
    port: int = Field(default=8766, ge=1, le=65535)
    allow_remote_bind: bool = False
    business_queries_enabled: bool = False
    page_size_default: int = Field(default=1, ge=1, le=10)
    page_size_max: int = Field(default=2, ge=1, le=10)
    global_concurrency: int = Field(default=4, ge=1, le=16)
    connect_timeout_seconds: float = Field(default=5.0, gt=0, le=30, allow_inf_nan=False)
    request_timeout_seconds: float = Field(default=30.0, gt=0, le=120, allow_inf_nan=False)
    tool_timeout_seconds: float = Field(default=45.0, gt=0, le=180, allow_inf_nan=False)
    max_response_bytes: int = Field(default=524288, ge=1024, le=2097152)
    tcp_max_segment_size: int | None = Field(default=None, ge=536, le=1460)

    @model_validator(mode="after")
    def validate_limits(self) -> ServiceConfig:
        if self.tcp_max_segment_size is not None:
            ipaddress.ip_address(urlsplit(self.api_origin).hostname)
            if not hasattr(socket, "TCP_MAXSEG"):
                raise ValueError("TCP_MAXSEG is unavailable on this platform")
        try:
            loopback = ipaddress.ip_address(self.host).is_loopback
        except ValueError:
            raise ValueError("host must be an explicit IP address") from None
        if not loopback and not self.allow_remote_bind:
            raise ValueError("remote bind requires explicit acknowledgement")
        if (
            self.page_size_default > min(self.page_size_max, 2)
            or self.connect_timeout_seconds > self.request_timeout_seconds
            or self.request_timeout_seconds > self.tool_timeout_seconds
        ):
            raise ValueError("inconsistent limits")
        return self


class AppCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    corpid: SecretStr = Field(repr=False)
    app_key: SecretStr = Field(repr=False)
    app_secret: SecretStr = Field(repr=False)

    @field_validator("corpid", "app_key", "app_secret")
    @classmethod
    def validate_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not raw or len(raw) > 4096 or raw != raw.strip() or any(ord(c) < 32 for c in raw):
            raise ValueError("invalid application credential")
        return value


class ServiceSettings(ServiceConfig):
    discovery_token: SecretStr = Field(repr=False)
    query_token: SecretStr = Field(repr=False)
    app_credentials: AppCredentials | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def validate_business_setup(self) -> ServiceSettings:
        if self.business_queries_enabled and (self.app_credentials is None or self.operator is None):
            raise ValueError("business queries require application credentials and an operator")
        return self


def read_private_file(path: Path, *, max_bytes: int) -> bytes:
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)), "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
                raise ConfigError("credential file must be regular and private (0600)")
            content = handle.read(max_bytes + 1)
    except ConfigError:
        raise
    except (OSError, ValueError):
        raise ConfigError("private file cannot be read") from None
    if len(content) > max_bytes:
        raise ConfigError("private file exceeds size limit")
    return content


def read_token_file(path_string: str) -> SecretStr:
    path = Path(path_string)
    if not path.is_absolute():
        raise ConfigError("credential file must use an absolute path")
    try:
        raw = read_private_file(path, max_bytes=4098).decode("utf-8")
    except UnicodeError:
        raise ConfigError("credential file cannot be read as UTF-8") from None
    token = raw.removesuffix("\n").removesuffix("\r")
    if not re.fullmatch(r"[\x21-\x7e]{16,4096}", token):
        raise ConfigError("credential file must contain one 16-4096 character ASCII token")
    return SecretStr(token)


def load_settings(path: Path, *, app_credentials_file: str | None = None) -> ServiceSettings:
    try:
        with path.open("rb") as handle:
            content = handle.read(131073)
        if len(content) > 131072:
            raise ConfigError("configuration exceeds size limit")
        config = ServiceConfig.model_validate(tomllib.loads(content.decode("utf-8")))
    except (OSError, ValueError, UnicodeError):
        raise ConfigError("configuration cannot be read or contains invalid fields") from None
    credentials = None
    if app_credentials_file is not None:
        credential_path = Path(app_credentials_file)
        try:
            raw = read_private_file(credential_path, max_bytes=16384)
            credentials = AppCredentials.model_validate(json.loads(raw, object_pairs_hook=_unique_credentials))
        except (ValueError, UnicodeError, RecursionError):
            raise ConfigError("invalid application credential file") from None
    discovery = read_token_file(config.discovery_token_file)
    query = read_token_file(config.query_token_file)
    if discovery.get_secret_value() == query.get_secret_value():
        raise ConfigError("discovery and query credentials must differ")
    values = config.model_dump()
    try:
        return ServiceSettings(**values, query_token=query, discovery_token=discovery, app_credentials=credentials)
    except ValidationError:
        raise ConfigError("invalid loaded configuration") from None


def _unique_credentials(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate credential key")
        result[key] = value
    return result
