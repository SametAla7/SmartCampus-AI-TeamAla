"""Validation déterministe des réponses finales de l'agent.

Aucun second modèle n'est utilisé ici. Une réponse n'est acceptée que si
chaque affirmation vérifiable est soutenue par une valeur récupérée via un
outil autorisé, par le contexte officiel structuré ou par un extrait RAG.
Les provenances restent distinctes pour empêcher une réponse de prétendre
provenir d'une API alors qu'elle ne s'appuie que sur un document.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

from app.schemas.tool_calling import ToolResult, ToolStatus
from app.services.tool_result_formatter import tool_result_formatter

_CLAUSE_SEPARATOR = re.compile(r"[.!?;\n]+|,(?=\s)")
_TOKEN = re.compile(r"[^\W\d_]{4,}", re.UNICODE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_CURRENCY = re.compile(r"\b(tnd|dt|dinar|dinars)\b|دينار")

# Mots qui structurent une phrase sans jamais constituer une affirmation
# institutionnelle. Ils ne dispensent pas d'au moins une valeur sourcée.
_GENERIC_TOKENS = frozenset(
    """
    reponse reponses repondre repondu voici donnees donnee officiel officielle officielles
    source sources reference references disponible disponibles information informations
    question actuelle contactez contacter etablissement confirmation selon dapres
    les des une un le la du de et ou mais pour dans avec sur par est sont ete etaient
    cette ces ce cet tout tous toute toutes autre autres meme aussi comme peut peuvent
    doit doivent faut avant apres entre plus moins tres bien voir merci veuillez
    nom valeur valeurs liste listees listes elements element present presentee presentees
    montant devise annee universitaire description titre niveau type paiement paiements
    frais tarif prix cout document documents extrait extraits rag
    condition conditions admission admissions formation formations specialite specialites
    programme programmes matiere matieres credits semestre documents demandes
    nombre tranches echeance echeances numero pourcentage date limite code
    complet complete completee complets completes exhaustif exhaustive partiel partielle
    partielles tronque tronquee troncature omis omise omises etat transmis transmise
    transmises pagination backend has more complete figure figurent certaines
    certaine integralement reponse repondue ici transmis intégralement
    """.split()
)

# Ces marqueurs signalent une affirmation qui doit être directement soutenue.
_ASSERTION_TOKENS = frozenset(
    """
    obligatoire requis requise requises exige eligible admissible baccalaureat licence
    parcours preparatoire etudiant etudiants etrangers speciale special tarif prix
    """.split()
)

_API_CLAIM_MARKERS = (
    "api",
    "base de donnees",
    "donnees structurees",
    "resultat d outil",
    "resultats d outils",
    "registre",
    "endpoint",
)
_RAG_CLAIM_MARKERS = (
    "rag",
    "document",
    "documents",
    "extrait",
    "extraits",
    "source documentaire",
    "sources documentaires",
    "وثيقة",
    "مستند",
)
_UNAVAILABLE_MARKERS = (
    "aucune information officielle",
    "aucune donnee",
    "pas de donnee",
    "indisponible",
    "contacte directement",
)

# Une liste partielle ou tronquee ne peut jamais etre presentee comme complete.
_EXHAUSTIVE_RE = re.compile(
    r"\b(?:complet|complete|completee|complets|completes|exhaustif|exhaustive|totalite|"
    r"sans omission|aucune omission|liste entiere|tous les resultats|toutes les donnees)\b"
)
_PARTIAL_RE = re.compile(r"\b(?:partiel|partielle|partielles|tronque|tronquee|troncature|omis|omise|omises)\b")
_PARTIAL_LIST_CLAIM_RE = re.compile(
    r"\b(?:voici|liste des|les)\b[^.!?;]{0,40}\b\d+(?:[.,]\d+)?\b[^.!?;]{0,30}"
    r"\b(?:resultats|formations|specialites|programmes|matieres|elements)\b"
)
_TRANSMITTED_RE = re.compile(r"\b(?:transmis|transmise|transmises|fournis|fournies)\b")
# Un total chiffre n'est acceptable que s'il vient explicitement du backend.
_TOTAL_CLAIM_RE = re.compile(
    r"\b(?:au total|nombre total|total des resultats|total des elements|total des formations|"
    r"total des specialites|resultats disponibles|resultats au total)\b[^.!?;]{0,50}\b\d+(?:[.,]\d+)?\b"
    r"|\b\d+(?:[.,]\d+)?\b[^.!?;]{0,30}\b(?:resultats|elements|formations|specialites|programmes|matieres)\b[^.!?;]{0,20}\b(?:disponibles|au total)\b"
    r"|\btotal (?:est|de|egale) \d+(?:[.,]\d+)?\b"
)


@dataclass(frozen=True)
class ValidationResult:
    """Décision de validation, avec un code discret pour les journaux."""

    accepted: bool
    reason: str | None = None


@dataclass(frozen=True)
class _Evidence:
    provenance: frozenset[str]
    tokens: frozenset[str]
    numbers: frozenset[str]
    currencies: frozenset[str]


def _normalize(value: Any) -> str:
    """Normalise sans traduire : la similarité lexicale reste vérifiable."""
    text = "" if value is None else str(value)
    text = unicodedata.normalize("NFKC", text).casefold()
    text = unicodedata.normalize("NFKD", text)
    return "".join(char for char in text if not unicodedata.combining(char))


def _canonical_number(raw: str) -> str:
    value = raw.replace(",", ".")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return value or "0"


def _scalar_texts(value: Any) -> Iterable[str]:
    """Extrait uniquement les valeurs, jamais les clés techniques."""
    if isinstance(value, dict):
        for item in value.values():
            yield from _scalar_texts(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _scalar_texts(item)
    elif value is not None:
        yield str(value)


class GroundedAnswerValidator:
    """Refuse toute réponse dont une affirmation n'est pas retraceable."""

    def validate(
        self,
        reply: str,
        *,
        authorized: list[ToolResult] | None = None,
        chunks: list[dict] | None = None,
        official_context: str | None = None,
    ) -> ValidationResult:
        text = (reply or "").strip()
        if not text:
            return ValidationResult(False, "EMPTY_REPLY")

        lowered = _normalize(text)
        banned = ["http://", "https://", "www.", "smartcampus.tn", "$from_step", "json"]
        banned.extend(_normalize(item.tool) for item in authorized or [] if item.tool)
        if any(token in lowered for token in banned):
            return ValidationResult(False, "INTERNAL_TOKEN")

        if any(marker in lowered for marker in _UNAVAILABLE_MARKERS):
            return ValidationResult(False, "UNAVAILABLE_WITH_DATA")

        evidence = self._build_evidence(authorized, chunks, official_context)
        if not evidence.tokens and not evidence.numbers:
            return ValidationResult(False, "NO_EVIDENCE")

        partial, truncated, backend_total = self._result_state(authorized)
        grounded_seen = False
        for clause in _CLAUSE_SEPARATOR.split(lowered):
            clause = clause.strip(" :,-")
            if not clause:
                continue

            searchable = re.sub(r"['’]", " ", clause)
            if any(marker in searchable for marker in _API_CLAIM_MARKERS):
                if "api" not in evidence.provenance:
                    return ValidationResult(False, "API_CLAIM_WITHOUT_API_DATA")
            if any(marker in searchable for marker in _RAG_CLAIM_MARKERS):
                if "rag" not in evidence.provenance:
                    return ValidationResult(False, "RAG_CLAIM_WITHOUT_RAG_DATA")

            if (partial or truncated) and not _PARTIAL_RE.search(clause):
                if _EXHAUSTIVE_RE.search(clause):
                    return ValidationResult(False, "COMPLETENESS_CLAIM_ON_PARTIAL")
                if _PARTIAL_LIST_CLAIM_RE.search(clause) and not _TRANSMITTED_RE.search(clause):
                    return ValidationResult(False, "PARTIAL_LIST_PRESENTED_AS_FULL")
            if _TOTAL_CLAIM_RE.search(clause) and not backend_total:
                return ValidationResult(False, "TOTAL_NOT_PROVIDED")

            tokens = set(_TOKEN.findall(clause))
            numbers = {_canonical_number(raw) for raw in _NUMBER.findall(clause)}
            currencies = {match.group(0) for match in _CURRENCY.finditer(clause)}

            if tokens - evidence.tokens - _GENERIC_TOKENS:
                return ValidationResult(False, "UNSUPPORTED_CLAIM")
            if numbers - evidence.numbers:
                return ValidationResult(False, "UNSUPPORTED_NUMBER")
            if currencies - evidence.currencies:
                return ValidationResult(False, "UNSUPPORTED_CURRENCY")

            has_grounding = bool(tokens & evidence.tokens or numbers or currencies)
            if tokens & _ASSERTION_TOKENS and not has_grounding:
                return ValidationResult(False, "ASSERTION_WITHOUT_EVIDENCE")
            grounded_seen = grounded_seen or has_grounding

        if not grounded_seen:
            return ValidationResult(False, "NO_EVIDENCE_IN_REPLY")
        return ValidationResult(True)

    def is_grounded(
        self,
        reply: str,
        *,
        authorized: list[ToolResult] | None = None,
        chunks: list[dict] | None = None,
        official_context: str | None = None,
    ) -> bool:
        return self.validate(
            reply,
            authorized=authorized,
            chunks=chunks,
            official_context=official_context,
        ).accepted

    @staticmethod
    def _result_state(authorized: list[ToolResult] | None) -> tuple[bool, bool, bool]:
        """Retourne (partiel, tronque, total_backend_fourni) pour les seuls SUCCESS."""
        partial = False
        truncated = False
        backend_total = False
        for result in authorized or []:
            if result.status is not ToolStatus.SUCCESS:
                continue
            pagination = result.pagination
            if pagination is not None:
                if pagination.total is not None:
                    backend_total = True
                if pagination.scope == "list" and not pagination.complete:
                    partial = True
            if result.truncation is not None and result.truncation.any:
                truncated = True
        return partial, truncated, backend_total

    @staticmethod
    def _build_evidence(
        authorized: list[ToolResult] | None,
        chunks: list[dict] | None,
        official_context: str | None,
    ) -> _Evidence:
        sources: list[tuple[str, str]] = []
        for result in authorized or []:
            if result.status is not ToolStatus.SUCCESS:
                continue
            payload = tool_result_formatter.authorized_payload(result.data)
            for text in _scalar_texts(payload):
                sources.append(("api", text))
            pagination = result.pagination
            if pagination is not None:
                for text in _scalar_texts(pagination.model_dump()):
                    sources.append(("api", text))
                sources.append(("api", "liste complete" if pagination.complete else "liste partielle"))
            truncation = result.truncation
            if truncation is not None and truncation.any:
                for text in _scalar_texts(truncation.model_dump()):
                    sources.append(("api", text))
                sources.append(("api", "reponse tronquee"))
        if official_context and official_context.strip():
            sources.append(("official", official_context))
        for chunk in chunks or []:
            content = str(chunk.get("content") or "").strip()
            if content:
                sources.append(("rag", content))

        tokens: set[str] = set()
        numbers: set[str] = set()
        currencies: set[str] = set()
        for _, raw_text in sources:
            text = _normalize(raw_text)
            tokens.update(_TOKEN.findall(text))
            numbers.update(_canonical_number(raw) for raw in _NUMBER.findall(text))
            currencies.update(match.group(0) for match in _CURRENCY.finditer(text))
        return _Evidence(
            provenance=frozenset(provenance for provenance, _ in sources),
            tokens=frozenset(tokens),
            numbers=frozenset(numbers),
            currencies=frozenset(currencies),
        )


grounded_answer_validator = GroundedAnswerValidator()

__all__ = ["GroundedAnswerValidator", "ValidationResult", "grounded_answer_validator"]
