"""Tests Phase 4.3 - idempotence et prévention des doublons agentiques."""

import logging
import threading
from typing import Any
from uuid import uuid4

import pytest

from app.models.parcours import Parcours, ParcoursEtablissement
from app.models.user import UserRole
from app.schemas.agent_security import AgentPrincipal
from app.schemas.tool_calling import (
    AgentRunStatus,
    ToolExecutionContext,
    ToolResult,
    ToolStatus,
)
from app.services import agent_chat, chatbot_service
from app.services.agent_idempotency import (
    IDEMPOTENCY_KEY_INVALID_REASON,
    IDEMPOTENCY_TOOL_NAME,
    AgentIdempotencyGuard,
    IdempotencyStatus,
    compute_fingerprint,
)
from app.services.agent_orchestrator import AgentOrchestrator
from app.services.agent_permission_policy import ALLOWED_TOOLS
from app.services.agent_router import AgentRoute
from app.services.tool_registry import TOOL_NAMES, tool_registry
from tests.conftest import create_user

SENSITIVE_ACTION = "reserver_place"
VALID_KEY = "cle-12345678"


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


def _guard() -> AgentIdempotencyGuard:
    return AgentIdempotencyGuard(idempotent_actions=frozenset({SENSITIVE_ACTION}))


def _enable_sensitive_action(monkeypatch: Any) -> None:
    monkeypatch.setitem(ALLOWED_TOOLS, SENSITIVE_ACTION, frozenset(UserRole))


class _SpyRegistry:
    def __init__(self, result_status: ToolStatus = ToolStatus.SUCCESS) -> None:
        self.calls: list[tuple[str, dict[str, Any], ToolExecutionContext]] = []
        self.result_status = result_status

    def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None,
        context: ToolExecutionContext,
    ) -> ToolResult:
        self.calls.append((tool_name, arguments or {}, context))
        return ToolResult(
            step=len(self.calls) - 1,
            tool=tool_name,
            status=self.result_status,
            data={"items": [{"nom": "Informatique"}]},
            reference_fields=["items[0].id"],
        )


class _BlockingRegistry:
    def __init__(self, entered: threading.Event, release: threading.Event) -> None:
        self.entered = entered
        self.release = release
        self.calls: list[str] = []

    def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None,
        context: ToolExecutionContext,
    ) -> ToolResult:
        self.calls.append(tool_name)
        self.entered.set()
        assert self.release.wait(timeout=5), "L'exécution n'a pas été libérée"
        return ToolResult(
            step=0, tool=tool_name, status=ToolStatus.SUCCESS, data={"items": []}
        )


def _provider(decisions: list[dict[str, Any]]) -> tuple[Any, list[str]]:
    iterator = iter(decisions)
    prompts: list[str] = []

    def provider(prompt: str) -> dict[str, Any]:
        prompts.append(prompt)
        return next(iterator, {"tool_calls": []})

    return provider, prompts


