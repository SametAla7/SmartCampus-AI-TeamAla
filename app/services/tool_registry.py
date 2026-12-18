"""Registre statique et fermé des outils lecture seule de SmartCampus AI.

Le LLM ne choisit qu'un nom d'outil et des arguments valides. Il n'exécute
jamais de SQL et ne fournit jamais d'UUID brut : les identifiants sont resolus
uniquement depuis une étape précédente réussie, autorisée et déclarée.

Ce module réutilise directement les services métier existants. Il n'ajoute
aucune écriture, aucun accès SQL direct et aucune route API.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.core.errors import APIError
from app.schemas.tool_calling import (
    GetFormationArgs,
    ListConditionsAdmissionArgs,
    ListFraisScolariteArgs,
    ListFormationsArgs,
    ListMatieresArgs,
    ListModalitesPaiementArgs,
    ListProgrammesPedagogiquesArgs,
    ListSpecialitesArgs,
    PaginationMetadata,
    ToolExecutionContext,
    ToolReference,
    ToolResult,
    ToolStatus,
)

_REFERENCE_PATH = re.compile(r"^items\[(\d+)\]\.([a-z_][a-z0-9_]*)$")

# Outils sensibles connus : ils sont refusés explicitement plutôt que classés
# comme « inconnus », afin de rendre le refus observable et testable.
_FORBIDDEN_TOOL_NAMES = frozenset(
    {
        "create_formation",
        "update_formation",
        "delete_formation",
        "create_specialite",
        "update_specialite",
        "delete_specialite",
        "create_programme",
        "update_programme",
        "delete_programme",
        "create_matiere",
        "update_matiere",
        "delete_matiere",
        "create_condition",
        "update_condition",
        "delete_condition",
        "set_condition_status",
        "publier_condition",
        "depublier_condition",
        "archiver_condition",
        "create_frais_scolarite",
        "update_frais_scolarite",
        "delete_frais_scolarite",
        "set_frais_scolarite_status",
        "create_modalite_paiement",
        "update_modalite_paiement",
        "delete_modalite_paiement",
        "set_modalite_paiement_status",
        "admettre_candidat",
        "refuser_candidat",
        "preinscrire",
        "decision_administrative",
        "execute_sql",
        "query_database",
        "run_sql",
    }
)


def _plain(value: Any) -> Any:
    """Convertit proprement enums, dates et UUID pour une sortie JSON stable."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    return value


def _is_uuid_string(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        UUID(value)
    except (ValueError, TypeError, AttributeError):
        return False
    return True


@dataclass(frozen=True)
class ToolPayload:
    """Données d'un handler avec les métadonnées de pagination du backend."""

    items: list[dict[str, Any]]
    page: int | None = None
    limit: int | None = None
    total: int | None = None


def _list_payload(response: Any, items: list[dict[str, Any]]) -> ToolPayload:
    """Reprend telles quelles les métadonnées du service métier."""
    return ToolPayload(
        items=items,
        page=getattr(response, "page", None),
        limit=getattr(response, "limit", None),
        total=getattr(response, "total", None),
    )


def _pagination(payload: ToolPayload | None, args: dict[str, Any]) -> PaginationMetadata:
    """Construit l'état réel sans jamais estimer un total absent."""
    page = payload.page if payload is not None else None
    limit = payload.limit if payload is not None else None
    total = payload.total if payload is not None else None
    returned = len(payload.items) if payload is not None else 0
    if page is None or limit is None:
        # Détail par identifiant : un seul objet, pas de pagination à annoncer.
        return PaginationMetadata(
            scope="detail",
            page=int(args.get("page", 1)),
            limit=int(args.get("limit", 1)),
            total=None,
            returned=returned,
            has_more=False,
            complete=True,
        )
    has_more = None if total is None else (page * limit) < total
    complete = total is not None and ((page - 1) * limit + returned) >= total
    return PaginationMetadata(
        scope="list",
        page=page,
        limit=limit,
        total=total,
        returned=returned,
        has_more=has_more,
        complete=complete,
    )


# ---------- Sérialiseurs candidats : champs explicitement autorisés ----------


def _serialize_formation(item: Any) -> dict[str, Any]:
    # created_at est volontairement exclu : inutile pour un candidat.
    return {
        "id": str(item.id),
        "nom": item.nom,
        "description": item.description,
        "etablissement": _plain(item.etablissement),
    }


def _serialize_specialite(item: Any) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "nom": item.nom,
        "code": item.code,
        "description": item.description,
        "formation_id": str(item.formation_id),
    }


