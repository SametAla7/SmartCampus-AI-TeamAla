"""Deterministic replies when admissions answers lack source evidence."""

import json
import re


_ADMISSIONS_TERMS = re.compile(
    r"\b(admission|admissions|admit|enter|entry|eligible|eligibility|condition|conditions|"
    r"prerequisite|prerequisites|direct|directly|after|bac|baccalaureate|baccalaur\u00e9at|"
    r"inscription|acc\u00e8s|apr\u00e8s|parcours|licence)\b|"
    r"\u0628\u0643\u0627\u0644\u0648\u0631\u064a\u0627|\u0627\u0644\u0628\u0627\u0643|\u0627\u0644\u0642\u0628\u0648\u0644|\u0627\u0644\u062f\u062e\u0648\u0644",
    re.IGNORECASE,
)
# Aucune règle d'admission n'est codée ici : les seules déclarations autorisées
# proviennent des outils officiels ou des extraits documentaires récupérés.
_ARABIC_SCRIPT = re.compile(r"[\u0600-\u06FF]")
_ARABIZI_TERMS = re.compile(r"\b(chnoua|chnowa|chneya|najem|nejem|bech|wa7ed|wa7dou)\b", re.IGNORECASE)
_FRENCH_TERMS = re.compile(
    r"\b(quels?|quelles|parcours|apr\u00e8s|peux|peut|entrer|conditions|baccalaur\u00e9at|licence)\b",
    re.IGNORECASE,
)
_SPECIALIZATION_LIST_TERMS = re.compile(
    r"\b(speciali[sz]ations?|specialties|tracks)\b|"
    r"sp\u00e9cialit\u00e9s?|\u0627\u0644\u0627\u062e\u062a\u0635\u0627\u0635\u0627\u062a|\u0627\u062e\u062a\u0635\u0627\u0635\u0627\u062a",
    re.IGNORECASE,
)
_INSTITUTION_COMPARISON_TERMS = re.compile(
    r"\b(compare|comparison|difference|differentiate)\b|"
    r"diff\u00e9rence|comparer|\u0627\u0644\u0641\u0631\u0642|\u0645\u0642\u0627\u0631\u0646\u0629",
    re.IGNORECASE,
)


def _language(question: str) -> str:
    if _ARABIC_SCRIPT.search(question):
        return "ar"
    if _ARABIZI_TERMS.search(question):
        return "arabizi"
    if _FRENCH_TERMS.search(question):
        return "fr"
    return "en"


def _institution(question: str, chunks: list[dict]) -> str:
    lowered = question.casefold()
    if "isb" in lowered or any(str(chunk.get("institution", "")).strip().upper() == "ISB" for chunk in chunks):
        return "ISB"
    if "iit" in lowered or any(
        "IIT" in str(chunk.get("institution", "")).upper() for chunk in chunks
    ):
        return "IIT"
    return "l'\u00e9tablissement"


def _unavailable(question: str, chunks: list[dict]) -> str:
    institution = _institution(question, chunks)
    language = _language(question)
    if language == "ar":
        return (
            "\u0627\u0644\u0645\u0639\u0644\u0648\u0645\u0629 \u0647\u0627\u0630\u064a \u0645\u0648\u0634 \u0645\u0648\u062c\u0648\u062f\u0629 \u0641\u064a \u0627\u0644\u0645\u0635\u0627\u062f\u0631 \u0627\u0644\u0645\u062a\u0627\u062d\u0629. "
            f"\u062a\u0648\u0627\u0635\u0644 \u0645\u0639 {institution} \u0628\u0627\u0634 \u062a\u062a\u0623\u0643\u062f \u0645\u0646 \u0627\u0644\u062a\u0641\u0627\u0635\u064a\u0644."
        )
    if language == "arabizi":
        return f"Ma l9itech el ma3louma hedhi fil sources disponibles. Contacte {institution} bech t2akked mel details."
    if language == "fr":
        return f"Je ne trouve pas cette information dans les sources institutionnelles disponibles. Contactez {institution} pour confirmer les details."
    return f"I could not find this information in the available institutional sources. Please contact {institution} to confirm the details."