def _decision(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {"tool_calls": [{"name": name, "arguments": arguments}]}


def _fresh_provider(name: str, arguments: dict[str, Any]) -> Any:
    """Chaque exécution dispose de sa propre décision, sans état partagé."""
    return _provider([_decision(name, arguments)])[0]


# ---------- Empreinte et garde ----------


def test_fingerprint_normalizes_order_and_scopes_identity(db_session: Any) -> None:
    first = create_user(db_session, "Candidat", "idem-fp-1@test.com")
    second = create_user(db_session, "Candidat", "idem-fp-2@test.com")

    reference = compute_fingerprint(
        first.id, SENSITIVE_ACTION, {"b": 2, "a": {"y": 1, "x": 2}}, VALID_KEY
    )
    reordered = compute_fingerprint(
        first.id, SENSITIVE_ACTION, {"a": {"x": 2, "y": 1}, "b": 2}, VALID_KEY
    )

    assert reference == reordered
    assert len(reference) == 64
    assert first.email not in reference
    assert str(first.id) not in reference
    assert reference != compute_fingerprint(
        first.id, SENSITIVE_ACTION, {"b": 3, "a": {"y": 1, "x": 2}}, VALID_KEY
    )
    assert reference != compute_fingerprint(
        second.id, SENSITIVE_ACTION, {"b": 2, "a": {"y": 1, "x": 2}}, VALID_KEY
    )
    assert reference != compute_fingerprint(
        first.id, SENSITIVE_ACTION, {"b": 2, "a": {"y": 1, "x": 2}}, "autre-cle-123"
    )


def test_unmanaged_actions_are_not_deduplicated() -> None:
    guard = AgentIdempotencyGuard()
    principal = _principal()

    first = guard.acquire("list_formations", principal, {"etablissement": "IIT"})
    second = guard.acquire("list_formations", principal, {"etablissement": "IIT"})

    assert first.status is IdempotencyStatus.NOT_APPLICABLE
    assert second.status is IdempotencyStatus.NOT_APPLICABLE
    assert first.can_execute and second.can_execute
    assert first.claim is None and second.claim is None


def test_guard_distinguishes_in_progress_from_completed() -> None:
    guard = _guard()
    principal = _principal()
    arguments = {"place": 1}

    first = guard.acquire(SENSITIVE_ACTION, principal, arguments, VALID_KEY)
    in_progress = guard.acquire(SENSITIVE_ACTION, principal, arguments, VALID_KEY)

    assert first.allowed and first.claim is not None
    assert in_progress.status is IdempotencyStatus.DUPLICATE_IN_PROGRESS
    assert in_progress.reason_code == "DUPLICATE_IN_PROGRESS"
    assert in_progress.claim is None

    completed_result = ToolResult(tool=SENSITIVE_ACTION, status=ToolStatus.SUCCESS)
    guard.complete(first.claim, completed_result)
    completed = guard.acquire(SENSITIVE_ACTION, principal, arguments, VALID_KEY)

    assert completed.status is IdempotencyStatus.DUPLICATE_COMPLETED
    assert completed.reason_code == "DUPLICATE_COMPLETED"
    assert completed.cached_result is completed_result


def test_release_allows_retry_after_failure() -> None:
    guard = _guard()
    principal = _principal()

    claim = guard.acquire(SENSITIVE_ACTION, principal, {"place": 1}, VALID_KEY).claim
    assert claim is not None
    guard.release(claim)

    retry = guard.acquire(SENSITIVE_ACTION, principal, {"place": 1}, VALID_KEY)
    assert retry.allowed
    assert retry.claim is not None and retry.claim.token != claim.token


def test_guard_rejects_missing_or_invalid_principal() -> None:
    guard = _guard()

    missing = guard.acquire(SENSITIVE_ACTION, None, {})
    invalid = guard.acquire(SENSITIVE_ACTION, {"role": "ADMINISTRATEUR"}, {})
    inactive = guard.acquire(SENSITIVE_ACTION, _principal(est_actif=False), {})

    assert missing.status is IdempotencyStatus.INVALID_PRINCIPAL
    assert missing.reason_code == "AGENT_PRINCIPAL_MISSING"
    assert invalid.status is IdempotencyStatus.INVALID_PRINCIPAL
    assert invalid.reason_code == "AGENT_PRINCIPAL_INVALID"
    assert inactive.status is IdempotencyStatus.INVALID_PRINCIPAL
    assert inactive.reason_code == "AGENT_PRINCIPAL_INACTIVE"
    assert missing.claim is None and invalid.claim is None and inactive.claim is None


@pytest.mark.parametrize("invalid_key", ["short", "bad key!", "a" * 129, 12345])
def test_guard_rejects_invalid_idempotency_keys(invalid_key: Any) -> None:
    guard = _guard()

    check = guard.acquire(SENSITIVE_ACTION, _principal(), {}, invalid_key)

    assert check.status is IdempotencyStatus.INVALID_KEY
    assert check.reason_code == IDEMPOTENCY_KEY_INVALID_REASON
    assert check.claim is None


def test_guard_logs_contain_no_sensitive_data(db_session: Any, caplog: Any) -> None:
    user = create_user(db_session, "Candidat", "idem-logs@test.com")
    principal = AgentPrincipal.from_user(user)
    arguments = {
        "email": user.email,
        "user_id": str(user.id),
        "note": "donnee-confidentielle",
    }

    with caplog.at_level(logging.INFO, logger="app.services.agent_idempotency"):
        guard = _guard()
        guard.acquire(SENSITIVE_ACTION, principal, arguments, VALID_KEY)
        guard.acquire(SENSITIVE_ACTION, principal, arguments, VALID_KEY)

    assert "action=reserver_place" in caplog.text
    assert "DUPLICATE_IN_PROGRESS" in caplog.text
    assert user.email not in caplog.text
    assert str(user.id) not in caplog.text
    assert "donnee-confidentielle" not in caplog.text
    assert VALID_KEY not in caplog.text


# ---------- Intégration orchestrateur ----------


def test_two_identical_calls_in_one_run_are_deduplicated() -> None:
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)
    provider, _ = _provider(
        [
            {
                "tool_calls": [
                    {"name": "list_formations", "arguments": {"etablissement": "IIT"}},
                    {"name": "list_formations", "arguments": {"etablissement": "IIT"}},
                ]
            }
        ]
    )

    run = orchestrator.run(
        "Quelles formations IIT ?",
        decision_provider=provider,
        db=None,
    )

    assert run.status is AgentRunStatus.COMPLETED
    assert len(spy.calls) == 1
    assert "déjà disponibles" in (run.message or "")