def _serialize_programme(item: Any) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "titre": item.titre,
        "description": item.description,
        "niveau": item.niveau,
        "formation_id": str(item.formation_id),
        "specialite_id": str(item.specialite_id) if item.specialite_id is not None else None,
    }


def _serialize_matiere(item: Any) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "nom": item.nom,
        "code": item.code,
        "description": item.description,
        "credits": item.credits,
        "semestre": item.semestre,
        "programme_id": str(item.programme_id),
    }


def _serialize_condition(item: Any) -> dict[str, Any]:
    # statut, validite, published_at et published_by_id sont deliberately exclus.
    return {
        "id": str(item.id),
        "titre": item.titre,
        "description": item.description,
        "type_condition": item.type_condition,
        "niveau_requis": item.niveau_requis,
        "documents_demandes": item.documents_demandes,
        "formation_id": str(item.formation_id),
    }


def _serialize_frais(item: Any) -> dict[str, Any]:
    # Aucun champ de publication ni de validite n'est expose au candidat.
    return {
        "id": str(item.id),
        "formation_id": str(item.formation_id),
        "montant": item.montant,
        "devise": item.devise,
        "annee_universitaire": item.annee_universitaire,
        "description": item.description,
    }


def _serialize_modalite(item: Any) -> dict[str, Any]:
    echeances = []
    for echeance in getattr(item, "echeances", []) or []:
        echeances.append(
            {
                "numero": echeance.numero,
                "montant": echeance.montant,
                "pourcentage": echeance.pourcentage,
                "date_limite": _plain(echeance.date_limite),
                "description": echeance.description,
            }
        )
    return {
        "id": str(item.id),
        "formation_id": str(item.formation_id),
        "frais_scolarite_id": str(item.frais_scolarite_id) if item.frais_scolarite_id is not None else None,
        "type_paiement": item.type_paiement,
        "nombre_tranches": item.nombre_tranches,
        "description": item.description,
        "echeances": echeances,
    }


# ---------- Handlers : aucun accès SQL direct, uniquement les services métier ----------


def _list_formations(db: Session, args: dict[str, Any]) -> ToolPayload:
    from app.services import formation_service

    result = formation_service.list_formations(
        db,
        q=args["q"],
        etablissement=args["etablissement"],
        page=args["page"],
        limit=args["limit"],
    )
    return _list_payload(result, [_serialize_formation(item) for item in result.items])


def _get_formation(db: Session, args: dict[str, Any]) -> ToolPayload:
    from app.services import formation_service

    return ToolPayload([_serialize_formation(formation_service.get_formation(db, args["formation_id"]))])


def _list_specialites(db: Session, args: dict[str, Any]) -> ToolPayload:
    from app.services import specialite_service

    result = specialite_service.list_specialites(
        db,
        q=args["q"],
        formation_id=args["formation_id"],
        page=args["page"],
        limit=args["limit"],
    )
    return _list_payload(result, [_serialize_specialite(item) for item in result.items])


def _list_programmes(db: Session, args: dict[str, Any]) -> ToolPayload:
    from app.services import programme_pedagogique_service

    result = programme_pedagogique_service.list_programmes(
        db,
        q=args["q"],
        formation_id=args["formation_id"],
        specialite_id=args["specialite_id"],
        niveau=args["niveau"],
        page=args["page"],
        limit=args["limit"],
    )
    return _list_payload(result, [_serialize_programme(item) for item in result.items])


