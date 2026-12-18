"""Confirmation explicite des futures opérations modifiant des données.

Ce service ne crée aucun outil, n'exécute aucune écriture et ne modifie aucun
workflow. Il prépare une intention pour le backend, puis exige une confirmation
explicite de l'utilisateur authentifié avant qu'une future opération sensible
puisse être lancée.

Règles fortes :

* le principal est fourni exclusivement par le backend (``AgentPrincipal``) et
  revérifié à chaque étape ; la décision de Gemma ne peut ni confirmer, ni
  fabriquer un nonce, ni fournir une identité ;
* DENY par défaut : l'action doit être explicitement autorisée dans la liste
  blanche de la Phase 4.2, lors de la préparation **et** de la confirmation ;
* le nonce est généré par ``secrets``, n'est jamais journalisé ni conservé en
  clair : seul son hash sert de clé de registre ;
* la confirmation est liée à ``user_id`` + action + arguments exacts
  (normalisés) : toute différence est refusée ;
* un nonce ne peut être accepté qu'une seule fois ; le grant délivré contient
  une clé d'idempotence utilisable avec la garde de la Phase 4.3 ;
* aucun argument brut, résumé, nonce, identifiant utilisateur ou clé n'est
  écrit dans les journaux.

Limites importantes : l'état est **en mémoire, propre au processus**. Il est
perdu au redémarrage, n'est pas partagé entre plusieurs workers et n'est pas
persistant. Ce mécanisme n'est donc **pas une solution de production** : avant
la première écriture réelle, il faudra persister les confirmations avec une
contrainte d'unicité sur le nonce consommé et sur la clé d'idempotence.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from app.schemas.agent_security import AgentPrincipal
from app.schemas.tool_calling import ToolExecutionContext
from app.services.agent_idempotency import compute_fingerprint
from app.services.agent_permission_policy import AgentPermissionPolicy, agent_permission_policy

logger = logging.getLogger(__name__)


class ConfirmationState(str, Enum):
    """État interne d'une demande de confirmation."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class ConfirmationResultStatus(str, Enum):
    """Résultat structuré exposé au backend appelant."""

    PREPARED = "PREPARED"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    DENIED = "DENIED"


CONFIRMATION_MISSING = "CONFIRMATION_MISSING"
CONFIRMATION_INVALID_NONCE = "CONFIRMATION_INVALID_NONCE"
CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
CONFIRMATION_ALREADY_USED = "CONFIRMATION_ALREADY_USED"
CONFIRMATION_CANCELLED = "CONFIRMATION_CANCELLED"
CONFIRMATION_BINDING_MISMATCH = "CONFIRMATION_BINDING_MISMATCH"
CONFIRMATION_PERMISSION_DENIED = "CONFIRMATION_PERMISSION_DENIED"
CONFIRMATION_ACTION_INVALID = "CONFIRMATION_ACTION_INVALID"
CONFIRMATION_ARGUMENTS_INVALID = "CONFIRMATION_ARGUMENTS_INVALID"
CONFIRMATION_DISPLAY_INVALID = "CONFIRMATION_DISPLAY_INVALID"
CONFIRMATION_TTL_INVALID = "CONFIRMATION_TTL_INVALID"

CONFIRMATION_REASON_CODES = frozenset(
    {
        CONFIRMATION_MISSING,
        CONFIRMATION_INVALID_NONCE,
        CONFIRMATION_EXPIRED,
        CONFIRMATION_ALREADY_USED,
        CONFIRMATION_CANCELLED,
        CONFIRMATION_BINDING_MISMATCH,
        CONFIRMATION_PERMISSION_DENIED,
        CONFIRMATION_ACTION_INVALID,
        CONFIRMATION_ARGUMENTS_INVALID,
        CONFIRMATION_DISPLAY_INVALID,
        CONFIRMATION_TTL_INVALID,
    }
)

