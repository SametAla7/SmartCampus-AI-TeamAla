"""Tests - Contexte officiel expose a l'agent IA (sans brouillons/expires)."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.models.condition_admission import ConditionAdmission
from app.models.frais_scolarite import FraisScolarite
from app.models.modalite_paiement import ModalitePaiement, ModalitePaiementEcheance
from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.publication import PublicationStatut
from app.services.official_data_service import build_official_context


def test_build_official_context_excludes_draft_and_expired(db_session):
    now = datetime.now(timezone.utc)
    formation = Parcours(nom="Formation Officielle", description="Desc", etablissement=ParcoursEtablissement.IIT)
    db_session.add(formation)
    db_session.flush()

    db_session.add_all([
        ConditionAdmission(
            id=uuid4(), titre="Cond Publiee", formation_id=formation.id,
            statut=PublicationStatut.PUBLISHED, valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1),
        ),
        ConditionAdmission(
            id=uuid4(), titre="Cond Brouillon", formation_id=formation.id,
            statut=PublicationStatut.DRAFT,
        ),
        ConditionAdmission(
            id=uuid4(), titre="Cond Expiree", formation_id=formation.id,
            statut=PublicationStatut.PUBLISHED, valid_from=now - timedelta(days=10), valid_until=now - timedelta(days=1),
        ),
    ])

    frais_pub = FraisScolarite(
        id=uuid4(), formation_id=formation.id, montant=5000, devise="TND", annee_universitaire="2026/2027",
        statut=PublicationStatut.PUBLISHED, valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1),
    )
    frais_draft = FraisScolarite(
        id=uuid4(), formation_id=formation.id, montant=9999, devise="TND", annee_universitaire="2026/2027",
        statut=PublicationStatut.DRAFT,
    )
    db_session.add_all([frais_pub, frais_draft])
    db_session.flush()

    mod_pub = ModalitePaiement(
        id=uuid4(), formation_id=formation.id, frais_scolarite_id=frais_pub.id,
        type_paiement="3 fois", nombre_tranches=1, statut=PublicationStatut.PUBLISHED,
        valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1),
    )
    mod_draft = ModalitePaiement(
        id=uuid4(), formation_id=formation.id, frais_scolarite_id=frais_pub.id,
        type_paiement="Draft secret", nombre_tranches=1, statut=PublicationStatut.DRAFT,
    )
    db_session.add_all([mod_pub, mod_draft])
    db_session.flush()
    db_session.add(ModalitePaiementEcheance(id=uuid4(), modalite_id=mod_pub.id, numero=1, pourcentage=100))
    db_session.commit()

    ctx = build_official_context(db_session, now=now)

    assert "Cond Publiee" in ctx
    assert "Cond Brouillon" not in ctx
    assert "Cond Expiree" not in ctx
    assert "5000" in ctx
    assert "9999" not in ctx
    assert "3 fois" in ctx
    assert "Draft secret" not in ctx
    assert "Aucune information officielle valide" not in ctx


def test_build_official_context_reports_absence_when_no_valid_data(db_session):
    ctx = build_official_context(db_session)
    assert "aucune condition d'admission valide disponible" in ctx
    assert "aucun frais de scolarite valide disponible" in ctx
    assert "aucune modalite de paiement valide disponible" in ctx
