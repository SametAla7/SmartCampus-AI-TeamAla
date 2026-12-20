"""Politique centrale d'autorisation des outils agentiques.

Le modèle (Gemma) propose uniquement un nom d'outil et des arguments. Cette
politique décide côté backend, à partir du principal authentifié transporté
par ``ToolExecutionContext``. La décision du modèle n'est jamais une
autorisation.

Règle générale : DENY par défaut. Seuls les outils explicitement déclarés
dans ``ALLOWED_TOOLS`` et autorisés pour le rôle du principal peuvent être
exécutés.

Les chemins historiques (Phase 3) qui n'ont aucun principal restent utilisables
uniquement lorsque ``require_principal=False`` : aucun contrôle n'est alors
appliqué. Dès qu'un principal est fourni, ou que le chemin est protégé, la
politique s'applique intégralement.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any
from uuid import UUID

from app.models.user import UserRole
from app.schemas.agent_security import AgentPrincipal
from app.schemas.tool_calling import ToolExecutionContext, ToolResult, ToolStatus

logger = logging.getLogger(__name__)


class PermissionDecision(str, Enum):
    """Décision explicite de la politique."""

    ALLOW = "ALLOW"
    DENY = "DENY"


@dataclass(frozen=True, slots=True)
class PermissionCheck:
    """Résultat structuré d'une vérification de permission."""

    decision: PermissionDecision
    reason_code: str | None = None

    @property
    def allowed(self) -> bool:
        return self.decision is PermissionDecision.ALLOW


_ALL_ROLES = frozenset(
    {
        UserRole.CANDIDAT,
        UserRole.RESPONSABLE,
        UserRole.ADMINISTRATEUR,
    }
)

# Liste blanche explicite : ajouter un outil ici est une décision backend,
# jamais une décision du modèle. Les 8 outils sont en lecture seule et
# n'exposent que des données publiées/validées.
ALLOWED_TOOLS: dict[str, frozenset[UserRole]] = {
    "list_formations": _ALL_ROLES,
    "get_formation": _ALL_ROLES,
    "list_specialites": _ALL_ROLES,
    "list_programmes_pedagogiques": _ALL_ROLES,
    "list_matieres": _ALL_ROLES,
    "list_conditions_admission": _ALL_ROLES,
    "list_frais_scolarite": _ALL_ROLES,
    "list_modalites_paiement": _ALL_ROLES,
}

_SAFE_TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

DENIED_TOOL_NAME = "outil_refuse"
DENIED_ERROR_CODE = "FORBIDDEN_TOOL"
DENIED_MESSAGE = "Cet outil n'est pas autorisé pour cet utilisateur."

PERMISSION_REASON_CODES = frozenset(
    {
        "AGENT_PRINCIPAL_MISSING",
        "AGENT_PRINCIPAL_INVALID",
        "AGENT_PRINCIPAL_INACTIVE",
        "AGENT_PRINCIPAL_PASSWORD_NOT_SET",
        "AGENT_PRINCIPAL_EMAIL_NOT_VERIFIED",
        "AGENT_TOOL_NOT_ALLOWED",
        "AGENT_ROLE_FORBIDDEN",
    }
)


def _safe_log_tool(tool_name: Any) -> str:
    """Empêche toute valeur non maîtrisée de polluer les journaux."""
    if isinstance(tool_name, str) and _SAFE_TOOL_NAME.fullmatch(tool_name):
        return tool_name
    return "unknown"


class AgentPermissionPolicy:
    """Vérifie principal et outil avant toute exécution."""

    def check_principal(self, principal: Any) -> str | None:
        """Retourne un code de refus si le principal est invalide."""
        if principal is None:
            return "AGENT_PRINCIPAL_MISSING"
        if not isinstance(principal, AgentPrincipal):
            return "AGENT_PRINCIPAL_INVALID"
        if not isinstance(principal.user_id, UUID):
            return "AGENT_PRINCIPAL_INVALID"
        if not principal.est_actif:
            return "AGENT_PRINCIPAL_INACTIVE"
        if not principal.password_set:
            return "AGENT_PRINCIPAL_PASSWORD_NOT_SET"
        if not principal.email_verified:
            return "AGENT_PRINCIPAL_EMAIL_NOT_VERIFIED"
        return None

    def _deny(self, tool_name: Any, reason_code: str) -> PermissionCheck:
        """Journalise un refus sans donnée personnelle ni nom d'outil brut."""
        logger.warning(
            "agent_tool_permission_denied tool=%s reason=%s",
            _safe_log_tool(tool_name),
            reason_code,
        )
        return PermissionCheck(PermissionDecision.DENY, reason_code)

    def authorize(
        self,
        tool_name: Any,
        context: ToolExecutionContext,
        *,
        require_principal: bool = False,
    ) -> PermissionCheck:
        """Autorise ou refuse un outil pour le principal du contexte."""
        principal = context.principal

        # Compatibilité Phase 3 : un appelant historique sans principal et
        # sans exigence de protection conserve son comportement. Dès qu'un
        # principal est présent, il est toujours vérifié.
        if principal is None and not require_principal:
            return PermissionCheck(PermissionDecision.ALLOW)

        principal_reason = self.check_principal(principal)
        if principal_reason is not None:
            return self._deny(tool_name, principal_reason)

        allowed_roles = ALLOWED_TOOLS.get(tool_name) if isinstance(tool_name, str) else None
        if allowed_roles is None:
            return self._deny(tool_name, "AGENT_TOOL_NOT_ALLOWED")

        if principal.role not in allowed_roles:
            return self._deny(tool_name, "AGENT_ROLE_FORBIDDEN")

        return PermissionCheck(PermissionDecision.ALLOW)

    def denied_result(self, step: int | None, reason_code: str) -> ToolResult:
        """Construit un refus structuré, sans nom d'outil proposé ni donnée."""
        return ToolResult(
            step=step,
            tool=DENIED_TOOL_NAME,
            status=ToolStatus.FORBIDDEN_TOOL,
            data={},
            message=DENIED_MESSAGE,
            error_code=reason_code,
        )


agent_permission_policy = AgentPermissionPolicy()


__all__ = [
    "ALLOWED_TOOLS",
    "DENIED_ERROR_CODE",
    "DENIED_MESSAGE",
    "DENIED_TOOL_NAME",
    "PERMISSION_REASON_CODES",
    "AgentPermissionPolicy",
    "PermissionCheck",
    "PermissionDecision",
    "agent_permission_policy",
]
