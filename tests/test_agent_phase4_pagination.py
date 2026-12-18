"""Phase 4 - pagination, résultats partiels et troncatures explicites."""

from typing import Any

from app.models.parcours import Parcours, ParcoursEtablissement
from app.schemas.tool_calling import (
    PaginationMetadata,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
    TruncationMetadata,
)
from app.services.grounded_answer_validator import grounded_answer_validator as validator
from app.services.official_data_service import MAX_PAR_SECTION, build_official_context
from app.services.tool_prompt_builder import MAX_TOOL_CALLS, tool_prompt_builder
from app.services.tool_registry import TOOL_NAMES, tool_registry
from app.services.tool_result_formatter import tool_result_formatter as formatter


def _result(
    *,
    names: list[str],
    page: int = 1,
    limit: int = 20,
    total: int | None = None,
    complete: bool | None = None,
    has_more: bool | None = None,
    truncation: TruncationMetadata | None = None,
) -> ToolResult:
    if complete is None:
        complete = total is not None and ((page - 1) * limit + len(names)) >= total
    if has_more is None and total is not None:
        has_more = (page * limit) < total
    return ToolResult(
        step=1,
        tool="list_formations",
        status=ToolStatus.SUCCESS,
        data={"items": [{"nom": name} for name in names]},
        reference_fields=[f"items[{index}].id" for index in range(len(names))],
        pagination=PaginationMetadata(
            page=page,
            limit=limit,
            total=total,
            returned=len(names),
            has_more=has_more,
            complete=complete,
        ),
        truncation=truncation,
    )


def _run(db_session: Any, arguments: dict[str, Any]) -> ToolResult:
    return tool_registry.execute(
        "list_formations",
        arguments,
        ToolExecutionContext(db=db_session, previous_results=[]),
    )


def test_complete_list_is_identified_when_backend_confirms_it() -> None:
    result = _result(names=["Informatique", "Business"], total=2)
    assert result.pagination is not None
    assert result.pagination.complete is True
    assert formatter.human_status_note([result]) == ""
    assert validator.is_grounded(
        "Voici les formations : Informatique et Business.",
        authorized=[result],
    )


def test_partial_list_is_signaled() -> None:
    result = _result(names=["Informatique"], total=100)
    note = formatter.human_status_note([result])
    assert "partielle" in note
    validation = validator.validate(
        "Voici la liste complète des formations.",
        authorized=[result],
    )
    assert validation.accepted is False
    assert validation.reason == "COMPLETENESS_CLAIM_ON_PARTIAL"


def test_pagination_across_pages_has_no_duplicate(db_session: Any) -> None:
    for index in range(25):
        db_session.add(
            Parcours(
                nom=f"Formation page {index:02d}",
                description="Pagination test",
                etablissement=ParcoursEtablissement.IIT,
            )
        )
    db_session.commit()

    first = _run(db_session, {"page": 1, "limit": 20})
    second = _run(db_session, {"page": 2, "limit": 20})
    first_names = [item["nom"] for item in first.data["items"]]
    second_names = [item["nom"] for item in second.data["items"]]

    assert len(first_names) == 20
    assert len(second_names) == 5
    assert not set(first_names) & set(second_names)
    assert first.pagination is not None and second.pagination is not None
    assert first.pagination.total == second.pagination.total == 25
    assert first.pagination.has_more is True
    assert second.pagination.has_more is False
    assert second.pagination.complete is True


def test_total_is_shown_only_when_backend_provides_it() -> None:
    with_total = _result(names=["Informatique"], total=100)
    without_total = _result(names=["Informatique"], total=None, complete=False)

    with_text = formatter.format_for_final_answer([with_total])
    without_text = formatter.format_for_final_answer([without_total])
    assert '"total_fourni_par_backend": 100' in with_text
    assert '"total": "non_fourni"' in without_text

    validation = validator.validate(
        "Il y a 100 formations disponibles.",
        authorized=[without_total],
    )
    assert validation.accepted is False
    assert validation.reason == "TOTAL_NOT_PROVIDED"


