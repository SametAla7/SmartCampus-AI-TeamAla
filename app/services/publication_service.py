"""Logique centralisee de publication et de validite des informations officielles."""

from datetime import datetime, timezone

from sqlalchemy import or_

from app.core.errors import bad_request
from app.models.publication import PublicationStatut


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc_datetime(value: datetime | None, *, field: str = "date") -> datetime | None:
    """Normalise une date en UTC aware ; une date naive est interpretee comme UTC."""
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise bad_request("INVALID_DATETIME", f"{field} doit etre une date valide.")
    try:
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        raise bad_request("INVALID_DATETIME", f"{field} doit etre une date valide.")


def ensure_valid_period(
    valid_from: datetime | None, valid_until: datetime | None
) -> tuple[datetime | None, datetime | None]:
    """Valide la periode et retourne les deux bornes normalisees en UTC aware."""
    valid_from_utc = ensure_utc_datetime(valid_from, field="valid_from")
    valid_until_utc = ensure_utc_datetime(valid_until, field="valid_until")
    if (
        valid_from_utc is not None
        and valid_until_utc is not None
        and valid_until_utc < valid_from_utc
    ):
        raise bad_request(
            "INVALID_VALIDITY_PERIOD",
            "La date de fin de validite doit etre posterieure ou egale a la date de debut.",
        )
    return valid_from_utc, valid_until_utc


def is_currently_valid(
    valid_from: datetime | None, valid_until: datetime | None, *, now: datetime | None = None
) -> bool:
    now_utc = ensure_utc_datetime(now, field="now") or utc_now()
    valid_from_utc, valid_until_utc = ensure_valid_period(valid_from, valid_until)
    if valid_from_utc is not None and valid_from_utc > now_utc:
        return False
    if valid_until_utc is not None and valid_until_utc < now_utc:
        return False
    return True


def is_officially_visible(
    statut: PublicationStatut | str,
    valid_from: datetime | None,
    valid_until: datetime | None,
    *,
    now: datetime | None = None,
) -> bool:
    status_value = statut.value if isinstance(statut, PublicationStatut) else str(statut)
    if status_value != PublicationStatut.PUBLISHED.value:
        return False
    return is_currently_valid(valid_from, valid_until, now=now)


def apply_official_visibility_filter(query, model, *, now: datetime | None = None):
    """Filtre les enregistrements officiellement publies et actuellement valides."""
    now_utc = ensure_utc_datetime(now, field="now") or utc_now()
    return query.filter(
        model.statut == PublicationStatut.PUBLISHED,
        or_(model.valid_from.is_(None), model.valid_from <= now_utc),
        or_(model.valid_until.is_(None), model.valid_until >= now_utc),
    )


def normalize_publication_fields(
    *,
    statut: PublicationStatut | str,
    valid_from: datetime | None,
    valid_until: datetime | None,
    published_at: datetime | None,
    existing_published_at: datetime | None = None,
) -> dict:
    valid_from_utc, valid_until_utc = ensure_valid_period(valid_from, valid_until)
    status_value = PublicationStatut(statut.value if isinstance(statut, PublicationStatut) else statut)
    published_at_utc = ensure_utc_datetime(published_at, field="published_at")
    existing_published_at_utc = ensure_utc_datetime(existing_published_at, field="published_at")

    resolved_published_at = published_at_utc
    if status_value == PublicationStatut.PUBLISHED and resolved_published_at is None:
        resolved_published_at = existing_published_at_utc or utc_now()
    if status_value != PublicationStatut.PUBLISHED and published_at is None:
        # keep existing published_at if any (historical trace), but don't force
        resolved_published_at = existing_published_at_utc

    return {
        "statut": status_value,
        "valid_from": valid_from_utc,
        "valid_until": valid_until_utc,
        "published_at": resolved_published_at,
    }
