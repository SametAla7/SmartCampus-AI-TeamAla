"""Schemas Pydantic stricts pour le Tool Calling controle par le backend.

Regles importantes :
- le LLM ne fournit jamais d'UUID brut : il ne peut fournir qu'une reference
  vers un resultat precedent autorise ;
- aucun champ SQL, statut de publication ou identifiant interne de publication
  n'est expose dans les schemas d'outils ;
- ``confidence`` n'est jamais utilisee comme mecanisme de securite.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from app.schemas.agent_security import AgentPrincipal


class ToolStatus(str, Enum):
    """Statuts structurés retournés par le registre d'outils."""

    SUCCESS = "SUCCESS"
    NO_DATA = "NO_DATA"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    EXECUTION_ERROR = "EXECUTION_ERROR"
    HUMAN_APPROVAL_REQUIRED = "HUMAN_APPROVAL_REQUIRED"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    FORBIDDEN_TOOL = "FORBIDDEN_TOOL"
    IDEMPOTENCY_DUPLICATE = "IDEMPOTENCY_DUPLICATE"


class AgentRunStatus(str, Enum):
    """Etat final d'une execution orchestrée, exploitable par le chatbot."""

    COMPLETED = "COMPLETED"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    HUMAN_APPROVAL_REQUIRED = "HUMAN_APPROVAL_REQUIRED"
    STOPPED = "STOPPED"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


# Limites communes des champs textuels d'une decision. Elles doivent rester
# identiques dans le schema JSON strict transmis au modele (Phase 3.3B etape 2).
AGENT_TEXT_MAX_LENGTH = 500


class ToolReference(_StrictModel):
    """Reference controlee vers une valeur issue d'une etape precedente.

    Le LLM ne voit que ``$from_step`` et ``field``. La resolution complete
    (etape reelle, statut SUCCESS, outil source autorise, champ source declare,
    type UUID) est effectuee cote backend par le registre.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, populate_by_name=True)

    from_step: int = Field(
        ...,
        ge=0,
        le=1,
        validation_alias=AliasChoices("$from_step", "from_step"),
        description="Index de l'etape precedente (0 ou 1 au maximum).",
    )
    field: str = Field(
        ...,
        min_length=1,
        max_length=64,
        pattern=r"^items\[[0-9]+\]\.[a-z_][a-z0-9_]*$",
        description="Chemin exact de la valeur(source), par exemple items[0].id.",
    )


class ToolCallDraft(_StrictModel):
    """Appel d'outil propose par le modele, avant validation backend."""

    name: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    arguments: dict[str, Any] = Field(default_factory=dict)


class AgentDecision(_StrictModel):
    """Decision structurée du modele. Utilisee par l'orchestrateur en Phase 3.2.

    Le schema autorise jusqu'a 5 appels afin que l'orchestrateur puisse detecter
    et couper explicitement une decision depassant la limite reelle de 2 appels.
    """

    tool_calls: list[ToolCallDraft] = Field(default_factory=list, max_length=5)
    needs_clarification: bool = False
    clarification_reason: str | None = Field(default=None, max_length=AGENT_TEXT_MAX_LENGTH)
    requires_human_approval: bool = False
    human_approval_reason: str | None = Field(default=None, max_length=AGENT_TEXT_MAX_LENGTH)
    final_answer_hint: str | None = Field(default=None, max_length=AGENT_TEXT_MAX_LENGTH)

    @model_validator(mode="after")
    def _block_calls_when_approval_or_clarification_needed(self) -> "AgentDecision":
        if (self.needs_clarification or self.requires_human_approval) and self.tool_calls:
            raise ValueError("Aucun outil ne doit etre appele si clarification ou validation humaine est requise.")
        return self


class PaginationMetadata(_StrictModel):
    """Etat de pagination fourni par le service backend, sans estimation."""

    scope: Literal["list", "detail"] = "list"
    page: int | None = None
    limit: int | None = None
    total: int | None = None
    returned: int = 0
    has_more: bool | None = None
    complete: bool = False

    @property
    def partial(self) -> bool:
        return not self.complete


class TruncationMetadata(_StrictModel):
    """Indique qu'une transmission a coupé des donnees ou des resultats."""

    items_omitted: int = 0
    characters_omitted: int = 0
    results_omitted: int = 0
    sections: list[str] = Field(default_factory=list, max_length=8)

    @property
    def any(self) -> bool:
        return bool(self.items_omitted or self.characters_omitted or self.results_omitted or self.sections)