_ACTION_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_DISPLAY_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_MAX_NONCE_CHARS = 256
_MAX_SUMMARY_CHARS = 300
_MAX_DISPLAY_VALUE_CHARS = 200
_MAX_DISPLAY_ITEMS = 20
_MAX_RECORDS = 4096
DEFAULT_CONFIRMATION_TTL_SECONDS = 300.0


@dataclass(frozen=True, slots=True)
class ConfirmationRequest:
    """Ce que le backend peut présenter à l'utilisateur authentifié.

    ``parameters`` contient uniquement les valeurs affichables fournies
    explicitement par le backend ; les arguments exacts servant à la liaison
    ne sont jamais exposés ici.
    """

    nonce: str
    action: str
    summary: str
    parameters: dict[str, str]
    expires_at: float


@dataclass(frozen=True, slots=True)
class ConfirmationGrant:
    """Preuve backend d'une confirmation acceptée, à usage de préparation.

    ``idempotency_key`` est fournie au garde de la Phase 4.3 par le backend,
    jamais par le modèle. Le nonce n'est pas inclus dans ce grant.
    """

    confirmation_id: str
    action: str
    arguments_fingerprint: str
    user_id: UUID
    idempotency_key: str
    confirmed_at: float


@dataclass(frozen=True, slots=True)
class ConfirmationResult:
    """Résultat structuré de prepare/confirm/cancel/verify_grant."""

    status: ConfirmationResultStatus
    reason_code: str | None = None
    request: ConfirmationRequest | None = None
    grant: ConfirmationGrant | None = None

    @property
    def allowed(self) -> bool:
        return self.status is not ConfirmationResultStatus.DENIED


@dataclass(slots=True)
class _ConfirmationRecord:
    confirmation_id: str
    user_id: UUID
    action: str
    fingerprint: str
    state: ConfirmationState
    created_at: float
    expires_at: float
    idempotency_key: str | None = None
    decided_at: float | None = None


def _safe_log_action(action: Any) -> str:
    if isinstance(action, str) and _ACTION_PATTERN.fullmatch(action):
        return action
    return "unknown"


def _hash_nonce(nonce: str) -> str:
    """Clé de registre non réversible : le nonce brut n'est jamais conservé."""
    return hashlib.sha256(nonce.encode("utf-8")).hexdigest()


def _clean_summary(summary: Any) -> str | None:
    if not isinstance(summary, str):
        return None
    cleaned = " ".join(summary.split())
    if not cleaned or len(cleaned) > _MAX_SUMMARY_CHARS:
        return None
    return cleaned


def _clean_display_arguments(display_arguments: Any) -> dict[str, str] | None:
    """N'autorise que des valeurs scalaires courtes, choisies par le backend."""
    if display_arguments is None:
        return {}
    if not isinstance(display_arguments, dict) or len(display_arguments) > _MAX_DISPLAY_ITEMS:
        return None
    cleaned: dict[str, str] = {}
    for key, value in display_arguments.items():
        if not isinstance(key, str) or not _DISPLAY_KEY_PATTERN.fullmatch(key):
            return None
        if not isinstance(value, (str, int, float, bool)):
            return None
        text = str(value)
        if len(text) > _MAX_DISPLAY_VALUE_CHARS:
            return None
        cleaned[key] = text
    return cleaned


