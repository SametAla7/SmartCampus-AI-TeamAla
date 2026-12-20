"""Donnees officielles destinees a l'agent IA.

Ce service ne lit que des informations publiques :
- formations et programmes pedagogiques (structures academiques) ;
- conditions d'admission, frais et modalites PUBLISHED et actuellement valides.

Aucune donnee DRAFT, ARCHIVEE ou hors periode de validite ne doit sortir de ce module.
"""

from datetime import datetime

from app.db.session import Session
from app.models.condition_admission import ConditionAdmission
from app.models.frais_scolarite import FraisScolarite
from app.models.modalite_paiement import ModalitePaiement
from app.models.parcours import Parcours
from app.models.programme_pedagogique import ProgrammePedagogique
from app.services.publication_service import apply_official_visibility_filter

MAX_PAR_SECTION = 50


def _fmt(value: object) -> str:
    if value is None:
        return "non precise"
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value).strip() or "non precise"


def build_official_context(db: Session, *, now: datetime | None = None) -> str:
    """Construit un contexte compact, officiel et sans donnee brouillon/expiree."""
    lines: list[str] = ["Donnees officielles SmartCampus (uniquement publiees et valides) :"]

    formations = db.query(Parcours).order_by(Parcours.nom).limit(MAX_PAR_SECTION + 1).all()
    formations_truncated = len(formations) > MAX_PAR_SECTION
    formations = formations[:MAX_PAR_SECTION]
    lines.append("Formations :")
    for formation in formations:
        lines.append(
            f"- {formation.nom} ({_fmt(formation.etablissement)}) : {_fmt(formation.description)}"
        )
    if not formations:
        lines.append("- aucune formation disponible")
    if formations_truncated:
        lines.append(f"- [TRONQUE] {MAX_PAR_SECTION} formations transmises ; d'autres existent.")

    programmes = (
        db.query(ProgrammePedagogique).order_by(ProgrammePedagogique.titre).limit(MAX_PAR_SECTION + 1).all()
    )
    programmes_truncated = len(programmes) > MAX_PAR_SECTION
    programmes = programmes[:MAX_PAR_SECTION]
    lines.append("Programmes pedagogiques :")
    for programme in programmes:
        formation_nom = _fmt(programme.formation.nom if programme.formation else None)
        lines.append(
            f"- {programme.titre} | formation={formation_nom} | niveau={_fmt(programme.niveau)}"
        )
    if not programmes:
        lines.append("- aucun programme disponible")
    if programmes_truncated:
        lines.append(f"- [TRONQUE] {MAX_PAR_SECTION} programmes transmis ; d'autres existent.")

    conditions = (
        apply_official_visibility_filter(db.query(ConditionAdmission), ConditionAdmission, now=now)
        .order_by(ConditionAdmission.titre)
        .limit(MAX_PAR_SECTION + 1)
        .all()
    )
    conditions_truncated = len(conditions) > MAX_PAR_SECTION
    conditions = conditions[:MAX_PAR_SECTION]
    lines.append("Conditions d'admission publiees et valides :")
    for condition in conditions:
        formation_nom = _fmt(condition.formation.nom if condition.formation else None)
        lines.append(
            f"- {condition.titre} | formation={formation_nom} | type={_fmt(condition.type_condition)} "
            f"| niveau={_fmt(condition.niveau_requis)} | documents={_fmt(condition.documents_demandes)} "
            f"| validite={_fmt(condition.valid_from)}..{_fmt(condition.valid_until)}"
        )
    if not conditions:
        lines.append("- aucune condition d'admission valide disponible")
    if conditions_truncated:
        lines.append(f"- [TRONQUE] {MAX_PAR_SECTION} conditions transmises ; d'autres existent.")

    frais_list = (
        apply_official_visibility_filter(db.query(FraisScolarite), FraisScolarite, now=now)
        .order_by(FraisScolarite.annee_universitaire, FraisScolarite.montant)
        .limit(MAX_PAR_SECTION + 1)
        .all()
    )
    frais_truncated = len(frais_list) > MAX_PAR_SECTION
    frais_list = frais_list[:MAX_PAR_SECTION]
    lines.append("Frais de scolarite publies et valides :")
    for frais in frais_list:
        formation_nom = _fmt(frais.formation.nom if frais.formation else None)
        lines.append(
            f"- {formation_nom} | {frais.annee_universitaire} | {frais.montant} {frais.devise} "
            f"| {_fmt(frais.description)} | validite={_fmt(frais.valid_from)}..{_fmt(frais.valid_until)}"
        )
    if not frais_list:
        lines.append("- aucun frais de scolarite valide disponible")
    if frais_truncated:
        lines.append(f"- [TRONQUE] {MAX_PAR_SECTION} frais transmis ; d'autres existent.")

    modalites = (
        apply_official_visibility_filter(db.query(ModalitePaiement), ModalitePaiement, now=now)
        .order_by(ModalitePaiement.type_paiement)
        .limit(MAX_PAR_SECTION + 1)
        .all()
    )
    modalites_truncated = len(modalites) > MAX_PAR_SECTION
    modalites = modalites[:MAX_PAR_SECTION]
    lines.append("Modalites de paiement publiees et valides :")
    for modalite in modalites:
        formation_nom = _fmt(modalite.formation.nom if modalite.formation else None)
        echeances = ", ".join(
            f"#{e.numero}:{_fmt(e.montant)}/{_fmt(e.pourcentage)}%" for e in modalite.echeances
        ) or "aucune"
        lines.append(
            f"- {modalite.type_paiement} | formation={formation_nom} | tranches={modalite.nombre_tranches} "
            f"| echeances={echeances} | {_fmt(modalite.description)} "
            f"| validite={_fmt(modalite.valid_from)}..{_fmt(modalite.valid_until)}"
        )
    if not modalites:
        lines.append("- aucune modalite de paiement valide disponible")
    if modalites_truncated:
        lines.append(f"- [TRONQUE] {MAX_PAR_SECTION} modalites transmises ; d'autres existent.")

    return "\n".join(lines)
