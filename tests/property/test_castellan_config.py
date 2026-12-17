"""Castellan configuration: explicit, no implicit Hermes sources, credentials never rendered."""
from __future__ import annotations

import string

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from castellan.config import CastellanConfig, SecretStr
from castellan.errors import ConfigError

PASSWORD = st.text(alphabet=string.ascii_letters + string.digits + "!#%", min_size=16, max_size=64)


@settings(max_examples=200, deadline=None)
@given(PASSWORD)
def test_password_never_rendered(password: str) -> None:
    env = {"CASTELLAN_PG_PASSWORD": password}
    cfg = CastellanConfig.from_environment(env, database="hermes_test")
    rendered = [repr(cfg), str(cfg), f"{cfg}", repr(cfg.password), str(cfg.password), f"{cfg.password}"]
    for text in rendered:
        assert password not in text
    assert cfg.password.reveal() == password


def test_from_environment_does_not_mutate_mapping_or_os_environ(monkeypatch) -> None:
    import os

    monkeypatch.setenv("CASTELLAN_PG_PASSWORD", "from-os-environ-should-not-be-read-0123")
    env = {"CASTELLAN_PG_PASSWORD": "explicit-mapping-value-0123456789"}
    before_env = dict(env)
    os_before = dict(os.environ)
    cfg = CastellanConfig.from_environment(env, database="hermes_test")
    assert env == before_env
    assert dict(os.environ) == os_before
    assert cfg.password.reveal() == "explicit-mapping-value-0123456789"


def test_missing_password_names_variable_not_value() -> None:
    with pytest.raises(ConfigError) as excinfo:
        CastellanConfig.from_environment({}, database="hermes_test")
    assert "CASTELLAN_PG_PASSWORD" in str(excinfo.value)


def test_empty_password_is_refused() -> None:
    with pytest.raises(ConfigError):
        CastellanConfig.from_environment({"CASTELLAN_PG_PASSWORD": ""}, database="hermes_test")


@pytest.mark.parametrize("port", [5450, 5452])
def test_installed_and_compose_ports_are_refused(port: int) -> None:
    with pytest.raises(ConfigError):
        CastellanConfig.from_environment({"CASTELLAN_PG_PASSWORD": "x" * 20}, port=port, database="hermes_test")


@pytest.mark.parametrize("database", ["hermes_memory", "hermes_memory_installed"])
def test_installed_databases_are_refused(database: str) -> None:
    with pytest.raises(ConfigError):
        CastellanConfig.from_environment({"CASTELLAN_PG_PASSWORD": "x" * 20}, database=database)


def test_secret_is_not_pickled() -> None:
    import pickle

    with pytest.raises(TypeError):
        pickle.dumps(SecretStr("x" * 20))


def test_hermes_password_variable_is_not_consulted() -> None:
    with pytest.raises(ConfigError):
        CastellanConfig.from_environment({"HERMES_PG_PASSWORD": "hermes-only-value-0123456789"}, database="hermes_test")