def test_identical_reads_across_requests_are_not_blocked() -> None:
    principal = _principal()
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)

    first = orchestrator.run(
        "Quelles formations IIT ?",
        decision_provider=_fresh_provider("list_formations", {"etablissement": "IIT"}),
        db=None,
        principal=principal,
        require_principal=True,
    )
    second = orchestrator.run(
        "Quelles formations IIT ?",
        decision_provider=_fresh_provider("list_formations", {"etablissement": "IIT"}),
        db=None,
        principal=principal,
        require_principal=True,
    )

    assert first.status is AgentRunStatus.COMPLETED
    assert second.status is AgentRunStatus.COMPLETED
    assert [call[0] for call in spy.calls] == ["list_formations", "list_formations"]


def test_same_operation_twice_for_same_user_returns_completed_duplicate(
    monkeypatch: Any,
) -> None:
    _enable_sensitive_action(monkeypatch)
    principal = _principal()
    guard = _guard()
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=guard)

    first = orchestrator.run(
        "Opération sensible ?",
        decision_provider=_fresh_provider(SENSITIVE_ACTION, {"place": 1}),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=VALID_KEY,
    )
    duplicate = orchestrator.run(
        "Opération sensible ?",
        decision_provider=_fresh_provider(SENSITIVE_ACTION, {"place": 1}),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=VALID_KEY,
    )

    assert first.status is AgentRunStatus.COMPLETED
    assert duplicate.status is AgentRunStatus.STOPPED
    assert duplicate.error_code == "DUPLICATE_COMPLETED"
    assert len(spy.calls) == 1
    refusal = duplicate.tool_results[-1]
    assert refusal.status is ToolStatus.IDEMPOTENCY_DUPLICATE
    assert refusal.tool == IDEMPOTENCY_TOOL_NAME
    assert refusal.data == {}
    assert SENSITIVE_ACTION not in duplicate.model_dump_json()


def test_two_different_users_can_run_the_same_operation(monkeypatch: Any) -> None:
    _enable_sensitive_action(monkeypatch)
    guard = _guard()
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=guard)
    users = [_principal() for _ in range(2)]

    runs = [
        orchestrator.run(
            "Opération sensible ?",
            decision_provider=_fresh_provider(SENSITIVE_ACTION, {"place": 1}),
            db=None,
            principal=user,
            require_principal=True,
            idempotency_key=VALID_KEY,
        )
        for user in users
    ]

    assert all(run.status is AgentRunStatus.COMPLETED for run in runs)
    assert len(spy.calls) == 2
    assert {call[2].principal.user_id for call in spy.calls} == {
        user.user_id for user in users
    }


def test_concurrent_calls_with_same_key_are_not_both_executed(monkeypatch: Any) -> None:
    _enable_sensitive_action(monkeypatch)
    entered = threading.Event()
    release = threading.Event()
    registry = _BlockingRegistry(entered, release)
    orchestrator = AgentOrchestrator(registry=registry, idempotency_guard=_guard())
    principal = _principal()
    outcome: dict[str, Any] = {}

    def worker() -> None:
        try:
            outcome["run"] = orchestrator.run(
                "Opération sensible ?",
                decision_provider=_fresh_provider(SENSITIVE_ACTION, {"place": 1}),
                db=None,
                principal=principal,
                require_principal=True,
                idempotency_key=VALID_KEY,
            )
        except BaseException as exc:  # pragma: no cover - signalé par l'assertion
            outcome["error"] = exc

    thread = threading.Thread(target=worker)
    thread.start()
    assert entered.wait(timeout=5), "Le premier appel n'a pas démarré"

    second = orchestrator.run(
        "Opération sensible ?",
        decision_provider=_fresh_provider(SENSITIVE_ACTION, {"place": 1}),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=VALID_KEY,
    )

    release.set()
    thread.join(timeout=5)

    assert "error" not in outcome
    assert outcome["run"].status is AgentRunStatus.COMPLETED
    assert second.status is AgentRunStatus.STOPPED
    assert second.error_code == "DUPLICATE_IN_PROGRESS"
    assert registry.calls == [SENSITIVE_ACTION]