def _structured_admissions(chunks: list[dict]) -> list[tuple[str, str, str]]:
    results = []
    seen = set()
    for chunk in chunks:
        if chunk.get("chunk_type") != "formation":
            continue
        content = str(chunk.get("content") or "")
        start = content.find("{")
        if start < 0:
            continue
        try:
            record = json.loads(content[start:])
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(record, dict):
            continue
        name = record.get("name")
        admission = record.get("admission") or record.get("prerequisites")
        institution = chunk.get("institution")
        if isinstance(name, str) and isinstance(admission, str) and admission.strip() and name not in seen:
            seen.add(name)
            results.append((str(institution or ""), name.strip(), admission.strip()))
    return results


def _specializations(chunks: list[dict]) -> list[tuple[str, str, str]]:
    results = []
    seen = set()
    for chunk in chunks:
        if chunk.get("chunk_type") not in {"specialization", "specializations"}:
            continue
        content = str(chunk.get("content") or "")
        start = content.find("{")
        record = None
        if start >= 0:
            try:
                record = json.loads(content[start:])
            except (json.JSONDecodeError, TypeError):
                pass
        if isinstance(record, dict):
            code, name = record.get("code"), record.get("name")
        else:
            element_match = re.search(r"(?im)^\s*(?:\u00c9l\u00e9ment|Element):\s*(.+)$", content)
            if not element_match:
                continue
            name = element_match.group(1).strip()
            code = name if re.fullmatch(r"[A-Z0-9]{2,8}", name) else None
        if not isinstance(name, str) or not name.strip():
            continue
        code = code.strip() if isinstance(code, str) and code.strip() else ""
        identity = (code, name.strip())
        if identity in seen:
            continue
        seen.add(identity)
        results.append((code, name.strip(), str(chunk.get("institution") or "")))
    return results


def _specialization_answer(question: str, chunks: list[dict]) -> str:
    records = _specializations(chunks)
    if not records:
        return _unavailable(question, chunks)
    language = _language(question)
    institution = _institution(question, chunks)
    lines = [f"{code} - {name}" if code and code != name else name for code, name, _ in records]
    if language == "fr":
        intro = f"Les sources disponibles listent ces sp\u00e9cialit\u00e9s pour {institution} :"
        suffix = "Le chunk MP2 ne contient pas de nom ni de description suppl\u00e9mentaire." if any(line == "MP2" for line in lines) else ""
    elif language == "ar":
        intro = f"\u0641\u064a {institution} \u0644\u0642\u064a\u062a \u0641\u064a \u0627\u0644\u0645\u0635\u0627\u062f\u0631 \u0627\u0644\u0627\u062e\u062a\u0635\u0627\u0635\u0627\u062a \u0647\u0627\u0630\u0645\u0627:"
        suffix = "MP2 \u0645\u0630\u0643\u0648\u0631 \u0643\u0631\u0645\u0632 \u0641\u0642\u0637\u060c \u0645\u0646 \u063a\u064a\u0631 \u0627\u0633\u0645 \u0623\u0648 \u0648\u0635\u0641." if any(line == "MP2" for line in lines) else ""
    elif language == "arabizi":
        intro = f"Fi {institution}, el sources ydhakrou el specialites hedhom:"
        suffix = "MP2 madkour ka code bark, bla esm wala wasf." if any(line == "MP2" for line in lines) else ""
    else:
        intro = f"The available sources list these specializations for {institution}:"
        suffix = "The MP2 chunk contains no additional name or description." if any(line == "MP2" for line in lines) else ""
    return "\n".join([intro, *(f"- {line}" for line in lines), *([suffix] if suffix else [])])


