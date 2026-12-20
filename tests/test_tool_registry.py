"""Tests Phase 3.1 - Tool Registry lecture seule et références sécurisées."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.models.condition_admission import ConditionAdmission
from app.models.frais_scolarite import FraisScolarite
from app.models.matiere import Matiere
from app.models.modalite_paiement import ModalitePaiement, ModalitePaiementEcheance
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.programme_pedagogique import ProgrammePedagogique
from app.models.publication import PublicationStatut
from app.models.specialite import Specialite
from app.schemas.tool_calling import ToolExecutionContext, ToolResult, ToolStatus
from app.services.tool_registry import TOOL_NAMES, tool_registry


def _seed(db_session: Any) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    valid_from = now - timedelta(days=1)
    valid_until = now + timedelta(days=30)

    iit = Parcours(nom="Informatique", description="Formation IIT", etablissement=ParcoursEtablissement.IIT)
    isb = Parcours(nom="Business", description="Formation ISB", etablissement=ParcoursEtablissement.ISB)
    db_session.add_all([iit, isb])
    db_session.flush()

    specialite = Specialite(
        nom="Génie logiciel", code="GLID", description="Spécialité IIT", formation_id=iit.id
    )
    db_session.add(specialite)
    db_session.flush()

    programme = ProgrammePedagogique(
        titre="Licence GLID",
        description="Programme officiel",
        niveau="Licence 1",
        formation_id=iit.id,
        specialite_id=specialite.id,
    )
    db_session.add(programme)
    db_session.flush()

    matiere = Matiere(
        nom="Algorithmique",
        code="ALGO",
        description="Programmation",
        credits=6,
        semestre=1,
        programme_id=programme.id,
    )
    db_session.add(matiere)

    condition_publiee = ConditionAdmission(
        id=uuid4(),
        titre="Baccalauréat scientifique",
        description="Condition officielle",
        type_condition="Diplôme",
        niveau_requis="Bac",
        documents_demandes="Relevé de notes",
        formation_id=iit.id,
        statut=PublicationStatut.PUBLISHED,
        valid_from=valid_from,
        valid_until=valid_until,
    )
    condition_brouillon = ConditionAdmission(
        id=uuid4(),
        titre="Condition secrète",
        formation_id=iit.id,
        statut=PublicationStatut.DRAFT,
    )
    condition_expiree = ConditionAdmission(
        id=uuid4(),
        titre="Condition expirée",
        formation_id=iit.id,
        statut=PublicationStatut.PUBLISHED,
        valid_from=now - timedelta(days=10),
        valid_until=now - timedelta(days=1),
    )
    db_session.add_all([condition_publiee, condition_brouillon, condition_expiree])

    frais_publies = FraisScolarite(
        id=uuid4(),
        formation_id=iit.id,
        montant=5000,
        devise="TND",
        annee_universitaire="2026-2027",
        description="Frais officiels",
        statut=PublicationStatut.PUBLISHED,
        valid_from=valid_from,
        valid_until=valid_until,
    )
    frais_brouillon = FraisScolarite(
        id=uuid4(),
        formation_id=iit.id,
        montant=9999,
        devise="TND",
        annee_universitaire="2026-2027",
        description="Frais secrets",
        statut=PublicationStatut.DRAFT,
    )
    frais_futurs = FraisScolarite(
        id=uuid4(),
        formation_id=iit.id,
        montant=7777,
        devise="TND",
        annee_universitaire="2027-2028",
        description="Frais futurs",
        statut=PublicationStatut.PUBLISHED,
        valid_from=now + timedelta(days=5),
    )
    db_session.add_all([frais_publies, frais_brouillon, frais_futurs])
    db_session.flush()

    modalite_publiee = ModalitePaiement(
        id=uuid4(),
        formation_id=iit.id,
        frais_scolarite_id=frais_publies.id,
        type_paiement="Paiement en 3 fois",
        nombre_tranches=1,
        description="Modalité officielle",
        statut=PublicationStatut.PUBLISHED,
        valid_from=valid_from,
        valid_until=valid_until,
    )
    modalite_brouillon = ModalitePaiement(
        id=uuid4(),
        formation_id=iit.id,
        frais_scolarite_id=frais_publies.id,
        type_paiement="Modalité secrète",
        nombre_tranches=1,
        statut=PublicationStatut.DRAFT,
    )
    db_session.add_all([modalite_publiee, modalite_brouillon])
    db_session.flush()
    db_session.add(
        ModalitePaiementEcheance(
            id=uuid4(), modalite_id=modalite_publiee.id, numero=1, pourcentage=100
        )
    )
    db_session.commit()

    return {
        "iit": iit,
        "isb": isb,
        "specialite": specialite,
        "programme": programme,
        "matiere": matiere,
        "condition_publiee": condition_publiee,
        "frais_publies": frais_publies,
        "modalite_publiee": modalite_publiee,
    }


def _run(
    db_session: Any,
    tool: str,
    arguments: dict[str, Any] | None,
    previous: list[ToolResult] | None = None,
) -> ToolResult:
    return tool_registry.execute(
        tool,
        arguments,
        ToolExecutionContext(db=db_session, previous_results=previous or []),
    )


def _ref(step: int, field: str = "items[0].id") -> dict[str, Any]:
    return {"$from_step": step, "field": field}


def test_tool_registry_exposes_exactly_eight_read_only_tools() -> None:
    assert TOOL_NAMES == (
        "list_formations",
        "get_formation",
        "list_specialites",
        "list_programmes_pedagogiques",
        "list_matieres",
        "list_conditions_admission",
        "list_frais_scolarite",
        "list_modalites_paiement",
    )
    assert all(tool_registry.get_spec(name).read_only is True for name in TOOL_NAMES)


def test_tool_1_list_formations(db_session: Any) -> None:
    _seed(db_session)
    result = _run(db_session, "list_formations", {"etablissement": "IIT"})
    assert result.status is ToolStatus.SUCCESS
    assert len(result.data["items"]) == 1
    item = result.data["items"][0]
    assert set(item) == {"id", "nom", "description", "etablissement"}
    assert item["etablissement"] == "IIT"
    assert "items[0].id" in result.reference_fields


def test_tool_2_get_formation_requires_reference_and_hides_technical_fields(db_session: Any) -> None:
    seed = _seed(db_session)
    first = _run(db_session, "list_formations", {"etablissement": "IIT"})
    result = _run(db_session, "get_formation", {"formation_id": _ref(0)}, [first])

    assert result.status is ToolStatus.SUCCESS
    item = result.data["items"][0]
    assert item["id"] == str(seed["iit"].id)
    # created_at existe dans FormationRead mais jamais dans l'outil candidat.
    assert set(item) == {"id", "nom", "description", "etablissement"}


def test_tool_3_list_specialites(db_session: Any) -> None:
    seed = _seed(db_session)
    first = _run(db_session, "list_formations", {"etablissement": "IIT"})
    result = _run(
        db_session,
        "list_specialites",
        {"formation_id": _ref(0)},
        [first],
    )

    assert result.status is ToolStatus.SUCCESS
    item = result.data["items"][0]
    assert item["id"] == str(seed["specialite"].id)
    assert item["formation_id"] == str(seed["iit"].id)
    assert set(item) == {"id", "nom", "code", "description", "formation_id"}


def test_tool_4_list_programmes_pedagogiques(db_session: Any) -> None:
    seed = _seed(db_session)
    first = _run(db_session, "list_formations", {"etablissement": "IIT"})
    result = _run(
        db_session,
        "list_programmes_pedagogiques",
        {"formation_id": _ref(0)},
        [first],
    )

    assert result.status is ToolStatus.SUCCESS
    item = result.data["items"][0]
    assert item["id"] == str(seed["programme"].id)
    assert item["specialite_id"] == str(seed["specialite"].id)
    assert set(item) == {
        "id",
        "titre",
        "description",
        "niveau",
        "formation_id",
        "specialite_id",
    }


def test_tool_5_list_matieres(db_session: Any) -> None:
    seed = _seed(db_session)
    first = _run(db_session, "list_programmes_pedagogiques", {})
    result = _run(
        db_session,
        "list_matieres",
        {"programme_id": _ref(0), "semestre": 1},
        [first],
    )

    assert result.status is ToolStatus.SUCCESS
    item = result.data["items"][0]
    assert item["id"] == str(seed["matiere"].id)
    assert item["programme_id"] == str(seed["programme"].id)
    assert set(item) == {"id", "nom", "code", "description", "credits", "semestre", "programme_id"}


def test_tool_6_list_conditions_admission_hides_draft_and_expired(db_session: Any) -> None:
    seed = _seed(db_session)
    result = _run(db_session, "list_conditions_admission", {})

    assert result.status is ToolStatus.SUCCESS
    items = result.data["items"]
    assert [item["id"] for item in items] == [str(seed["condition_publiee"].id)]
    item = items[0]
    assert set(item) == {
        "id",
        "titre",
        "description",
        "type_condition",
        "niveau_requis",
        "documents_demandes",
        "formation_id",
    }
    for forbidden_key in ("statut", "valid_from", "valid_until", "published_at", "published_by_id"):
        assert forbidden_key not in item


def test_tool_7_list_frais_scolarite_hides_draft_and_future(db_session: Any) -> None:
    seed = _seed(db_session)
    result = _run(db_session, "list_frais_scolarite", {})

    assert result.status is ToolStatus.SUCCESS
    items = result.data["items"]
    assert [item["id"] for item in items] == [str(seed["frais_publies"].id)]
    item = items[0]
    assert item["montant"] == 5000
    assert set(item) == {
        "id",
        "formation_id",
        "montant",
        "devise",
        "annee_universitaire",
        "description",
    }


def test_tool_8_list_modalites_paiement_hides_draft(db_session: Any) -> None:
    seed = _seed(db_session)
    result = _run(db_session, "list_modalites_paiement", {})

    assert result.status is ToolStatus.SUCCESS
    items = result.data["items"]
    assert [item["id"] for item in items] == [str(seed["modalite_publiee"].id)]
    item = items[0]
    assert item["echeances"][0]["pourcentage"] == 100
    for forbidden_key in ("statut", "valid_from", "valid_until", "published_at", "published_by_id"):
        assert forbidden_key not in item


def test_reference_from_frais_to_modalites_uses_declared_field(db_session: Any) -> None:
    seed = _seed(db_session)
    first = _run(db_session, "list_frais_scolarite", {})
    assert first.status is ToolStatus.SUCCESS

    result = _run(
        db_session,
        "list_modalites_paiement",
        {"frais_scolarite_id": _ref(0, "items[0].id")},
        [first],
    )
    assert result.status is ToolStatus.SUCCESS
    assert result.data["items"][0]["id"] == str(seed["modalite_publiee"].id)


def test_tool_registry_rejects_raw_uuid_and_invalid_arguments(db_session: Any) -> None:
    _seed(db_session)

    raw_uuid = _run(db_session, "get_formation", {"formation_id": str(uuid4())})
    assert raw_uuid.status is ToolStatus.INVALID_ARGUMENTS
    assert raw_uuid.error_code == "TOOL_ARGUMENTS_INVALID"

    extra_field = _run(db_session, "list_formations", {"officiel_uniquement": False})
    assert extra_field.status is ToolStatus.INVALID_ARGUMENTS

    strict_page = _run(db_session, "list_formations", {"page": "1"})
    assert strict_page.status is ToolStatus.INVALID_ARGUMENTS

    negative_amount = _run(db_session, "list_frais_scolarite", {"montant_min": -1})
    assert negative_amount.status is ToolStatus.INVALID_ARGUMENTS


def test_tool_registry_rejects_unknown_and_forbidden_tools(db_session: Any) -> None:
    unknown = _run(db_session, "supprimer_tout", {})
    assert unknown.status is ToolStatus.UNKNOWN_TOOL
    assert unknown.error_code == "UNKNOWN_TOOL"

    for name in ("create_formation", "execute_sql", "admettre_candidat"):
        result = _run(db_session, name, {})
        assert result.status is ToolStatus.FORBIDDEN_TOOL
        assert result.error_code == "FORBIDDEN_TOOL"


def test_tool_registry_reference_security(db_session: Any) -> None:
    _seed(db_session)
    first = _run(db_session, "list_formations", {"etablissement": "IIT"})

    bad_field = _run(db_session, "get_formation", {"formation_id": _ref(0, "items[0].description")}, [first])
    assert bad_field.status is ToolStatus.INVALID_ARGUMENTS
    assert bad_field.error_code == "REFERENCE_FIELD_NOT_ALLOWED"

    bad_index = _run(db_session, "get_formation", {"formation_id": _ref(0, "items[9].id")}, [first])
    assert bad_index.status is ToolStatus.INVALID_ARGUMENTS
    assert bad_index.error_code == "REFERENCE_FIELD_NOT_ALLOWED"

    missing_step = _run(db_session, "get_formation", {"formation_id": _ref(1)}, [first])
    assert missing_step.status is ToolStatus.INVALID_ARGUMENTS
    assert missing_step.error_code == "REFERENCE_STEP_NOT_FOUND"

    failed_source = ToolResult(
        step=0,
        tool="list_formations",
        status=ToolStatus.NO_DATA,
        data={"items": []},
    )
    from_failed = _run(db_session, "get_formation", {"formation_id": _ref(0)}, [failed_source])
    assert from_failed.status is ToolStatus.INVALID_ARGUMENTS
    assert from_failed.error_code == "REFERENCE_SOURCE_NOT_SUCCESS"

    wrong_source = ToolResult(
        step=0,
        tool="list_matieres",
        status=ToolStatus.SUCCESS,
        data={"items": [{"id": str(uuid4())}]},
        reference_fields=["items[0].id"],
    )
    from_wrong_source = _run(
        db_session, "get_formation", {"formation_id": _ref(0)}, [wrong_source]
    )
    assert from_wrong_source.status is ToolStatus.INVALID_ARGUMENTS
    assert from_wrong_source.error_code == "REFERENCE_SOURCE_NOT_ALLOWED"


def test_tool_registry_returns_no_data_for_empty_results(db_session: Any) -> None:
    _seed(db_session)
    result = _run(db_session, "list_formations", {"q": " Formation introuvable XYZ "})
    assert result.status is ToolStatus.NO_DATA
    assert result.data["items"] == []
