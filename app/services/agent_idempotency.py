"""Garde d'idempotence centralisée pour les opérations agentiques.

Ce module ne crée aucun outil et n'exécute aucune action. Il fournit un
mécanisme réutilisable pour les futures opérations sensibles : une opération
est identifiée côté backend par le ``user_id`` du principal authentifié, le nom
de l'action, des arguments normalisés et, lorsqu'elle est fournie par le
backend, une clé d'idempotence.

Les décisions de Gemma ne sont jamais une preuve d'identité ni d'autorisation :
seul le principal transmis par la route FastAPI est utilisé, et il est revérifié
avec la politique de la Phase 4.2.

Limites importantes : l'état est **en mémoire et propre au processus**. Il est
perdu au redémarrage, n'est pas partagé entre plusieurs workers et n'est pas
persistant. Ce mécanisme n'est donc pas une garantie de production : une table
avec contrainte d'unicité sera nécessaire avant la première opération d'écriture.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from app.schemas.tool_calling import ToolResult
from app.services.agent_permission_policy import agent_permission_policy

logger = logging.getLogger(__name__)


class IdempotencyStatus(str, Enum):
    """État de la vérification d'idempotence."""

    ALLOW = "ALLOW"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    DUPLICATE_IN_PROGRESS = "DUPLICATE_IN_PROGRESS"
    DUPLICATE_COMPLETED = "DUPLICATE_COMPLETED"
    INVALID_KEY = "INVALID_KEY"
    INVALID_PRINCIPAL = "INVALID_PRINCIPAL"


@dataclass(frozen=True, slots=True)
class IdempotencyClaim:
    """Droit d'exécuter délivré par la garde, valable pour une seule exécution."""

    fingerprint: str
    token: UUID


@dataclass(frozen=True, slots=True)
class IdempotencyCheck:
    """Résultat structuré d'une vérification d'idempotence."""

    status: IdempotencyStatus
    reason_code: str | None = None
    claim: IdempotencyClaim | None = None
    cached_result: ToolResult | None = None

    @property
    def allowed(self) -> bool:
        return self.status is IdempotencyStatus.ALLOW

    @property
    def can_execute(self) -> bool:
        """Vrai pour ALLOW et pour une action non gérée par la garde."""
        return self.status in (IdempotencyStatus.ALLOW, IdempotencyStatus.NOT_APPLICABLE)


# Aucune opération d'écriture n'existe en Phase 4.3 : la liste reste vide.
# L'activation se fera explicitement, côté backend, pour chaque action sensible.
IDEMPOTENT_ACTIONS: frozenset[str] = frozenset()

_KEY_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_ACTION_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_MAX_RECORDS = 4096

IDEMPOTENCY_TOOL_NAME = "operation_refusee"
IDEMPOTENCY_DUPLICATE_REASON = "IDEMPOTENCY_DUPLICATE"
IDEMPOTENCY_KEY_INVALID_REASON = "IDEMPOTENCY_KEY_INVALID"
IDEMPOTENCY_REASON_CODES = frozenset(
    {
        IDEMPOTENCY_DUPLICATE_REASON,
        "DUPLICATE_IN_PROGRESS",
        "DUPLICATE_COMPLETED",
        IDEMPOTENCY_KEY_INVALID_REASON,
    }
)


def _safe_log_action(action: Any) -> str:
    if isinstance(action, str) and _ACTION_PATTERN.fullmatch(action):
        return action
    return "unknown"