def test_different_arguments_are_different_operations(monkeypatch: Any) -> None:
    _enable_sensitive_action(monkeypatch)
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=_guard())
    principal = _principal()

    runs = [
        orchestrator.run(
            "Opération sensible ?",
            decision_provider=_fresh_provider(SENSITIVE_ACTION, {"place": place}),
            db=None,
            principal=principal,
            require_principal=True,
            idempotency_key=VALID_KEY,
        )
        for place in (1, 2)
    ]

    assert all(run.status is AgentRunStatus.COMPLETED for run in runs)
    assert len(spy.calls) == 2


def test_argument_order_does_not_create_a_new_operation(monkeypatch: Any) -> None:
    _enable_sensitive_action(monkeypatch)
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=_guard())
    principal = _principal()

    first = orchestrator.run(
        "Opération sensible ?",
        decision_provider=_fresh_provider(SENSITIVE_ACTION, {"b": 2, "a": 1}),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=VALID_KEY,
    )
    duplicate = orchestrator.run(
        "Opération sensible ?",
        decision_provider=_fresh_provider(SENSITIVE_ACTION, {"a": 1, "b": 2}),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=VALID_KEY,
    )

    assert first.status is AgentRunStatus.COMPLETED
    assert duplicate.error_code == "DUPLICATE_COMPLETED"
    assert len(spy.calls) == 1


