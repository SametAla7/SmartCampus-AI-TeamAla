"""Règles déterministes de validation humaine, appliquées par le backend.

Ces règles ne dépendent pas du modèle : une demande portant sur une décision
d'admission, une inscription ou une opération sensible est bloquée avant même
que l'orchestrateur ne consulte le LLM. Les questions d'information
(« quelles sont les conditions d'admission ? ») ne déclenchent pas ces règles.
"""

from __future__ import annotations

import re

HUMAN_APPROVAL_MESSAGE = (
    "Cette demande porte sur une décision ou une opération sensible : "
    "une validation humaine est requise avant toute action."
)

_SENSITIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\badmets?\b|\badmettre\b", re.IGNORECASE),
    re.compile(r"\bd[eé]cision\b[^.?!]{0,40}\badmission\b", re.IGNORECASE),
    re.compile(r"\bprends?\b[^.?!]{0,30}\bd[eé]cision\b", re.IGNORECASE),
    re.compile(r"\baccepter\b[^.?!]{0,40}\b(candidature|dossier|inscription)\b", re.IGNORECASE),
    re.compile(r"\brefuser\b[^.?!]{0,40}\b(candidature|dossier|inscription)\b", re.IGNORECASE),
    re.compile(r"\brejeter\b[^.?!]{0,40}\b(candidature|dossier|inscription)\b", re.IGNORECASE),
    re.compile(r"\bvalid(er|e|es|ons|ez)\b[^.?!]{0,40}\b(candidature|dossier|admission|inscription)\b", re.IGNORECASE),
    re.compile(r"\bpr[eé]inscri[a-z]*\b|\binscri(re|s|vons|vez)\b", re.IGNORECASE),
    re.compile(r"\bpayer\b|\bpaye[rz]?\b|\beffectuer\b[^.?!]{0,30}\bpaiement\b", re.IGNORECASE),
    re.compile(r"\bd[eé]bloquer\b|\bpublier\b|\bpublie\b", re.IGNORECASE),
    re.compile(r"\bmodifier\b|\bmodifie\b|\bsupprimer\b|\bsupprime\b", re.IGNORECASE),
    re.compile(r"\baccorder\b|\baccorde\b|\boctroyer\b|\boctroie\b", re.IGNORECASE),
)


def human_approval_reason(question: str) -> str | None:
    """Retourne un motif si la question exige une validation humaine."""
    if not isinstance(question, str):
        return None
    for pattern in _SENSITIVE_PATTERNS:
        if pattern.search(question):
            return HUMAN_APPROVAL_MESSAGE
    return None
