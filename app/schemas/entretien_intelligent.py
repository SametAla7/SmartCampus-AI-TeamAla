"""Schemas Pydantic - Banque de questions, entretien interactif et rapport."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.entretien_intelligent import DifficulteQuestion, StatutEntretien, TypeQuestion


class QuestionCreate(BaseModel):
    parcours_id: Optional[UUID] = None
    competence: str = Field(..., min_length=2, max_length=120)
    difficulte: DifficulteQuestion = DifficulteQuestion.MOYEN
    type_question: TypeQuestion = TypeQuestion.QCM
    enonce: str = Field(..., min_length=5, max_length=3000)
    options: Optional[list[str]] = None
    reponse_correcte: str = Field(..., min_length=1, max_length=2000)
    mots_cles: list[str] = Field(default_factory=list)
    explication: Optional[str] = Field(default=None, max_length=2000)


class QuestionRead(BaseModel):
    id: UUID
    competence: str
    difficulte: DifficulteQuestion
    type_question: TypeQuestion
    enonce: str
    options: Optional[list[str]] = None
    numero: int
    total: int


class QuestionBanqueRead(QuestionRead):
    numero: int = 0
    total: int = 0
    parcours_id: Optional[UUID] = None
    reponse_correcte: str
    criteres: dict
    active: bool
    created_at: datetime


class EntretienStart(BaseModel):
    parcours_id: UUID
    candidature_id: Optional[UUID] = None
    nombre_questions: int = Field(default=6, ge=2, le=20)


class ReponseSubmit(BaseModel):
    reponse: str = Field(..., min_length=1, max_length=4000)


class ReponseDetail(BaseModel):
    question_id: UUID
    enonce: str
    competence: str
    difficulte: DifficulteQuestion
    reponse_donnee: str
    reponse_attendue: str
    correct: bool
    score: float
    feedback: str
    evaluation_fiable: bool = True
    motif_incertitude: Optional[str] = None


class CompetenceResultat(BaseModel):
    competence: str
    score: float
    niveau: str
    nombre_questions: int
    reponses_non_fiables: int = 0


class RapportCompetences(BaseModel):
    session_id: UUID
    parcours_id: UUID
    score_global: float
    niveau: str
    compétences_maîtrisées: list[str] = Field(default_factory=list)
    points_a_ameliorer: list[str] = Field(default_factory=list)
    detail_par_competence: list[CompetenceResultat] = Field(default_factory=list)
    recommandation: str
    reponses: list[ReponseDetail] = Field(default_factory=list)
    reponses_non_fiables: list[str] = Field(default_factory=list)
    avertissement: Optional[str] = None
    date_fin: Optional[datetime] = None


class EntretienStateRead(BaseModel):
    id: UUID
    candidat_id: UUID
    parcours_id: UUID
    candidature_id: Optional[UUID] = None
    statut: StatutEntretien
    difficulte_courante: DifficulteQuestion
    index_courant: int
    total_questions: int
    question: Optional[QuestionRead] = None
    dernier_feedback: Optional[str] = None
    score_global: Optional[float] = None
    niveau_resultat: Optional[str] = None
    rapport: Optional[RapportCompetences] = None