def _canonical(value: Any) -> Any:
    """Normalise les arguments sans dépendre de l'ordre des clés de dicts."""
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def compute_fingerprint(
    user_id: UUID,
    action: str,
    arguments: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> str:
    """Empreinte non réversible : aucune donnée brute n'est conservée."""
    payload: dict[str, Any] = {
        "v": 1,
        "user_id": str(user_id),
        "action": action,
        "arguments": _canonical(arguments or {}),
    }
    if idempotency_key is not None:
        payload["idempotency_key"] = idempotency_key
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class _Record:
    state: str
    token: UUID
    created_at: float
    completed_at: float | None = None
    result: ToolResult | None = None


class AgentIdempotencyGuard:
    """Registre mémoire des opérations en cours et terminées."""

    def __init__(self, idempotent_actions: frozenset[str] | set[str] | None = None) -> None:
        self._actions = frozenset(
            IDEMPOTENT_ACTIONS if idempotent_actions is None else idempotent_actions
        )
        self._records: dict[str, _Record] = {}
        self._lock = threading.RLock()

    @staticmethod
    def validate_key(idempotency_key: Any) -> str | None:
        """Retourne la clé si elle est sûre, sinon None."""
        if idempotency_key is None:
            return None
        if not isinstance(idempotency_key, str) or not _KEY_PATTERN.fullmatch(idempotency_key):
            return None
        return idempotency_key

    def acquire(
        self,
        action: str,
        principal: Any,
        arguments: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> IdempotencyCheck:
        """Réserve l'exécution d'une opération ou signale un doublon."""
        if action not in self._actions:
            return IdempotencyCheck(IdempotencyStatus.NOT_APPLICABLE)

        principal_reason = agent_permission_policy.check_principal(principal)
        if principal_reason is not None:
            logger.warning(
                "agent_idempotency_denied action=%s status=%s reason=%s",
                _safe_log_action(action),
                IdempotencyStatus.INVALID_PRINCIPAL.value,
                principal_reason,
            )
            return IdempotencyCheck(IdempotencyStatus.INVALID_PRINCIPAL, principal_reason)

        if idempotency_key is not None and self.validate_key(idempotency_key) is None:
            logger.warning(
                "agent_idempotency_denied action=%s status=%s",
                _safe_log_action(action),
                IdempotencyStatus.INVALID_KEY.value,
            )
            return IdempotencyCheck(
                IdempotencyStatus.INVALID_KEY, IDEMPOTENCY_KEY_INVALID_REASON
            )

        fingerprint = compute_fingerprint(
            principal.user_id, action, arguments, idempotency_key
        )

        with self._lock:
            existing = self._records.get(fingerprint)
            if existing is not None and existing.state == "completed":
                logger.info(
                    "agent_idempotency_duplicate action=%s status=%s",
                    _safe_log_action(action),
                    IdempotencyStatus.DUPLICATE_COMPLETED.value,
                )
                return IdempotencyCheck(
                    IdempotencyStatus.DUPLICATE_COMPLETED,
                    "DUPLICATE_COMPLETED",
                    cached_result=existing.result,
                )
            if existing is not None and existing.state == "in_progress":
                logger.info(
                    "agent_idempotency_duplicate action=%s status=%s",
                    _safe_log_action(action),
                    IdempotencyStatus.DUPLICATE_IN_PROGRESS.value,
                )
                return IdempotencyCheck(
                    IdempotencyStatus.DUPLICATE_IN_PROGRESS,
                    "DUPLICATE_IN_PROGRESS",
                )

            self._evict_if_needed()
            token = uuid4()
            self._records[fingerprint] = _Record(
                state="in_progress", token=token, created_at=time.time()
            )
            return IdempotencyCheck(
                IdempotencyStatus.ALLOW,
                claim=IdempotencyClaim(fingerprint=fingerprint, token=token),
            )

    def complete(self, claim: IdempotencyClaim, result: ToolResult | None = None) -> None:
        """Marque l'opération comme terminée ; le résultat reste côté backend."""
        with self._lock:
            record = self._records.get(claim.fingerprint)
            if record is None or record.token != claim.token:
                return
            record.state = "completed"
            record.completed_at = time.time()
            record.result = result

    def release(self, claim: IdempotencyClaim) -> None:
        """Libère la réservation après une erreur, afin de permettre un retry."""
        with self._lock:
            record = self._records.get(claim.fingerprint)
            if record is not None and record.token == claim.token:
                self._records.pop(claim.fingerprint, None)

    def clear(self) -> None:
        """Réinitialise l'état (tests uniquement)."""
        with self._lock:
            self._records.clear()

    def _evict_if_needed(self) -> None:
        if len(self._records) < _MAX_RECORDS:
            return
        completed = [
            (key, record)
            for key, record in self._records.items()
            if record.state == "completed"
        ]
        completed.sort(key=lambda item: item[1].completed_at or item[1].created_at)
        for key, _record in completed[: max(1, len(self._records) // 10)]:
            self._records.pop(key, None)


agent_idempotency_guard = AgentIdempotencyGuard()


__all__ = [
    "IDEMPOTENT_ACTIONS",
    "IDEMPOTENCY_DUPLICATE_REASON",
    "IDEMPOTENCY_KEY_INVALID_REASON",
    "IDEMPOTENCY_REASON_CODES",
    "IDEMPOTENCY_TOOL_NAME",
    "AgentIdempotencyGuard",
    "IdempotencyCheck",
    "IdempotencyClaim",
    "IdempotencyStatus",
    "agent_idempotency_guard",
    "compute_fingerprint",
]
