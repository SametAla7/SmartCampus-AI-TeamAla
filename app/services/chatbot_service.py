"""Service - Chatbot (integration LLM / RAG preparee, non operationnelle par defaut)."""

import json
import time
import urllib.request

from app.core.config import settings
from app.core.errors import service_unavailable
from app.db.session import Session
from app.models.conversation import Conversation


class ChatbotNotConfiguredError(Exception):
    """Le chatbot n'est pas encore configure (provider LLM / RAG indisponible)."""


CONSIGNE_DERJA = (
    "انت مساعد توجيه في SmartCampus. جاوب كان بالدارجة التونسية وبالحروف العربية، في زوز جمل. "
    "المسارات الموجودة: Genie Informatique في IIT، و Finance et Comptabilite في ISB. ما تخترعش معلومات. "
    "مثال: السؤال: نحب نقرا المالية. الجواب: مليح برشا، تنجم تشوف مسار Finance et Comptabilite في ISB. شنوة يهمك فيه أكثر؟ "
    "توا جاوب على هذا السؤال:"
)


def is_chatbot_configured() -> bool:
    return bool(settings.CHATBOT_ENABLED and settings.CHATBOT_PROVIDER and settings.CHATBOT_API_KEY)


def generate_reply(conversation: Conversation, contenu: str) -> str:
    """Genere une reponse du chatbot.

    Ne simule JAMAIS une reponse : si aucun provider LLM ni systeme RAG n'est
    configure, une erreur explicite est renvoyee au client.
    """
    if not is_chatbot_configured():
        raise service_unavailable("CHATBOT_NOT_CONFIGURED", "Le chatbot n'est pas configure pour le moment.")
    if settings.CHATBOT_PROVIDER != "colab" or not settings.CHATBOT_URL:
        raise service_unavailable("CHATBOT_NOT_CONFIGURED", "Fournisseur du chatbot non pris en charge.")
    try:
        return _ask_colab(f"{CONSIGNE_DERJA}\n\n{contenu}")
    except (OSError, ValueError, KeyError) as exc:
        raise service_unavailable("CHATBOT_UNAVAILABLE", "Le modele ne repond pas pour le moment.") from exc


def _call(path: str, payload: dict | None = None) -> dict:
    request = urllib.request.Request(
        settings.CHATBOT_URL.rstrip("/") + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Authorization": f"Bearer {settings.CHATBOT_API_KEY}",
            "Content-Type": "application/json",
            "User-Agent": "SmartCampus",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def _ask_colab(question: str) -> str:
    """Envoie la question puis attend la reponse (le modele sur CPU est lent)."""
    job = _call("/ask", {"question": question})["id"]
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        time.sleep(3)
        result = _call(f"/result/{job}")
        if result.get("error"):
            raise ValueError(result["error"])
        if result.get("answer") is not None:
            return result["answer"]
    raise TimeoutError("Delai depasse")