def _list_matieres(db: Session, args: dict[str, Any]) -> ToolPayload:
    from app.services import matiere_service

    result = matiere_service.list_matieres(
        db,
        q=args["q"],
        programme_id=args["programme_id"],
        semestre=args["semestre"],
        page=args["page"],
        limit=args["limit"],
    )
    return _list_payload(result, [_serialize_matiere(item) for item in result.items])


def _list_conditions(db: Session, args: dict[str, Any]) -> ToolPayload:
    from app.services import condition_admission_service

    # official_only est force cote backend : aucun brouillon ne peut sortir.
    result = condition_admission_service.list_conditions(
        db,
        q=args["q"],
        formation_id=args["formation_id"],
        type_condition=args["type_condition"],
        official_only=True,
        page=args["page"],
        limit=args["limit"],
    )
    return _list_payload(result, [_serialize_condition(item) for item in result.items])


def _list_frais(db: Session, args: dict[str, Any]) -> ToolPayload:
    from app.services import frais_scolarite_service

    result = frais_scolarite_service.list_frais_scolarite(
        db,
        formation_id=args["formation_id"],
        annee_universitaire=args["annee_universitaire"],
        montant_min=args["montant_min"],
        montant_max=args["montant_max"],
        official_only=True,
        page=args["page"],
        limit=args["limit"],
    )
    return _list_payload(result, [_serialize_frais(item) for item in result.items])


def _list_modalites(db: Session, args: dict[str, Any]) -> ToolPayload:
    from app.services import modalite_paiement_service

    result = modalite_paiement_service.list_modalites_paiement(
        db,
        formation_id=args["formation_id"],
        frais_scolarite_id=args["frais_scolarite_id"],
        type_paiement=args["type_paiement"],
        official_only=True,
        page=args["page"],
        limit=args["limit"],
    )
    return _list_payload(result, [_serialize_modalite(item) for item in result.items])


@dataclass(frozen=True)
class ToolSpec:
    """Description statique d'un outil autorisé."""

    name: str
    description: str
    args_model: type[BaseModel]
    reference_sources: Mapping[str, frozenset[str]]
    reference_fields: tuple[str, ...]
    handler: Callable[[Session, dict[str, Any]], ToolPayload]
    read_only: bool = True


_FORMATION_SOURCES = frozenset(
    {
        "list_formations",
        "get_formation",
        "list_specialites",
        "list_programmes_pedagogiques",
        "list_conditions_admission",
        "list_frais_scolarite",
        "list_modalites_paiement",
    }
)

_ITEM_ID = ("items[{i}].id",)

