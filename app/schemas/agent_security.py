"""Schémas de sécurité agentique.

``AgentPrincipal`` est construit uniquement par le backend à partir de
l'utilisateur authentifié rechargé depuis la base de données. Il ne contient
que les attributs nécessaires à la future vérification des permissions et
ne doit jamais être inféré du texte de la conversation, de la décision du
modèle ou du rôle contenu dans le JWT.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models.user import User, UserRole


class AgentPrincipal(BaseModel):
    """Identité backend immuable transmise à l'orchestrateur et aux outils."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    user_id: UUID
    role: UserRole
    est_actif: bool
    password_set: bool
    email_verified: bool

    @classmethod
    def from_user(cls, user: User) -> "AgentPrincipal":
        """Construit le principal depuis l'utilisateur DB déjà authentifié.

        Le rôle est lu sur l'objet ``User`` chargé par ``get_current_user``,
        jamais sur le claim ``role`` du JWT.
        """
        return cls(
            user_id=user.id,
            role=user.role,
            est_actif=bool(user.est_actif),
            password_set=bool(user.password_set),
            email_verified=bool(user.email_verified),
        )


__all__ = ["AgentPrincipal"]
