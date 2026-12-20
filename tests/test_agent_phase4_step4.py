"""Tests Phase 4.4 - confirmation explicite des actions sensibles."""

import logging
import re
import secrets
import threading
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.user import UserRole
from app.schemas.agent_security import AgentPrincipal
from app.schemas.tool_calling import (
    AgentDecision,
    AgentRunStatus,
    ToolResult,
    ToolStatus,
)
from app.services import agent_chat, chatbot_service
from app.services.action_confirmation import (
    CONFIRMATION_ALREADY_USED,
    CONFIRMATION_BINDING_MISMATCH,
    CONFIRMATION_CANCELLED,
    CONFIRMATION_EXPIRED,
    CONFIRMATION_INVALID_NONCE,
    CONFIRMATION_MISSING,
    ActionConfirmationService,
    ConfirmationGrant,
    ConfirmationResultStatus,
    ConfirmationState,
)
from app.services.agent_idempotency import (
    IDEMPOTENT_ACTIONS,
    AgentIdempotencyGuard,
    compute_fingerprint,
)
from app.services.agent_orchestrator import AgentOrchestrator
from app.services.agent_permission_policy import (
    ALLOWED_TOOLS,
    AgentPermissionPolicy,
)
from app.services.agent_router import AgentRoute
from app.services.tool_registry import TOOL_NAMES, tool_registry
from tests.conftest import create_user

ACTION = "reserver_place"
ARGS = {"parcours_id": "parcours-123", "nom": "Candidat Test"}
DISPLAY = {"parcours": "Informatique", "nom": "Candidat Test"}
SUMMARY = "Réserver une place pour Candidat Test au parcours Informatique."


def _principal(user: Any | None = None, **overrides: bool) -> AgentPrincipal:
    if user is None:
        values: dict[str, Any] = {
            "user_id": uuid4(),
            "role": UserRole.CANDIDAT,
            "est_actif": True,
            "password_set": True,
            "email_verified": True,
        }
    else:
        values = {
            "user_id": user.id,
            "role": user.role,
            "est_actif": True,
            "password_set": True,
            "email_verified": True,
        }
    values.update(overrides)
    return AgentPrincipal(**values)


def _service(clock: Any = None, ttl: float = 300.0) -> ActionConfirmationService:
    return ActionConfirmationService(
        permission_policy=AgentPermissionPolicy(),
        clock=clock or (lambda: 1000.0),
        ttl_seconds=ttl,
    )


def _enable_action(monkeypatch: Any, action: str = ACTION) -> None:
    monkeypatch.setitem(ALLOWED_TOOLS, action, frozenset(UserRole))


def _prepare(service: ActionConfirmationService, principal: AgentPrincipal) -> Any:
    result = service.prepare(
        ACTION, principal, ARGS, summary=SUMMARY, display_arguments=DISPLAY
    )
    assert result.status is ConfirmationResultStatus.PREPARED
    assert result.request is not None
    return result.request


class _SpyRegistry:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], Any]] = []

    def execute(
        self, tool_name: str, arguments: dict[str, Any] | None, context: Any
    ) -> ToolResult:
        self.calls.append((tool_name, arguments or {}, context))
        return ToolResult(
            step=len(self.calls) - 1,
            tool=tool_name,
            status=ToolStatus.SUCCESS,
            data={"items": []},
        )


def _provider(name: str, arguments: dict[str, Any]) -> Any:
    return lambda prompt: {"tool_calls": [{"name": name, "arguments": arguments}]}


# ---------- Préparation ----------