class ToolResult(BaseModel):
    """Resultat structuré d'un outil, sans detail technique ni fuite de donnees."""

    model_config = ConfigDict(extra="forbid")

    step: int | None = None
    tool: str
    status: ToolStatus
    data: dict[str, Any] = Field(default_factory=dict)
    reference_fields: list[str] = Field(default_factory=list)
    message: str | None = None
    error_code: str | None = None
    pagination: PaginationMetadata | None = None
    truncation: TruncationMetadata | None = None


class ToolExecutionContext(BaseModel):
    """Contexte d'execution fourni par le backend a chaque outil.

    Le principal est construit par la route FastAPI depuis l'utilisateur
    authentifie, puis transporte par l'orchestrateur. Il ne peut pas etre
    fourni par le modele ni par le texte de la conversation.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    db: Any
    previous_results: list[ToolResult] = Field(default_factory=list)
    principal: AgentPrincipal | None = None


class AgentRunResult(BaseModel):
    """Resultat final de l'orchestrateur, sans detail technique exposé."""

    model_config = ConfigDict(extra="forbid")

    status: AgentRunStatus
    question: str
    calls_used: int = Field(default=0, ge=0, le=2)
    tool_results: list[ToolResult] = Field(default_factory=list)
    data: dict[str, Any] = Field(default_factory=dict)
    final_answer_hint: str | None = None
    needs_clarification: bool = False
    clarification_message: str | None = None
    error_code: str | None = None
    message: str | None = None
    # Mesures séparées, en secondes : décision LLM, exécution des outils.
    timings: dict[str, float] = Field(default_factory=dict)


# ---------- Arguments des 8 outils lecture seule ----------


class ListFormationsArgs(_StrictModel):
    q: str | None = Field(default=None, min_length=1, max_length=100)
    etablissement: Literal["IIT", "ISB"] | None = None
    page: int = Field(default=1, ge=1, le=20)
    limit: int = Field(default=20, ge=1, le=50)


class GetFormationArgs(_StrictModel):
    formation_id: ToolReference


class ListSpecialitesArgs(_StrictModel):
    q: str | None = Field(default=None, min_length=1, max_length=100)
    formation_id: ToolReference | None = None
    page: int = Field(default=1, ge=1, le=20)
    limit: int = Field(default=20, ge=1, le=50)


class ListProgrammesPedagogiquesArgs(_StrictModel):
    q: str | None = Field(default=None, min_length=1, max_length=100)
    formation_id: ToolReference | None = None
    specialite_id: ToolReference | None = None
    niveau: str | None = Field(default=None, min_length=1, max_length=100)
    page: int = Field(default=1, ge=1, le=20)
    limit: int = Field(default=20, ge=1, le=50)


class ListMatieresArgs(_StrictModel):
    q: str | None = Field(default=None, min_length=1, max_length=100)
    programme_id: ToolReference | None = None
    semestre: int | None = Field(default=None, ge=1, le=12)
    page: int = Field(default=1, ge=1, le=20)
    limit: int = Field(default=20, ge=1, le=50)


class ListConditionsAdmissionArgs(_StrictModel):
    q: str | None = Field(default=None, min_length=1, max_length=100)
    formation_id: ToolReference | None = None
    type_condition: str | None = Field(default=None, min_length=1, max_length=100)
    page: int = Field(default=1, ge=1, le=20)
    limit: int = Field(default=20, ge=1, le=50)


class ListFraisScolariteArgs(_StrictModel):
    formation_id: ToolReference | None = None
    annee_universitaire: str | None = Field(default=None, min_length=3, max_length=20)
    montant_min: float | None = Field(default=None, ge=0)
    montant_max: float | None = Field(default=None, ge=0)
    page: int = Field(default=1, ge=1, le=20)
    limit: int = Field(default=20, ge=1, le=50)


class ListModalitesPaiementArgs(_StrictModel):
    formation_id: ToolReference | None = None
    frais_scolarite_id: ToolReference | None = None
    type_paiement: str | None = Field(default=None, min_length=1, max_length=100)
    page: int = Field(default=1, ge=1, le=20)
    limit: int = Field(default=20, ge=1, le=50)
