"""Schema Pydantic."""

from app.schemas.agent_security import AgentPrincipal
from app.schemas.auth import LoginRequest, MeResponse, RefreshRequest, TokenResponse
from app.schemas.candidature import (
    CandidatureCreate,
    CandidatureDecision,
    CandidatureListResponse,
    CandidatureRead,
    CandidatureStatutEnum,
    DecisionCandidatureEnum,
    DecisionCandidatureRead,
)
from app.schemas.conversation import (
    ConversationCreate,
    ConversationDetailResponse,
    ConversationRead,
    MessageCreate,
    MessageRead,
)
from app.schemas.dashboard import DashboardExportFormat, DashboardStats
from app.schemas.document import DocumentRead
from app.schemas.condition_admission import (
    ConditionAdmissionCreate,
    ConditionAdmissionListResponse,
    ConditionAdmissionRead,
    ConditionAdmissionUpdate,
)
from app.schemas.formation import FormationCreate, FormationListResponse, FormationRead, FormationUpdate
from app.schemas.matiere import MatiereCreate, MatiereListResponse, MatiereRead, MatiereUpdate
from app.schemas.programme_pedagogique import (
    ProgrammePedagogiqueCreate,
    ProgrammePedagogiqueListResponse,
    ProgrammePedagogiqueRead,
    ProgrammePedagogiqueUpdate,
)
from app.schemas.specialite import SpecialiteCreate, SpecialiteListResponse, SpecialiteRead, SpecialiteUpdate
from app.schemas.entretien import (
    DemandeComplementCreate,
    DemandeComplementRead,
    DemandeComplementStatutEnum,
    EntretienApproval,
    EntretienCreate,
    EntretienRead,
)
from app.schemas.parcours import ParcoursListResponse, ParcoursRead, ParcoursEtablissementEnum
from app.schemas.qcm import QCMRead, QCMResultRead, QCMSubmit
from app.schemas.user import UserCreate, UserListResponse, UserRead, UserRoleEnum, UserStatusUpdate, UserUpdate

__all__ = [
    "AgentPrincipal",
    "LoginRequest",
    "MeResponse",
    "RefreshRequest",
    "TokenResponse",
    "ConditionAdmissionCreate",
    "ConditionAdmissionListResponse",
    "ConditionAdmissionRead",
    "ConditionAdmissionUpdate",
    "FormationCreate",
    "FormationListResponse",
    "FormationRead",
    "FormationUpdate",
    "MatiereCreate",
    "MatiereListResponse",
    "MatiereRead",
    "MatiereUpdate",
    "ProgrammePedagogiqueCreate",
    "ProgrammePedagogiqueListResponse",
    "ProgrammePedagogiqueRead",
    "ProgrammePedagogiqueUpdate",
    "SpecialiteCreate",
    "SpecialiteListResponse",
    "SpecialiteRead",
    "SpecialiteUpdate",
    "CandidatureCreate",
    "CandidatureDecision",
    "CandidatureListResponse",
    "CandidatureRead",
    "CandidatureStatutEnum",
    "DecisionCandidatureEnum",
    "DecisionCandidatureRead",
    "ConversationCreate",
    "ConversationDetailResponse",
    "ConversationRead",
    "MessageCreate",
    "MessageRead",
    "DashboardExportFormat",
    "DashboardStats",
    "DocumentRead",
    "DemandeComplementCreate",
    "DemandeComplementRead",
    "DemandeComplementStatutEnum",
    "EntretienApproval",
    "EntretienCreate",
    "EntretienRead",
    "ParcoursListResponse",
    "ParcoursRead",
    "ParcoursEtablissementEnum",
    "QCMRead",
    "QCMResultRead",
    "QCMSubmit",
    "UserCreate",
    "UserListResponse",
    "UserRead",
    "UserRoleEnum",
    "UserStatusUpdate",
    "UserUpdate",
]