def test_invalid_idempotency_key_refused_before_handler(monkeypatch: Any) -> None:
    _enable_sensitive_action(monkeypatch)
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=_guard())
    provider, _ = _provider([_decision(SENSITIVE_ACTION, {"place": 1})])

    run = orchestrator.run(
        "Opération sensible ?",
        decision_provider=provider,
        db=None,
        principal=_principal(),
        require_principal=True,
        idempotency_key="cle invalide!",
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == IDEMPOTENCY_KEY_INVALID_REASON
    assert spy.calls == []


def test_missing_principal_refused_for_managed_action(monkeypatch: Any) -> None:
    _enable_sensitive_action(monkeypatch)
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=_guard())
    provider, _ = _provider([_decision(SENSITIVE_ACTION, {"place": 1})])

    run = orchestrator.run(
        "Opération sensible ?",
        decision_provider=provider,
        db=None,
        idempotency_key=VALID_KEY,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "AGENT_PRINCIPAL_MISSING"
    assert spy.calls == []


def test_permission_refusal_precedes_idempotency_and_handler(monkeypatch: Any) -> None:
    orchestrator = AgentOrchestrator(registry=_SpyRegistry(), idempotency_guard=_guard())

    def forbidden_guard_check(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("La garde ne doit pas être appelée après un refus de permission")

    monkeypatch.setattr(orchestrator.idempotency_guard, "acquire", forbidden_guard_check)
    provider, _ = _provider([_decision("create_candidature", {"nom": "Candidat"})])

    run = orchestrator.run(
        "Quelles informations sont disponibles ?",
        decision_provider=provider,
        db=None,
        principal=_principal(),
        require_principal=True,
        idempotency_key=VALID_KEY,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "AGENT_TOOL_NOT_ALLOWED"


def test_handler_exception_releases_the_claim(monkeypatch: Any) -> None:
    _enable_sensitive_action(monkeypatch)
    guard = _guard()
    registry = _SpyRegistry()

    attempts: list[str] = []

    def flaky_execute(tool_name: str, arguments: Any, context: Any) -> ToolResult:
        attempts.append(tool_name)
        if len(attempts) == 1:
            raise RuntimeError("panne simulée")
        return ToolResult(
            step=0, tool=tool_name, status=ToolStatus.SUCCESS, data={"items": []}
        )

    monkeypatch.setattr(registry, "execute", flaky_execute)
    orchestrator = AgentOrchestrator(registry=registry, idempotency_guard=guard)
    principal = _principal()

    with pytest.raises(RuntimeError):
        orchestrator.run(
            "Opération sensible ?",
            decision_provider=_fresh_provider(SENSITIVE_ACTION, {"place": 1}),
            db=None,
            principal=principal,
            require_principal=True,
            idempotency_key=VALID_KEY,
        )

    retry = orchestrator.run(
        "Opération sensible ?",
        decision_provider=_fresh_provider(SENSITIVE_ACTION, {"place": 1}),
        db=None,
        principal=principal,
        require_principal=True,
        idempotency_key=VALID_KEY,
    )
    assert retry.status is AgentRunStatus.COMPLETED
    assert attempts == [SENSITIVE_ACTION, SENSITIVE_ACTION]


def test_duplicate_reply_is_fixed_and_safe(monkeypatch: Any) -> None:
    _enable_sensitive_action(monkeypatch)
    principal = _principal()
    orchestrator = AgentOrchestrator(registry=_SpyRegistry(), idempotency_guard=_guard())
    monkeypatch.setattr(agent_chat, "agent_orchestrator", orchestrator)
    monkeypatch.setattr(
        agent_chat.llm_provider,
        "generate_agent_decision",
        lambda prompt: _decision(SENSITIVE_ACTION, {"place": 1}),
    )

    def call() -> str:
        reply, _chunks, _no_source = agent_chat.run_agent_reply(
            question="Opération sensible ?",
            chunks=[],
            recent_history=[],
            official_context="",
            language=None,
            db=None,
            existing_reply_fn=lambda: ("repli", [], False),
            principal=principal,
            require_principal=True,
            idempotency_key=VALID_KEY,
        )
        return reply

    first_reply = call()
    second_reply = call()

    assert first_reply != agent_chat.DUPLICATE_REPLY
    assert second_reply == agent_chat.DUPLICATE_REPLY
    assert SENSITIVE_ACTION not in second_reply
    assert str(principal.user_id) not in second_reply


# ---------- Non-régression ----------


def test_eight_tools_and_from_step_still_work_with_guard(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "idem-tools@test.com")
    principal = AgentPrincipal.from_user(user)
    guard = AgentIdempotencyGuard()

    for tool_name in sorted(TOOL_NAMES):
        spy = _SpyRegistry()
        orchestrator = AgentOrchestrator(registry=spy, idempotency_guard=guard)
        provider, _ = _provider([_decision(tool_name, {})])
        run = orchestrator.run(
            "Question neutre sur les données officielles ?",
            decision_provider=provider,
            db=db_session,
            principal=principal,
            require_principal=True,
            idempotency_key=VALID_KEY,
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
    provider, _ = _provider(
        [
            _decision("list_formations", {"etablissement": "IIT"}),
            _decision(
                "get_formation",
                {"formation_id": {"$from_step": 0, "field": "items[0].id"}},
            ),
        ]
    )
    run = AgentOrchestrator(registry=tool_registry, idempotency_guard=guard).run(
        "Quelles formations IIT et leurs détails ?",
        decision_provider=provider,
        db=db_session,
        principal=principal,
        require_principal=True,
        idempotency_key=VALID_KEY,
    )

    assert [item.status for item in run.tool_results] == [
        ToolStatus.SUCCESS,
        ToolStatus.SUCCESS,
    ]
    assert run.tool_results[1].data["items"][0]["id"] == str(formation.id)


def test_phase3_4_1_4_2_targeted_behaviours_preserved(db_session: Any) -> None:
    legacy = AgentOrchestrator(registry=tool_registry)
    provider, _ = _provider([_decision("supprimer_tout", {})])
    run = legacy.run(
        "Peux-tu lancer l'outil lister_tout ?",
        decision_provider=provider,
        db=None,
    )
    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "UNKNOWN_TOOL"

    user = create_user(db_session, "Candidat", "idem-phase41@test.com")
    principal = AgentPrincipal.from_user(user)
    spy = _SpyRegistry()
    provider, _ = _provider([_decision("list_formations", {"etablissement": "IIT"})])
    run = AgentOrchestrator(registry=spy).run(
        "Quelles formations IIT ?",
        decision_provider=provider,
        db=db_session,
        principal=principal,
    )
    assert run.status is AgentRunStatus.COMPLETED
    assert spy.calls[0][2].principal == principal

    provider, _ = _provider([_decision("create_candidature", {})])
    run = AgentOrchestrator(registry=_SpyRegistry()).run(
        "Quelles informations sont disponibles ?",
        decision_provider=provider,
        db=db_session,
        principal=principal,
        require_principal=True,
    )
    assert run.error_code == "AGENT_TOOL_NOT_ALLOWED"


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
        require_principal=True,
        idempotency_key=VALID_KEY,
    )

    assert reply == "réponse générale"
    assert chunks == []
    assert no_source is False
    assert "principal" not in captured
    assert "idempotency_key" not in captured
