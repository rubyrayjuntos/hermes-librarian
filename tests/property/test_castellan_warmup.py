"""CAP-010 resolved warm-up settings and authorization invariants."""
from __future__ import annotations

import string

import pytest
from hypothesis import given
from hypothesis import strategies as st

from castellan.authority import AccessDenied, AuthorityPolicy
from castellan.config import SecretStr
from castellan.warmup import DB_INIT_TIMEOUT_S, EMBED_WARMUP_JOIN_S, _WarmupSettings
from hermes_librarian.config import HermesLibrarianConfig
from hermes_librarian.provider import EMBED_WARMUP_JOIN_S as LEGACY_JOIN_S


def test_existing_defaults_retained():
    settings = _WarmupSettings(cache_dir="explicit-model-cache")
    legacy = HermesLibrarianConfig()
    assert settings.vector_k == legacy.vector_k == 12
    assert settings.embed_url == legacy.embed_url == ""
    assert EMBED_WARMUP_JOIN_S == LEGACY_JOIN_S == 15
    assert DB_INIT_TIMEOUT_S == 8


@given(st.integers(min_value=0, max_value=500),
       st.text(alphabet=string.ascii_letters + string.digits, min_size=20, max_size=40))
def test_resolved_options_not_changed_or_rendered(k, secret):
    settings = _WarmupSettings(cache_dir="explicit-model-cache", vector_k=k,
                              embed_key=SecretStr(secret))
    assert settings.vector_k == k
    assert settings.embed_key.reveal() == secret
    assert secret not in repr(settings)


@given(st.text(alphabet=string.ascii_letters, min_size=1, max_size=30))
def test_owner_cannot_be_rebound(owner):
    policy = AuthorityPolicy()
    caller = policy.issue_subject("warmup")
    policy.grant(caller, owner=owner, scope="notes", actions=["open"])
    with pytest.raises(AccessDenied):
        policy.authorize(caller, principal="probe", owner=owner + "-different",
                         scope="notes", action="open")
