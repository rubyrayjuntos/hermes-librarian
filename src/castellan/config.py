"""Explicit Castellan configuration.

No Hermes config file, Hermes home, .env file, or os.environ mutation is read here.
The only environment read is an explicit mapping the caller passes to from_environment.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping

from .errors import ConfigError

CREDENTIAL_ENV_VAR = "CASTELLAN_PG_PASSWORD"

# Refused by CONTRIBUTING: the Compose stack and the installed plugin instance.
REFUSED_PORTS = frozenset({5450, 5452})
REFUSED_DATABASES = frozenset({"hermes_memory", "hermes_memory_installed"})


class SecretStr:
    """Holds a credential. Every text and serialization path is redacted."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not isinstance(value, str):
            raise TypeError("SecretStr requires str")
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "SecretStr('***')"

    __str__ = __repr__

    def __format__(self, spec: str) -> str:
        return "***"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SecretStr):
            return NotImplemented
        return self._value == other._value

    def __hash__(self) -> int:
        return hash(("SecretStr", self._value))

    def __reduce__(self) -> Any:
        raise TypeError("SecretStr cannot be serialized")


@dataclass(frozen=True)
class CastellanConfig:
    password: SecretStr = field(repr=False, compare=False)
    host: str = "127.0.0.1"
    port: int = 5432
    user: str = "hermes"
    database: str = "hermes_test"
    application_name: str = "castellan-core"
    graph: str = "hermes_knowledge"
    embed_model: str = "nomic-embed-text"
    embed_dim: int = 768
    # Embedding endpoint/cache (connection config, not retrieval tuning).
    # Empty embed_url means in-process embeddings, which require an explicit
    # embed_cache_dir: core never guesses a host home or temp directory.
    # With neither configured, embedding-dependent operations degrade
    # honestly (remember commits unindexed; prefetch reports error).
    embed_url: str = ""
    embed_cache_dir: str = ""
    embed_key: SecretStr = field(
        default_factory=lambda: SecretStr("ollama"), repr=False, compare=False)
    hnsw_ef_search: int = 100
    open_timeout_s: float = 10.0
    close_timeout_s: float = 5.0

    def __post_init__(self) -> None:
        if not isinstance(self.password, SecretStr):
            raise ConfigError("password must be a SecretStr")
        if not self.password.reveal():
            raise ConfigError("the database password is empty")
        for name in ("host", "user", "database", "application_name", "graph", "embed_model"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(f"{name} must be a nonblank string")
        if not isinstance(self.port, int) or not (1 <= self.port <= 65535):
            raise ConfigError("port must be an integer from 1 to 65535")
        if self.port in REFUSED_PORTS:
            raise ConfigError("this port belongs to the Compose or installed instance and is refused")
        if self.database in REFUSED_DATABASES:
            raise ConfigError("this database belongs to the installed instance and is refused")
        if len(self.application_name) > 63 or not self.application_name.isascii():
            raise ConfigError("application_name must be ASCII and at most 63 characters")
        if not isinstance(self.embed_dim, int) or self.embed_dim <= 0:
            raise ConfigError("embed_dim must be a positive integer")
        for name in ("embed_url", "embed_cache_dir"):
            if not isinstance(getattr(self, name), str):
                raise ConfigError(f"{name} must be a string")
        if not isinstance(self.embed_key, SecretStr):
            raise ConfigError("embed_key must be a SecretStr")
        if not isinstance(self.hnsw_ef_search, int) or self.hnsw_ef_search <= 0:
            raise ConfigError("hnsw_ef_search must be a positive integer")
        for name in ("open_timeout_s", "close_timeout_s"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ConfigError(f"{name} must be a positive finite number")

    @classmethod
    def from_environment(
        cls,
        environ: Mapping[str, str],
        *,
        env_var: str = CREDENTIAL_ENV_VAR,
        host: str = "127.0.0.1",
        port: int = 5432,
        user: str = "hermes",
        database: str = "hermes_test",
        **options: Any,
    ) -> "CastellanConfig":
        """Resolve only the credential from an explicit mapping. Never mutates the mapping."""
        value = environ.get(env_var)
        if not value:
            raise ConfigError(f"{env_var} is not set or is empty")
        return cls(
            password=SecretStr(value),
            host=host,
            port=port,
            user=user,
            database=database,
            **options,
        )
