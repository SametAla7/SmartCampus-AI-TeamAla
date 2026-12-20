"""Routage déterministe avant tout appel LLM.

Ce module ne consulte ni le registre d'outils ni le modèle. Il décide
uniquement si la question doit emprunter le pipeline existant ou le pipeline
agentique. Les questions d'information sur les conditions d'admission, les
frais et les modalités de paiement sont explicitement routées vers l'agent.
"""

from __future__ import annotations

import re
from enum import Enum

from app.services.agent_policy import human_approval_reason


class AgentRoute(str, Enum):
    """Route déterministe choisie pour une question."""

    EXISTING = "EXISTING"
    AGENT = "AGENT"
    HUMAN_APPROVAL = "HUMAN_APPROVAL"
    CLARIFICATION = "CLARIFICATION"


_GREETINGS = re.compile(
    r"(?i)(?:^|\b)(?:bonjour|bonsoir|salut|coucou|hello|hi|hey|salam|assalam|"
    r"مرحبا|السلام|أهلا|good morning|good evening|merci|au revoir|"
    r"comment (?:ça|ca) va|comment allez[-\s]?vous)\b"
)

# Termes déclenchant une consultation des outils métier lecture seule.
_BUSINESS = re.compile(
    r"(?i)\b(?:formations?|parcours|sp[ée]cialit[ée]s?|programmes?|p[ée]dagogique|"
    r"mati[èe]res?|admission|admis|conditions?|frais|scolarit[ée]|paiement|"
    r"modalit[ée]s?|[ée]ch[ée]ances?|dipl[oô]mes?|licence|master|ing[ée]nieur|"
    r"glid|sdia|iit|isb|bourses?|tarifs?|co[uû]ts?|montant|"
    r"documents? demand[ée]s?|pr[ée]requis|niveau d['’]?[ée]tude)\b"
)

# Demandes trop vagues pour identifier un outil, sans terme métier.
_VAGUE = re.compile(
    r"(?i)(?:parle[-\s]?moi|donne[-\s]?moi|montre[-\s]?moi|dis[-\s]?moi|"
    r"(?:je veux|j['’]aimerais|je voudrais) (?:savoir|conna[îi]tre|des infos)|"
    r"informations?|d[ée]tails?|renseignements?|quelque chose|"
    r"(?:ça|cela|ceci|tout|n['’]importe quoi))"
)


def route_question(question: str) -> AgentRoute:
    """Retourne la route déterministe pour une question donnée."""
    text = (question or "").strip()
    if not text:
        return AgentRoute.EXISTING

    # 1. Sécurité : une opération sensible est bloquée avant tout modèle.
    if human_approval_reason(text) is not None:
        return AgentRoute.HUMAN_APPROVAL

    # 2. Toute question d'information métier est routée vers l'agent, même si
    #    elle contient aussi une formule de politesse.
    if _BUSINESS.search(text):
        return AgentRoute.AGENT

    # 3. Salutations et conversations générales : pipeline existant uniquement.
    if _GREETINGS.search(text):
        return AgentRoute.EXISTING

    # 4. Demande vague sans terme métier : clarification sans outil.
    if _VAGUE.search(text):
        return AgentRoute.CLARIFICATION

    return AgentRoute.EXISTING