class ActionConfirmationService:
    """Prépare, accepte, annule et vérifie les confirmations explicites."""

    def __init__(
        self,
        permission_policy: AgentPermissionPolicy | None = None,
        clock: Callable[[], float] = time.time,
        ttl_seconds: float = DEFAULT_CONFIRMATION_TTL_SECONDS,
    ) -> None:
        self.permission_policy = permission_policy or agent_permission_policy
        self._clock = clock
        self._ttl_seconds = float(ttl_seconds)
        if not math.isfinite(self._ttl_seconds) or self._ttl_seconds <= 0:
            raise ValueError("ttl_seconds doit être fini et positif.")
        self._records: dict[str, _ConfirmationRecord] = {}
        self._lock = threading.RLock()

    def _deny(
        self,
        reason_code: str,
        status: ConfirmationResultStatus = ConfirmationResultStatus.DENIED,
        *,
        action: Any = None,
    ) -> ConfirmationResult:
        logger.warning(
            "action_confirmation_denied action=%s result=%s reason=%s",
            _safe_log_action(action),
            status.value,
            reason_code,
        )
        return ConfirmationResult(status=ConfirmationResultStatus.DENIED, reason_code=reason_code)

    def _principal_reason(self, principal: Any) -> str | None:
        return self.permission_policy.check_principal(principal)

    def _authorize(self, action: str, principal: AgentPrincipal, db: Any) -> str | None:
        """Renvoie un code de refus si l'action n'est pas autorisée."""
        context = ToolExecutionContext(db=db, principal=principal)
        check = self.permission_policy.authorize(action, context, require_principal=True)
        if check.allowed:
            return None
        return check.reason_code or CONFIRMATION_PERMISSION_DENIED

    def prepare(
        self,
        action: Any,
        principal: Any,
        arguments: dict[str, Any] | None,
        *,
        summary: Any,
        display_arguments: dict[str, Any] | None = None,
        ttl_seconds: float | None = None,
        db: Any = None,
    ) -> ConfirmationResult:
        """Prépare une demande. Aucune écriture n'est effectuée ici."""
        if not isinstance(action, str) or not _ACTION_PATTERN.fullmatch(action):
            return self._deny(CONFIRMATION_ACTION_INVALID, action=action)
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return self._deny(CONFIRMATION_ARGUMENTS_INVALID, action=action)
        if self._principal_reason(principal) is not None:
            return self._deny(
                self._principal_reason(principal) or CONFIRMATION_PERMISSION_DENIED,
                action=action,
            )
        permission_reason = self._authorize(action, principal, db)
        if permission_reason is not None:
            return self._deny(permission_reason, action=action)

        clean_summary = _clean_summary(summary)
        if clean_summary is None:
            return self._deny(CONFIRMATION_DISPLAY_INVALID, action=action)
        parameters = _clean_display_arguments(display_arguments)
        if parameters is None:
            return self._deny(CONFIRMATION_DISPLAY_INVALID, action=action)

        ttl = self._ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        if not math.isfinite(ttl) or ttl <= 0:
            return self._deny(CONFIRMATION_TTL_INVALID, action=action)

        nonce = secrets.token_urlsafe(32)
        nonce_hash = _hash_nonce(nonce)
        fingerprint = compute_fingerprint(principal.user_id, action, arguments)
        now = self._clock()
        request = ConfirmationRequest(
            nonce=nonce,
            action=action,
            summary=clean_summary,
            parameters=parameters,
            expires_at=now + ttl,
        )

        with self._lock:
            self._purge_expired_locked(now)
            self._evict_if_needed_locked()
            self._records[nonce_hash] = _ConfirmationRecord(
                confirmation_id=uuid4().hex,
                user_id=principal.user_id,
                action=action,
                fingerprint=fingerprint,
                state=ConfirmationState.PENDING,
                created_at=now,
                expires_at=request.expires_at,
            )

        logger.info("action_confirmation_prepared action=%s result=PREPARED", action)
        return ConfirmationResult(
            status=ConfirmationResultStatus.PREPARED, request=request
        )

    def confirm(
        self,
        nonce: Any,
        principal: Any,
        action: Any,
        arguments: dict[str, Any] | None = None,
        *,
        db: Any = None,
    ) -> ConfirmationResult:
        """Accepte une confirmation explicite et délivre un grant à usage unique."""
        if nonce is None or nonce == "":
            return self._deny(CONFIRMATION_MISSING, action=action)
        principal_reason = self._principal_reason(principal)
        if principal_reason is not None:
            return self._deny(
                principal_reason or CONFIRMATION_PERMISSION_DENIED, action=action
            )
        if not isinstance(nonce, str) or len(nonce) > _MAX_NONCE_CHARS:
            return self._deny(CONFIRMATION_INVALID_NONCE, action=action)
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return self._deny(CONFIRMATION_ARGUMENTS_INVALID, action=action)

        nonce_hash = _hash_nonce(nonce)
        now = self._clock()

        with self._lock:
            record = self._records.get(nonce_hash)
            if record is None or record.user_id != principal.user_id:
                # Même refus pour un nonce inconnu et pour un nonce d'autrui :
                # aucun oracle d'existence n'est exposé.
                return self._deny(CONFIRMATION_INVALID_NONCE, action=action)

            fingerprint = compute_fingerprint(principal.user_id, action, arguments)
            if record.fingerprint != fingerprint:
                return self._deny(CONFIRMATION_BINDING_MISMATCH, action=action)

            permission_reason = self._authorize(record.action, principal, db)
            if permission_reason is not None:
                return self._deny(permission_reason, action=action)

            if record.state is ConfirmationState.CANCELLED:
                return self._deny(CONFIRMATION_CANCELLED, action=action)
            if record.state is ConfirmationState.CONFIRMED:
                return self._deny(CONFIRMATION_ALREADY_USED, action=action)
            if now >= record.expires_at:
                record.state = ConfirmationState.EXPIRED
                record.decided_at = now
                return self._deny(CONFIRMATION_EXPIRED, action=action)
            if record.state is ConfirmationState.EXPIRED:
                return self._deny(CONFIRMATION_EXPIRED, action=action)

            record.state = ConfirmationState.CONFIRMED
            record.decided_at = now
            record.idempotency_key = "cfm-" + secrets.token_hex(16)
            grant = ConfirmationGrant(
                confirmation_id=record.confirmation_id,
                action=record.action,
                arguments_fingerprint=record.fingerprint,
                user_id=record.user_id,
                idempotency_key=record.idempotency_key,
                confirmed_at=now,
            )

        logger.info("action_confirmation_confirmed action=%s result=CONFIRMED", action)
        return ConfirmationResult(
            status=ConfirmationResultStatus.CONFIRMED, grant=grant
        )

    def cancel(self, nonce: Any, principal: Any) -> ConfirmationResult:
        """Annule une demande en attente, sans toucher aux autres utilisateurs."""
        if nonce is None or nonce == "":
            return self._deny(CONFIRMATION_MISSING)
        principal_reason = self._principal_reason(principal)
        if principal_reason is not None:
            return self._deny(principal_reason or CONFIRMATION_PERMISSION_DENIED)
        if not isinstance(nonce, str) or len(nonce) > _MAX_NONCE_CHARS:
            return self._deny(CONFIRMATION_INVALID_NONCE)

        nonce_hash = _hash_nonce(nonce)
        with self._lock:
            record = self._records.get(nonce_hash)
            if record is None or record.user_id != principal.user_id:
                return self._deny(CONFIRMATION_INVALID_NONCE)
            if record.state is ConfirmationState.CONFIRMED:
                return self._deny(CONFIRMATION_ALREADY_USED, action=record.action)
            if record.state is ConfirmationState.CANCELLED:
                return self._deny(CONFIRMATION_CANCELLED, action=record.action)
            if self._clock() >= record.expires_at:
                record.state = ConfirmationState.EXPIRED
                return self._deny(CONFIRMATION_EXPIRED, action=record.action)
            record.state = ConfirmationState.CANCELLED
            record.decided_at = self._clock()

        logger.info(
            "action_confirmation_cancelled action=%s result=CANCELLED",
            _safe_log_action(record.action),
        )
        return ConfirmationResult(status=ConfirmationResultStatus.CANCELLED)

    def verify_grant(
        self,
        grant: Any,
        principal: Any,
        action: Any,
        arguments: dict[str, Any] | None = None,
        *,
        db: Any = None,
    ) -> ConfirmationResult:
        """Revérifie un grant avant une future exécution backend.

        Toute différence d'utilisateur, d'action ou d'arguments, toute
        révocation de permission et toute expiration sont refusées. Le grant
        n'est pas une autorisation autonome : la politique de la Phase 4.2
        reste l'autorité.
        """
        if grant is None or not isinstance(grant, ConfirmationGrant):
            return self._deny(CONFIRMATION_MISSING, action=action)
        principal_reason = self._principal_reason(principal)
        if principal_reason is not None:
            return self._deny(
                principal_reason or CONFIRMATION_PERMISSION_DENIED, action=action
            )
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return self._deny(CONFIRMATION_ARGUMENTS_INVALID, action=action)

        with self._lock:
            matching = [
                record
                for record in self._records.values()
                if record.confirmation_id == grant.confirmation_id
            ]
            if len(matching) != 1:
                return self._deny(CONFIRMATION_INVALID_NONCE, action=action)
            record = matching[0]
            if record.user_id != principal.user_id or record.action != action:
                return self._deny(CONFIRMATION_BINDING_MISMATCH, action=action)
            fingerprint = compute_fingerprint(principal.user_id, action, arguments)
            if (
                record.fingerprint != fingerprint
                or grant.arguments_fingerprint != fingerprint
                or grant.idempotency_key != record.idempotency_key
            ):
                return self._deny(CONFIRMATION_BINDING_MISMATCH, action=action)
            if record.state is not ConfirmationState.CONFIRMED:
                reason = {
                    ConfirmationState.CANCELLED: CONFIRMATION_CANCELLED,
                    ConfirmationState.EXPIRED: CONFIRMATION_EXPIRED,
                    ConfirmationState.PENDING: CONFIRMATION_MISSING,
                }.get(record.state, CONFIRMATION_INVALID_NONCE)
                return self._deny(reason, action=action)

            permission_reason = self._authorize(record.action, principal, db)
            if permission_reason is not None:
                return self._deny(permission_reason, action=action)
            if self._clock() >= record.expires_at:
                record.state = ConfirmationState.EXPIRED
                return self._deny(CONFIRMATION_EXPIRED, action=action)

        return ConfirmationResult(status=ConfirmationResultStatus.CONFIRMED, grant=grant)

    def clear(self) -> None:
        """Réinitialise l'état (tests uniquement)."""
        with self._lock:
            self._records.clear()

    def _purge_expired_locked(self, now: float) -> None:
        for nonce_hash, record in list(self._records.items()):
            if now >= record.expires_at and record.state not in (
                ConfirmationState.CONFIRMED,
                ConfirmationState.CANCELLED,
            ):
                record.state = ConfirmationState.EXPIRED
            if (
                now >= record.expires_at
                and record.state is ConfirmationState.EXPIRED
                and now - record.expires_at > self._ttl_seconds
            ):
                self._records.pop(nonce_hash, None)

    def _evict_if_needed_locked(self) -> None:
        if len(self._records) < _MAX_RECORDS:
            return
        ordered = sorted(
            self._records.items(),
            key=lambda item: item[1].decided_at
            or item[1].expires_at
            or item[1].created_at,
        )
        for nonce_hash, _record in ordered[: max(1, len(self._records) // 10)]:
            self._records.pop(nonce_hash, None)


action_confirmation_service = ActionConfirmationService()


__all__ = [
    "CONFIRMATION_ALREADY_USED",
    "CONFIRMATION_BINDING_MISMATCH",
    "CONFIRMATION_CANCELLED",
    "CONFIRMATION_EXPIRED",
    "CONFIRMATION_INVALID_NONCE",
    "CONFIRMATION_MISSING",
    "CONFIRMATION_PERMISSION_DENIED",
    "CONFIRMATION_REASON_CODES",
    "DEFAULT_CONFIRMATION_TTL_SECONDS",
    "ActionConfirmationService",
    "ConfirmationGrant",
    "ConfirmationRequest",
    "ConfirmationResult",
    "ConfirmationResultStatus",
    "ConfirmationState",
    "action_confirmation_service",
]