_SPECS: dict[str, ToolSpec] = {
    "list_formations": ToolSpec(
        name="list_formations",
        description="Lister les formations disponibles, filtrables par établissement.",
        args_model=ListFormationsArgs,
        reference_sources={},
        reference_fields=_ITEM_ID,
        handler=_list_formations,
    ),
    "get_formation": ToolSpec(
        name="get_formation",
        description="Obtenir le détail public d'une formation issue d'une étape précédente.",
        args_model=GetFormationArgs,
        reference_sources={"formation_id": _FORMATION_SOURCES},
        reference_fields=_ITEM_ID,
        handler=_get_formation,
    ),
    "list_specialites": ToolSpec(
        name="list_specialites",
        description="Lister les spécialités d'une formation.",
        args_model=ListSpecialitesArgs,
        reference_sources={"formation_id": _FORMATION_SOURCES},
        reference_fields=("items[{i}].id", "items[{i}].formation_id"),
        handler=_list_specialites,
    ),
    "list_programmes_pedagogiques": ToolSpec(
        name="list_programmes_pedagogiques",
        description="Lister les programmes pédagogiques d'une formation ou d'une spécialité.",
        args_model=ListProgrammesPedagogiquesArgs,
        reference_sources={
            "formation_id": _FORMATION_SOURCES,
            "specialite_id": frozenset({"list_specialites"}),
        },
        reference_fields=("items[{i}].id", "items[{i}].formation_id", "items[{i}].specialite_id"),
        handler=_list_programmes,
    ),
    "list_matieres": ToolSpec(
        name="list_matieres",
        description="Lister les matières d'un programme pédagogique.",
        args_model=ListMatieresArgs,
        reference_sources={"programme_id": frozenset({"list_programmes_pedagogiques"})},
        reference_fields=("items[{i}].id", "items[{i}].programme_id"),
        handler=_list_matieres,
    ),
    "list_conditions_admission": ToolSpec(
        name="list_conditions_admission",
        description="Lister les conditions d'admission officiellement publiées et valides.",
        args_model=ListConditionsAdmissionArgs,
        reference_sources={"formation_id": _FORMATION_SOURCES},
        reference_fields=("items[{i}].id", "items[{i}].formation_id"),
        handler=_list_conditions,
    ),
    "list_frais_scolarite": ToolSpec(
        name="list_frais_scolarite",
        description="Lister les frais de scolarité officiellement publiés et valides.",
        args_model=ListFraisScolariteArgs,
        reference_sources={"formation_id": _FORMATION_SOURCES},
        reference_fields=("items[{i}].id", "items[{i}].formation_id"),
        handler=_list_frais,
    ),
    "list_modalites_paiement": ToolSpec(
        name="list_modalites_paiement",
        description="Lister les modalités de paiement officiellement publiées et valides.",
        args_model=ListModalitesPaiementArgs,
        reference_sources={
            "formation_id": _FORMATION_SOURCES,
            "frais_scolarite_id": frozenset({"list_frais_scolarite"}),
        },
        reference_fields=("items[{i}].id", "items[{i}].formation_id", "items[{i}].frais_scolarite_id"),
        handler=_list_modalites,
    ),
}

TOOL_NAMES: tuple[str, ...] = tuple(_SPECS)