def test_prepare_generates_unpredictable_nonce_and_safe_summary(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()

    first = _prepare(service, principal)
    second = _prepare(service, principal)

    assert first.nonce != second.nonce
    assert len(first.nonce) >= 32
    assert re.fullmatch(r"[A-Za-z0-9_-]+", first.nonce)
    assert first.action == ACTION
    assert first.summary == SUMMARY
    assert first.parameters == DISPLAY
    assert first.expires_at == 1300.0
    assert ARGS["parcours_id"] not in repr(first.parameters)
    assert str(principal.user_id) not in repr(first)


def test_prepare_denies_unlisted_action_by_default() -> None:
    service = _service()
    result = service.prepare(
        ACTION, _principal(), ARGS, summary=SUMMARY, display_arguments=DISPLAY
    )

    assert result.status is ConfirmationResultStatus.DENIED
    assert result.reason_code == "AGENT_TOOL_NOT_ALLOWED"
    assert result.request is None


def test_prepare_denies_create_candidature_without_registering_a_tool() -> None:
    service = _service()

    result = service.prepare(
        "create_candidature",
        _principal(),
        {"parcours_id": "parcours-123"},
        summary="Créer une candidature",
    )

    assert result.status is ConfirmationResultStatus.DENIED
    assert result.reason_code == "AGENT_TOOL_NOT_ALLOWED"
    assert "create_candidature" not in ALLOWED_TOOLS


def test_prepare_requires_a_valid_backend_principal() -> None:
    service = _service()

    for principal, code in (
        (None, "AGENT_PRINCIPAL_MISSING"),
        ({"role": "ADMINISTRATEUR"}, "AGENT_PRINCIPAL_INVALID"),
        (_principal(est_actif=False), "AGENT_PRINCIPAL_INACTIVE"),
        (_principal(email_verified=False), "AGENT_PRINCIPAL_EMAIL_NOT_VERIFIED"),
    ):
        result = service.prepare(
            ACTION, principal, ARGS, summary=SUMMARY, display_arguments=DISPLAY
        )
        assert result.status is ConfirmationResultStatus.DENIED
        assert result.reason_code == code


def test_prepare_rejects_unsafe_display_and_arguments(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()

    assert (
        service.prepare(
            ACTION,
            principal,
            ARGS,
            summary=SUMMARY,
            display_arguments={"imbrique": {"secret": "valeur"}},
        ).reason_code
        == "CONFIRMATION_DISPLAY_INVALID"
    )
    assert (
        service.prepare(ACTION, principal, ARGS, summary="   ").reason_code
        == "CONFIRMATION_DISPLAY_INVALID"
    )
    assert (
        service.prepare(
            ACTION, principal, ["pas-un-dict"], summary=SUMMARY
        ).reason_code
        == "CONFIRMATION_ARGUMENTS_INVALID"
    )
    assert (
        service.prepare(
            ACTION, principal, ARGS, summary=SUMMARY, ttl_seconds=0
        ).reason_code
        == "CONFIRMATION_TTL_INVALID"
    )


# ---------- Confirmation ----------


def test_valid_confirmation_delivers_a_single_use_grant(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)

    result = service.confirm(request.nonce, principal, ACTION, ARGS)

    assert result.status is ConfirmationResultStatus.CONFIRMED
    assert result.grant is not None
    assert result.grant.user_id == principal.user_id
    assert result.grant.action == ACTION
    assert result.grant.arguments_fingerprint == compute_fingerprint(
        principal.user_id, ACTION, ARGS
    )
    assert re.fullmatch(r"cfm-[A-Za-z0-9_-]+", result.grant.idempotency_key)
    assert request.nonce not in repr(result.grant)

    reused = service.confirm(request.nonce, principal, ACTION, ARGS)
    assert reused.status is ConfirmationResultStatus.DENIED
    assert reused.reason_code == CONFIRMATION_ALREADY_USED
    assert reused.grant is None


def test_confirmation_without_nonce_is_denied(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()

    for nonce in (None, ""):
        result = service.confirm(nonce, principal, ACTION, ARGS)
        assert result.status is ConfirmationResultStatus.DENIED
        assert result.reason_code == CONFIRMATION_MISSING


def test_invalid_nonce_is_denied(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()

    for nonce in (secrets.token_urlsafe(32), 12345, "x" * 300):
        result = service.confirm(nonce, principal, ACTION, ARGS)
        assert result.status is ConfirmationResultStatus.DENIED
        assert result.reason_code == CONFIRMATION_INVALID_NONCE


def test_wrong_user_cannot_confirm_and_does_not_consume_the_request(
    monkeypatch: Any,
) -> None:
    _enable_action(monkeypatch)
    service = _service()
    owner = _principal()
    other = _principal()
    request = _prepare(service, owner)

    denied = service.confirm(request.nonce, other, ACTION, ARGS)
    assert denied.status is ConfirmationResultStatus.DENIED
    assert denied.reason_code == CONFIRMATION_INVALID_NONCE

    accepted = service.confirm(request.nonce, owner, ACTION, ARGS)
    assert accepted.status is ConfirmationResultStatus.CONFIRMED


def test_different_action_is_denied(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    monkeypatch.setitem(ALLOWED_TOOLS, "autre_action", frozenset(UserRole))
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)

    result = service.confirm(request.nonce, principal, "autre_action", ARGS)

    assert result.status is ConfirmationResultStatus.DENIED
    assert result.reason_code == CONFIRMATION_BINDING_MISMATCH
    assert service.confirm(request.nonce, principal, ACTION, ARGS).allowed


def test_modified_arguments_invalidate_confirmation(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)
    modified = {**ARGS, "nom": "Autre Candidat"}

    changed = service.confirm(request.nonce, principal, ACTION, modified)
    assert changed.status is ConfirmationResultStatus.DENIED
    assert changed.reason_code == CONFIRMATION_BINDING_MISMATCH

    accepted = service.confirm(request.nonce, principal, ACTION, ARGS)
    assert accepted.status is ConfirmationResultStatus.CONFIRMED
    assert accepted.grant is not None

    grant_check = service.verify_grant(accepted.grant, principal, ACTION, modified)
    assert grant_check.status is ConfirmationResultStatus.DENIED
    assert grant_check.reason_code == CONFIRMATION_BINDING_MISMATCH


def test_argument_order_does_not_change_the_binding(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)

    result = service.confirm(
        request.nonce, principal, ACTION, {"nom": ARGS["nom"], "parcours_id": ARGS["parcours_id"]}
    )

    assert result.status is ConfirmationResultStatus.CONFIRMED


def test_expired_confirmation_is_denied(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    now = [1000.0]
    service = _service(clock=lambda: now[0])
    principal = _principal()
    request = _prepare(service, principal)

    now[0] = 1300.5
    expired = service.confirm(request.nonce, principal, ACTION, ARGS)
    assert expired.status is ConfirmationResultStatus.DENIED
    assert expired.reason_code == CONFIRMATION_EXPIRED

    again = service.confirm(request.nonce, principal, ACTION, ARGS)
    assert again.reason_code == CONFIRMATION_EXPIRED
    assert service._records[next(iter(service._records))].state is ConfirmationState.EXPIRED


def test_cancellation_prevents_later_confirmation(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)

    cancelled = service.cancel(request.nonce, principal)
    assert cancelled.status is ConfirmationResultStatus.CANCELLED

    denied = service.confirm(request.nonce, principal, ACTION, ARGS)
    assert denied.status is ConfirmationResultStatus.DENIED
    assert denied.reason_code == CONFIRMATION_CANCELLED


def test_wrong_user_cannot_cancel_and_original_user_still_can(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    owner = _principal()
    request = _prepare(service, owner)

    denied = service.cancel(request.nonce, _principal())
    assert denied.status is ConfirmationResultStatus.DENIED
    assert denied.reason_code == CONFIRMATION_INVALID_NONCE
    assert service.cancel(request.nonce, owner).status is ConfirmationResultStatus.CANCELLED


def test_cancellation_after_confirmation_is_denied(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)
    assert service.confirm(request.nonce, principal, ACTION, ARGS).allowed

    denied = service.cancel(request.nonce, principal)
    assert denied.reason_code == CONFIRMATION_ALREADY_USED


def test_gemma_generated_confirmation_is_never_accepted(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    gemma_nonce = secrets.token_urlsafe(32)

    with pytest.raises(ValidationError):
        AgentDecision.model_validate(
            {
                "tool_calls": [],
                "final_answer_hint": "Oui, je confirme la préinscription.",
                "confirmation_nonce": gemma_nonce,
            }
        )

    result = service.confirm(gemma_nonce, principal, ACTION, ARGS)
    assert result.status is ConfirmationResultStatus.DENIED
    assert result.reason_code == CONFIRMATION_INVALID_NONCE
    assert result.grant is None

    positive_reply = service.prepare(
        ACTION,
        principal,
        ARGS,
        summary="Oui, je confirme",
        display_arguments=DISPLAY,
    )
    assert positive_reply.allowed
    assert positive_reply.request is not None
    assert positive_reply.request.nonce != gemma_nonce


def test_permissions_revoked_before_confirmation(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)

    monkeypatch.delitem(ALLOWED_TOOLS, ACTION)
    denied = service.confirm(request.nonce, principal, ACTION, ARGS)
    assert denied.status is ConfirmationResultStatus.DENIED
    assert denied.reason_code == "AGENT_TOOL_NOT_ALLOWED"

    monkeypatch.setitem(ALLOWED_TOOLS, ACTION, frozenset(UserRole))
    assert service.confirm(request.nonce, principal, ACTION, ARGS).allowed


def test_invalid_principal_denies_confirmation(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    request = _prepare(service, _principal())

    denied = service.confirm(request.nonce, {"role": "ADMINISTRATEUR"}, ACTION, ARGS)
    assert denied.status is ConfirmationResultStatus.DENIED
    assert denied.reason_code == "AGENT_PRINCIPAL_INVALID"


def test_logs_never_expose_sensitive_values(monkeypatch: Any, caplog: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    secret_args = {"email": "confirm-logs@test.com", "secret": "mot-de-passe-1234"}
    display = {"email": "confirm-logs@test.com"}
    request = service.prepare(
        ACTION, principal, secret_args, summary=SUMMARY, display_arguments=display
    )
    assert request.request is not None
    cancelled_request = _prepare(service, principal)
    assert cancelled_request is not None

    with caplog.at_level(logging.DEBUG, logger="app.services.action_confirmation"):
        accepted = service.confirm(request.request.nonce, principal, ACTION, secret_args)
        service.cancel(cancelled_request.nonce, principal)
        service.confirm(request.request.nonce, principal, ACTION, secret_args)

    assert accepted.allowed
    assert "action=reserver_place" in caplog.text
    for sensitive in (
        request.request.nonce,
        cancelled_request.nonce,
        str(principal.user_id),
        "confirm-logs@test.com",
        "mot-de-passe-1234",
        accepted.grant.idempotency_key if accepted.grant else "",
    ):
        assert sensitive not in caplog.text


def test_two_concurrent_confirmations_of_same_nonce(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)
    barrier = threading.Barrier(2)
    original_reason = service._principal_reason

    def blocking_reason(candidate: Any) -> str | None:
        barrier.wait(timeout=5)
        return original_reason(candidate)

    monkeypatch.setattr(service, "_principal_reason", blocking_reason)
    results: list[Any] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            results.append(service.confirm(request.nonce, principal, ACTION, ARGS))
        except BaseException as exc:  # pragma: no cover - signalé par l'assertion
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)

    assert errors == []
    assert all(not thread.is_alive() for thread in threads)
    assert sorted(item.status.value for item in results) == [
        ConfirmationResultStatus.CONFIRMED.value,
        ConfirmationResultStatus.DENIED.value,
    ]
    assert sorted(
        item.reason_code for item in results if item.reason_code is not None
    ) == [CONFIRMATION_ALREADY_USED]
    assert sum(item.grant is not None for item in results) == 1


# ---------- Intégration idempotence et permissions à l'exécution ----------


def test_grant_idempotency_key_prevents_second_execution(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)
    grant = service.confirm(request.nonce, principal, ACTION, ARGS).grant
    assert grant is not None

    monkeypatch.setattr(
        "app.services.agent_idempotency.IDEMPOTENT_ACTIONS", frozenset({ACTION})
    )
    guard = AgentIdempotencyGuard(idempotent_actions=frozenset({ACTION}))
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=guard)

    first = orchestrator.run(
        "Action sensible ?",
        decision_provider=_provider(ACTION, ARGS),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=grant.idempotency_key,
    )
    duplicate = orchestrator.run(
        "Action sensible ?",
        decision_provider=_provider(ACTION, ARGS),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=grant.idempotency_key,
    )

    assert first.status is AgentRunStatus.COMPLETED
    assert duplicate.status is AgentRunStatus.STOPPED
    assert duplicate.error_code == "DUPLICATE_COMPLETED"
    assert duplicate.tool_results[-1].status is ToolStatus.IDEMPOTENCY_DUPLICATE
    assert [call[0] for call in spy.calls] == [ACTION]


def test_permissions_revoked_before_execution_block_the_grant(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)
    grant = service.confirm(request.nonce, principal, ACTION, ARGS).grant
    assert grant is not None

    monkeypatch.delitem(ALLOWED_TOOLS, ACTION)
    guard = AgentIdempotencyGuard(idempotent_actions=frozenset({ACTION}))
    spy = _SpyRegistry()
    result = AgentOrchestrator(registry=spy, idempotency_guard=guard).run(
        "Action sensible ?",
        decision_provider=_provider(ACTION, ARGS),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=grant.idempotency_key,
    )

    assert result.status is AgentRunStatus.STOPPED
    assert result.error_code == "AGENT_TOOL_NOT_ALLOWED"
    assert spy.calls == []


def test_verify_grant_rejects_forged_and_wrong_user_grants(monkeypatch: Any) -> None:
    _enable_action(monkeypatch)
    service = _service()
    principal = _principal()
    request = _prepare(service, principal)
    grant = service.confirm(request.nonce, principal, ACTION, ARGS).grant
    assert grant is not None

    forged = ConfirmationGrant(
        confirmation_id=secrets.token_hex(16),
        action=ACTION,
        arguments_fingerprint=grant.arguments_fingerprint,
        user_id=principal.user_id,
        idempotency_key=grant.idempotency_key,
        confirmed_at=1000.0,
    )
    assert (
        service.verify_grant(forged, principal, ACTION, ARGS).reason_code
        == CONFIRMATION_INVALID_NONCE
    )
    assert (
        service.verify_grant(grant, _principal(), ACTION, ARGS).reason_code
        == CONFIRMATION_BINDING_MISMATCH
    )
    assert service.verify_grant(grant, principal, ACTION, ARGS).allowed


# ---------- Non-régression ----------


def test_default_registries_are_unchanged() -> None:
    assert IDEMPOTENT_ACTIONS == frozenset()
    assert set(ALLOWED_TOOLS) == set(TOOL_NAMES)
    assert len(TOOL_NAMES) == 8
    assert ToolStatus.IDEMPOTENCY_DUPLICATE.value == "IDEMPOTENCY_DUPLICATE"


def test_eight_tools_and_from_step_still_work(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "confirm-tools@test.com")
    principal = AgentPrincipal.from_user(user)
    guard = AgentIdempotencyGuard()

    for tool_name in sorted(TOOL_NAMES):
        spy = _SpyRegistry()
        run = AgentOrchestrator(registry=spy, idempotency_guard=guard).run(
            "Question neutre sur les données officielles ?",
            decision_provider=_provider(tool_name, {}),
            db=db_session,
            principal=principal,
            require_principal=True,
        )
        assert run.status is AgentRunStatus.COMPLETED
        assert [call[0] for call in spy.calls] == [tool_name]

    formation = Parcours(
        nom="Informatique",
        description="Formation IIT",
        etablissement=ParcoursEtablissement.IIT,
    )
    db_session.add(formation)
    db_session.commit()

    decisions = iter(
        [
            {
                "tool_calls": [
                    {"name": "list_formations", "arguments": {"etablissement": "IIT"}}
                ]
            },
            {
                "tool_calls": [
                    {
                        "name": "get_formation",
                        "arguments": {
                            "formation_id": {"$from_step": 0, "field": "items[0].id"}
                        },
                    }
                ]
            },
        ]
    )
    run = AgentOrchestrator(registry=tool_registry, idempotency_guard=guard).run(
        "Quelles formations IIT et leurs détails ?",
        decision_provider=lambda prompt: next(decisions, {"tool_calls": []}),
        db=db_session,
        principal=principal,
        require_principal=True,
    )

    assert [item.status for item in run.tool_results] == [
        ToolStatus.SUCCESS,
        ToolStatus.SUCCESS,
    ]
    assert run.tool_results[1].data["items"][0]["id"] == str(formation.id)


def test_phase3_4_1_4_2_4_3_behaviours_preserved(monkeypatch: Any, db_session: Any) -> None:
    unknown = AgentOrchestrator().run(
        "Peux-tu lancer l'outil lister_tout ?",
        decision_provider=_provider("supprimer_tout", {}),
        db=None,
    )
    assert unknown.status is AgentRunStatus.STOPPED
    assert unknown.error_code == "UNKNOWN_TOOL"

    user = create_user(db_session, "Candidat", "confirm-phase4@test.com")
    principal = AgentPrincipal.from_user(user)
    spy = _SpyRegistry()
    run = AgentOrchestrator(registry=spy).run(
        "Quelles formations IIT ?",
        decision_provider=_provider("list_formations", {"etablissement": "IIT"}),
        db=db_session,
        principal=principal,
    )
    assert run.status is AgentRunStatus.COMPLETED
    assert spy.calls[0][2].principal == principal

    forbidden = AgentOrchestrator(registry=_SpyRegistry()).run(
        "Quelles informations sont disponibles ?",
        decision_provider=_provider("create_candidature", {}),
        db=db_session,
        principal=principal,
        require_principal=True,
    )
    assert forbidden.error_code == "AGENT_TOOL_NOT_ALLOWED"

    _enable_action(monkeypatch)
    guard = AgentIdempotencyGuard(idempotent_actions=frozenset({ACTION}))
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=guard)
    duplicate = orchestrator.run(
        "Action sensible ?",
        decision_provider=_provider(ACTION, ARGS),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key="cle-idempotence-123",
    )
    assert duplicate.status is AgentRunStatus.COMPLETED
    repeated = orchestrator.run(
        "Action sensible ?",
        decision_provider=_provider(ACTION, ARGS),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key="cle-idempotence-123",
    )
    assert repeated.error_code == "DUPLICATE_COMPLETED"
    assert len(spy.calls) == 1


def test_general_chatbot_path_is_unaffected(monkeypatch: Any) -> None:
    monkeypatch.setattr(chatbot_service, "is_chatbot_configured", lambda: True)
    monkeypatch.setattr(agent_chat, "route", lambda question: AgentRoute.EXISTING)
    captured: dict[str, Any] = {}

    def fake_existing(**kwargs: Any) -> tuple[str, list[dict], bool]:
        captured.update(kwargs)
        return "réponse générale", [], False

    monkeypatch.setattr(chatbot_service, "_generate_existing_reply", fake_existing)

    reply, chunks, no_source = chatbot_service.generate_grounded_reply(
        contenu="Bonjour",
        history=[],
        db=None,
    )

    assert reply == "réponse générale"
    assert chunks == []
    assert no_source is False
    assert "nonce" not in captured
    assert "confirmation" not in captured
