"""Embedded authority: a trusted, in-memory policy with explicit grants and a revision.

The host process creates the policy and issues Subject credentials. Caller strings
(principal labels, owners, scopes, subject ids) carry no authority by themselves.
Every protected check re-reads current grant state, so revocation applies to the next
check without closing the handle. Cleanup never consults the policy.

Limit: an embedded caller shares the host trust boundary. In-process objects can be
copied; this policy does not defend against privileged host code.
"""
from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from typing import Iterable

from .errors import AccessDenied, AccessRevoked, InvalidRequest

_ISSUER = object()  # module-private: only AuthorityPolicy.issue_subject can pass this


class Subject:
    """An authenticated caller. Holds a policy-issued secret; cannot be built by callers."""

    __slots__ = ("subject_id", "_token")

    def __init__(self, subject_id: str, token: bytes, issuer: object) -> None:
        if issuer is not _ISSUER:
            raise TypeError("Subject is issued by AuthorityPolicy.issue_subject")
        self.subject_id = subject_id
        self._token = token

    def __repr__(self) -> str:
        return f"Subject(subject_id={self.subject_id!r})"


@dataclass(frozen=True)
class AccessContext:
    """Immutable authorization result bound to one handle at open."""

    subject_id: str
    principal: str
    owner: str
    scope: str
    action: str
    grant_id: str
    policy_id: str
    revision_at_open: int
    version: str = ""


@dataclass
class _Grant:
    grant_id: str
    subject_id: str
    owner: str
    scope: str
    actions: frozenset[str]
    revoked: bool = False


def _nonblank(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidRequest(f"{name} must be a nonblank string")
    return value


class AuthorityPolicy:
    """Trusted in-memory grant table. Create one per host process."""

    def __init__(self) -> None:
        self._policy_id = secrets.token_hex(16)
        self._revision = 0
        self._tokens: dict[bytes, str] = {}
        self._grants: dict[str, _Grant] = {}

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def policy_id(self) -> str:
        return self._policy_id

    def issue_subject(self, subject_id: str) -> Subject:
        """Trusted host call: mint a credential for an authenticated caller."""
        _nonblank("subject_id", subject_id)
        token = secrets.token_bytes(32)
        self._tokens[token] = subject_id
        return Subject(subject_id, token, _ISSUER)

    def _verified_subject_id(self, subject: object) -> str:
        if not isinstance(subject, Subject):
            raise AccessDenied()
        bound = self._tokens.get(subject._token)
        if bound is None or bound != subject.subject_id:
            raise AccessDenied()
        return bound

    def grant(
        self,
        subject: Subject,
        *,
        owner: str,
        scope: str,
        actions: Iterable[str],
    ) -> str:
        """Trusted host call: allow a verified subject to act on one owner and scope."""
        subject_id = self._verified_subject_id(subject)
        _nonblank("owner", owner)
        _nonblank("scope", scope)
        action_set = frozenset(_nonblank("action", a) for a in actions)
        if not action_set:
            raise InvalidRequest("a grant needs at least one action")
        grant_id = uuid.uuid4().hex
        self._grants[grant_id] = _Grant(grant_id, subject_id, owner, scope, action_set)
        self._revision += 1
        return grant_id

    def revoke(self, grant_id: str) -> bool:
        """Trusted host call. Returns False (no revision change) for unknown or already revoked grants."""
        grant = self._grants.get(grant_id)
        if grant is None or grant.revoked:
            return False
        grant.revoked = True
        self._revision += 1
        return True

    def authorize(
        self,
        subject: Subject,
        *,
        owner: str,
        scope: str,
        action: str,
        principal: str = "",
    ) -> AccessContext:
        """Evaluate current authority. Returns an immutable context or raises AccessDenied."""
        subject_id = self._verified_subject_id(subject)
        _nonblank("owner", owner)
        _nonblank("scope", scope)
        _nonblank("action", action)
        for grant in self._grants.values():
            if (
                not grant.revoked
                and grant.subject_id == subject_id
                and grant.owner == owner
                and grant.scope == scope
                and action in grant.actions
            ):
                return AccessContext(
                    subject_id=subject_id,
                    principal=principal,
                    owner=owner,
                    scope=scope,
                    action=action,
                    grant_id=grant.grant_id,
                    policy_id=self._policy_id,
                    revision_at_open=self._revision,
                )
        raise AccessDenied()

    def reauthorize(self, context: AccessContext, caller: Subject) -> int:
        """Re-check a bound context against current state. Returns the current revision."""
        if context.policy_id != self._policy_id:
            raise AccessDenied()
        subject_id = self._verified_subject_id(caller)
        if subject_id != context.subject_id:
            raise AccessDenied()
        grant = self._grants.get(context.grant_id)
        if grant is None:
            raise AccessDenied()
        if grant.revoked:
            raise AccessRevoked()
        return self._revision