def _institution_comparison_answer(question: str, chunks: list[dict]) -> str | None:
    names = {}
    for chunk in chunks:
        if chunk.get("chunk_type") != "institution":
            continue
        institution = str(chunk.get("institution") or "")
        content = str(chunk.get("content") or "")
        start = content.find("{")
        if start >= 0:
            try:
                record = json.loads(content[start:])
            except (json.JSONDecodeError, TypeError):
                record = None
            if isinstance(record, dict) and isinstance(record.get("institution"), str):
                institution = record["institution"]
        if "IIT" in institution.upper():
            names["IIT"] = institution
        elif "ISB" in institution.upper():
            names["ISB"] = institution
    if set(names) != {"IIT", "ISB"}:
        return None
    language = _language(question)
    if language == "fr":
        return (
            f"Les sources identifient l'IIT comme {names['IIT']} et l'ISB comme {names['ISB']}. "
            "Elles ne decrivent pas leurs domaines d'etudes ni leurs differences pedagogiques; je ne peux donc pas les comparer sur ces points. "
            "Contactez chaque etablissement pour les details des formations."
        )
    if language == "ar":
        return (
            f"\u0627\u0644\u0645\u0635\u0627\u062f\u0631 \u062a\u0639\u0631\u0651\u0641 IIT \u0628\u0640 {names['IIT']} \u0648 ISB \u0628\u0640 {names['ISB']}. "
            "\u0627\u0644\u0645\u0635\u0627\u062f\u0631 \u0645\u0627 \u062a\u0648\u0635\u0641\u0634 \u0645\u062c\u0627\u0644\u0627\u062a \u0627\u0644\u062f\u0631\u0627\u0633\u0629 \u0648\u0644\u0627 \u0627\u0644\u0641\u0631\u0648\u0642 \u0628\u064a\u0646\u0647\u0645; \u062a\u0648\u0627\u0635\u0644 \u0645\u0639\u0627\u0647\u0645 \u0644\u062a\u0641\u0627\u0635\u064a\u0644 \u0627\u0644\u062a\u0643\u0648\u064a\u0646\u0627\u062a."
        )
    return (
        f"The available sources identify IIT as {names['IIT']} and ISB as {names['ISB']}. "
        "They do not describe the schools' academic focus or explain their differences, so I cannot compare those points from the available information. "
        "Please contact each institution for program details."
    )


def maybe_answer_without_model(question: str, chunks: list[dict]) -> str | None:
    """Return only answers derived from retrieved sources, never from memory."""
    if not chunks:
        return _unavailable(question, chunks)
    if _SPECIALIZATION_LIST_TERMS.search(question):
        return _specialization_answer(question, chunks)
    if _INSTITUTION_COMPARISON_TERMS.search(question) and "iit" in question.casefold() and "isb" in question.casefold():
        comparison = _institution_comparison_answer(question, chunks)
        if comparison:
            return comparison
    if not _ADMISSIONS_TERMS.search(question):
        return None
    records = _structured_admissions(chunks)
    if not records:
        return _unavailable(question, chunks)
    language = _language(question)
    # Aucune règle institutionnelle n'est ajoutée : seule la valeur sourcée est restituée.
    if language == "fr":
        lines = [f"{name} ({institution}) : condition indiqu\u00e9e dans les sources : {admission}." for institution, name, admission in records]
    elif language == "ar":
        lines = [f"{name} ({institution}): \u0634\u0631\u0648\u0637 \u0627\u0644\u0642\u0628\u0648\u0644 \u0627\u0644\u0645\u0630\u0643\u0648\u0631\u0629 \u0641\u064a \u0627\u0644\u0645\u0635\u0627\u062f\u0631: {admission}" for institution, name, admission in records]
    elif language == "arabizi":
        lines = [f"{name} ({institution}): el source ydhakker: {admission}" for institution, name, admission in records]
    else:
        lines = [f"{name} ({institution}): the retrieved source lists this admission condition: {admission}." for institution, name, admission in records]
    return "\n".join(lines)