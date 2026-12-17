"""Model-based properties for Castellan's embedded authority policy (HM-00C)."""
from __future__ import annotations

import dataclasses
import secrets

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from castellan.authority import AccessDenied, AccessRevoked, AuthorityPolicy, Subject
from castellan.errors import InvalidRequest

OWNERS = st.sampled_from(["owner-a", "owner-b"])
SCOPES = st.sampled_from(["notes", "projects"])
OPS = st.lists(
    st.one_of(
        st.tuples(st.just("grant"), OWNERS, SCOPES),
        st.tuples(st.just("revoke"), st.integers(min_value=0, max_value=50)),
        st.tuples(st.just("authorize"), OWNERS, SCOPES),
    ),
    max_size=40,
)


@settings(max_examples=300, deadline=None)
@given(OPS)
def test_authorize_matches_grant_model(sequence) -> None:
    policy = AuthorityPolicy()
    caller = policy.issue_subject("app-one")
    model: list[dict] = []
    for op in sequence:
        before = policy.revision
        if op[0] == "grant":
            _, owner, scope = op
            gid = policy.grant(caller, owner=owner, scope=scope, actions=frozenset({"open"}))
            model.append({"id": gid, "owner": owner, "scope": scope, "active": True})
            assert policy.revision == before + 1
        elif op[0] == "revoke":
            if not model:
                continue
            g = model[op[1] % len(model)]
            policy.revoke(g["id"])
            if g["active"]:
                assert policy.revision == before + 1
                g["active"] = False
            else:
                assert policy.revision == before
        else:
            _, owner, scope = op
            expected = any(g["active"] and g["owner"] == owner and g["scope"] == scope for g in model)
            if expected:
                ctx = policy.authorize(caller, owner=owner, scope=scope, action="open")
                assert (ctx.owner, ctx.scope) == (owner, scope)
            else:
                with pytest.raises(AccessDenied):
                    policy.authorize(caller, owner=owner, scope=scope, action="open")
            assert policy.revision == before


@settings(max_examples=200, deadline=None)
@given(OWNERS, SCOPES, st.lists(st.booleans(), min_size=1, max_size=5))
def test_context_stays_valid_only_while_its_grant_is_active(owner, scope, revoke_flags) -> None:
    policy = AuthorityPolicy()
    caller = policy.issue_subject("app-one")
    gid = policy.grant(caller, owner=owner, scope=scope, actions=frozenset({"open"}))
    ctx = policy.authorize(caller, owner=owner, scope=scope, action="open")
    revoked = False
    for flag in revoke_flags:
        if flag and not revoked:
            policy.revoke(gid)
            revoked = True
        if revoked:
            with pytest.raises(AccessRevoked):
                policy.reauthorize(ctx, caller)
        else:
            assert policy.reauthorize(ctx, caller) == policy.revision


@settings(max_examples=200, deadline=None)
@given(st.binary(min_size=32, max_size=32), st.text(min_size=1, max_size=20))
def test_forged_subject_never_authorizes(token: bytes, subject_id: str) -> None:
    policy = AuthorityPolicy()
    owner_caller = policy.issue_subject("real-app")
    policy.grant(owner_caller, owner="owner-a", scope="notes", actions=frozenset({"open"}))
    forged = object.__new__(Subject)
    object.__setattr__(forged, "subject_id", subject_id)
    object.__setattr__(forged, "_token", token)
    with pytest.raises(AccessDenied):
        policy.authorize(forged, owner="owner-a", scope="notes", action="open")


@settings(max_examples=100, deadline=None)
@given(st.text(alphabet=" \t\r\n", min_size=0, max_size=6))
def test_blank_identifiers_are_rejected_at_grant(blank: str) -> None:
    policy = AuthorityPolicy()
    caller = policy.issue_subject("app-one")
    with pytest.raises(InvalidRequest):
        policy.grant(caller, owner=blank, scope="notes", actions=frozenset({"open"}))
    with pytest.raises(InvalidRequest):
        policy.grant(caller, owner="owner-a", scope=blank, actions=frozenset({"open"}))


def test_access_context_is_immutable() -> None:
    policy = AuthorityPolicy()
    caller = policy.issue_subject("app-one")
    policy.grant(caller, owner="owner-a", scope="notes", actions=frozenset({"open"}))
    ctx = policy.authorize(caller, owner="owner-a", scope="notes", action="open")
    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.owner = "owner-b"  # type: ignore[misc]


def test_subject_cannot_be_constructed_outside_policy() -> None:
    with pytest.raises(TypeError):
        Subject("app-one", secrets.token_bytes(32))  # type: ignore[call-arg]
