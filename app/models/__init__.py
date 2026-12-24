"""Modeles SQLAlchemy de la plateforme."""

from app.models.agent_session import AgentSession, AgentSessionStatut
from app.models.candidature import Candidature, CandidatureStatut, DecisionCandidature, DecisionCandidatureDecision, QCM
from app.models.conversation import Conversation, Message
from app.models.demande_complement import DemandeComplement, DemandeComplementStatut
from app.models.document import Document
from app.models.entretien import Entretien
from app.models.entretien_intelligent import (
    DifficulteQuestion,
    QuestionEntretien,
    SessionEntretien,
    StatutEntretien,
    TypeQuestion,
)
from app.models.equivalence import CorrespondanceEquivalence, DemandeEquivalence, MatiereEquivalence, EquivalenceStatut, CorrespondanceStatut
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.user import User, UserRole

__all__ = [
    "AgentSession",
    "AgentSessionStatut",
    "Candidature",
    "CandidatureStatut",
    "DecisionCandidature",
    "DecisionCandidatureDecision",
    "QCM",
    "Conversation",
    "Message",
    "Document",
    "Entretien",
    "DifficulteQuestion",
    "QuestionEntretien",
    "SessionEntretien",
    "StatutEntretien",
    "TypeQuestion",
    "Parcours",
    "ParcoursEtablissement",
    "User",
    "UserRole",
    "DemandeComplement",
    "DemandeComplementStatut",
]