class ToolRegistry:
    """Exécuteur fermé des outils. Aucun import dynamique, aucun SQL libre."""

    def __init__(self, specs: Mapping[str, ToolSpec] | None = None) -> None:
        self._specs: Mapping[str, ToolSpec] = dict(specs or _SPECS)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._specs)

    def get_spec(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def execute(self, tool_name: str, arguments: dict[str, Any] | None, context: ToolExecutionContext) -> ToolResult:
        # ``context.principal`` est fourni par l'orchestrateur backend. Le
        # modèle ne peut l'influencer : il ne transmet qu'un nom et des
        # arguments validés par des schémas stricts (extra="forbid").
        step = len(context.previous_results)
        spec = self._specs.get(tool_name)

        if spec is None:
            if tool_name in _FORBIDDEN_TOOL_NAMES:
                return ToolResult(
                    step=step,
                    tool=tool_name,
                    status=ToolStatus.FORBIDDEN_TOOL,
                    message="Cet outil n'est pas autorisé pour un candidat.",
                    error_code="FORBIDDEN_TOOL",
                )
            return ToolResult(
                step=step,
                tool=tool_name,
                status=ToolStatus.UNKNOWN_TOOL,
                message="Outil inconnu.",
                error_code="UNKNOWN_TOOL",
            )

        if not spec.read_only:
            return ToolResult(
                step=step,
                tool=tool_name,
                status=ToolStatus.FORBIDDEN_TOOL,
                message="Seuls les outils en lecture seule sont autorisés.",
                error_code="FORBIDDEN_TOOL",
            )

        try:
            validated = spec.args_model.model_validate(arguments if arguments is not None else {})
        except ValidationError:
            return ToolResult(
                step=step,
                tool=tool_name,
                status=ToolStatus.INVALID_ARGUMENTS,
                message="Arguments invalides pour cet outil.",
                error_code="TOOL_ARGUMENTS_INVALID",
            )

        resolved: dict[str, Any] = {}
        for arg_name in spec.args_model.model_fields:
            value = getattr(validated, arg_name)
            if isinstance(value, ToolReference):
                uuid_value, error_code = self._resolve_reference(
                    reference=value,
                    argument_name=arg_name,
                    spec=spec,
                    previous_results=context.previous_results,
                )
                if error_code is not None:
                    return ToolResult(
                        step=step,
                        tool=tool_name,
                        status=ToolStatus.INVALID_ARGUMENTS,
                        message="Référence invalide vers une étape précédente.",
                        error_code=error_code,
                    )
                resolved[arg_name] = uuid_value
            else:
                resolved[arg_name] = value

        try:
            payload = spec.handler(context.db, resolved)
        except APIError as exc:
            if exc.status_code == 404:
                return ToolResult(
                    step=step,
                    tool=tool_name,
                    status=ToolStatus.NO_DATA,
                    data={"items": []},
                    pagination=_pagination(None, resolved),
                    message="Aucune donnée disponible pour ces critères.",
                )
            return ToolResult(
                step=step,
                tool=tool_name,
                status=ToolStatus.EXECUTION_ERROR,
                error_code=exc.error_code,
                message="L'outil n'a pas pu être exécuté.",
            )
        except Exception:  # pragma: no cover - garde-fou, jamais de SQL/stacktrace exposee
            return ToolResult(
                step=step,
                tool=tool_name,
                status=ToolStatus.EXECUTION_ERROR,
                error_code="TOOL_EXECUTION_ERROR",
                message="L'outil n'a pas pu être exécuté.",
            )

        items = payload.items
        pagination = _pagination(payload, resolved)
        if not items:
            return ToolResult(
                step=step,
                tool=tool_name,
                status=ToolStatus.NO_DATA,
                data={"items": []},
                pagination=pagination,
                message="Aucune donnée disponible pour ces critères.",
            )

        reference_fields = [
            template.format(i=index)
            for index in range(len(items))
            for template in spec.reference_fields
        ]
        message = f"{len(items)} résultat(s) transmis."
        if pagination.total is not None and pagination.total > len(items):
            message += f" {pagination.total} résultat(s) disponibles au total."
        return ToolResult(
            step=step,
            tool=tool_name,
            status=ToolStatus.SUCCESS,
            data={"items": items},
            reference_fields=reference_fields,
            message=message,
            pagination=pagination,
        )

    @staticmethod
    def _resolve_reference(
        *,
        reference: ToolReference,
        argument_name: str,
        spec: ToolSpec,
        previous_results: list[ToolResult],
    ) -> tuple[UUID | None, str | None]:
        """Resout une reference uniquement depuis une etape precedente autorisee."""
        if reference.from_step >= len(previous_results):
            return None, "REFERENCE_STEP_NOT_FOUND"

        source = previous_results[reference.from_step]
        if source.status is not ToolStatus.SUCCESS:
            return None, "REFERENCE_SOURCE_NOT_SUCCESS"

        allowed_sources = spec.reference_sources.get(argument_name, frozenset())
        if source.tool not in allowed_sources:
            return None, "REFERENCE_SOURCE_NOT_ALLOWED"

        if reference.field not in source.reference_fields:
            return None, "REFERENCE_FIELD_NOT_ALLOWED"

        value = ToolRegistry._extract_field(source, reference.field)
        if not _is_uuid_string(value):
            return None, "REFERENCE_VALUE_INVALID"

        return UUID(str(value)), None

    @staticmethod
    def _extract_field(source: ToolResult, field_path: str) -> Any:
        match = _REFERENCE_PATH.fullmatch(field_path)
        if match is None:
            return None
        index = int(match.group(1))
        key = match.group(2)
        items = source.data.get("items")
        if not isinstance(items, list) or index >= len(items):
            return None
        item = items[index]
        if not isinstance(item, dict):
            return None
        return item.get(key)


tool_registry = ToolRegistry()