def test_technical_truncation_is_explicitly_flagged() -> None:
    result = _result(
        names=[f"Formation {index:02d} " + "x" * 200 for index in range(20)],
        total=100,
    )
    text, annotated = formatter.prepare_final_answer([result])
    assert "[TRONQUE_TEXTE]" in text
    assert annotated[0].truncation is not None
    assert annotated[0].truncation.characters_omitted > 0
    assert "tronquée" in formatter.human_status_note(annotated)


def test_empty_list_is_distinguished_from_api_error() -> None:
    empty = ToolResult(
        step=1,
        tool="list_formations",
        status=ToolStatus.NO_DATA,
        data={"items": []},
        pagination=PaginationMetadata(page=1, limit=20, total=0, returned=0, complete=True, has_more=False),
    )
    error = ToolResult(
        step=2,
        tool="list_formations",
        status=ToolStatus.EXECUTION_ERROR,
        error_code="TOOL_EXECUTION_ERROR",
    )
    chat = formatter.format_for_chatbot([empty, error])
    first, second = chat["tool_results"]
    assert first["status"] == "NO_DATA"
    assert "Aucune donnée" in first["message"]
    assert second["status"] == "EXECUTION_ERROR"
    assert "message" not in second
    assert formatter.human_status_note([empty, error]) == ""


def test_twenty_results_are_not_presented_as_one_hundred() -> None:
    result = _result(names=[f"Formation {index:02d}" for index in range(20)], total=100)
    text, annotated = formatter.prepare_final_answer([result])
    assert '"etat": "PARTIEL"' in text
    assert '"total_fourni_par_backend": 100' in text

    validation = validator.validate(
        "Voici les 100 formations disponibles.",
        authorized=annotated,
    )
    assert validation.accepted is False
    assert validation.reason == "PARTIAL_LIST_PRESENTED_AS_FULL"


def test_tool_call_limit_and_eight_read_only_tools_are_preserved() -> None:
    assert MAX_TOOL_CALLS == 2
    assert len(TOOL_NAMES) == 8
    prompt = tool_prompt_builder.build_decision_prompt("Question ?")
    assert "Maximum 2 outils au total" in prompt
    assert "has_more=true" in prompt


def test_provenance_is_preserved_and_not_confused() -> None:
    result = _result(names=["Informatique"], total=1)
    chat = formatter.format_for_chatbot([result])
    assert chat["tool_results"][0]["provenance"] == "api"

    chunks = [{"content": "Informatique", "institution": "IIT", "source_file": "doc.txt"}]
    assert validator.validate(
        "Selon l'API, Informatique.",
        chunks=chunks,
    ).reason == "API_CLAIM_WITHOUT_API_DATA"
    assert validator.is_grounded(
        "Selon le document, Informatique.",
        chunks=chunks,
    )


def test_official_context_marks_truncated_sections(db_session: Any) -> None:
    for index in range(MAX_PAR_SECTION + 2):
        db_session.add(
            Parcours(
                nom=f"Formation contexte {index:02d}",
                description="Troncature contexte officiel",
                etablissement=ParcoursEtablissement.IIT,
            )
        )
    db_session.commit()

    context = build_official_context(db_session)
    assert "[TRONQUE]" in context
    assert f"{MAX_PAR_SECTION} formations transmises ; d'autres existent." in context


def test_validator_remains_compatible_with_new_metadata() -> None:
    result = _result(
        names=["Informatique"],
        total=100,
        truncation=TruncationMetadata(items_omitted=5, sections=["contexte_final"]),
    )
    assert validator.is_grounded(
        "La liste est partielle et la réponse est tronquée : Informatique.",
        authorized=[result],
    )
    assert validator.validate(
        "Liste complète : Informatique.",
        authorized=[result],
    ).reason == "COMPLETENESS_CLAIM_ON_PARTIAL"
