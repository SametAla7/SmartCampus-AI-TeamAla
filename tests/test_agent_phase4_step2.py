"""Tests Phase 4.2 - politique centrale de permissions des outils agentiques."""

import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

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
from app.services.agent_orchestrator import AgentOrchestrator
from app.services.agent_permission_policy import (
    ALLOWED_TOOLS,
    agent_permission_policy,
)
from app.services.agent_router import AgentRoute
from app.services.tool_registry import TOOL_NAMES, tool_registry
from tests.conftest import create_user, login_payload

EXPECTED_TOOLS = {
    "list_formations",
    "get_formation",
    "list_specialites",
    "list_programmes_pedagogiques",
    "list_matieres",
    "list_conditions_admission",
    "list_frais_scolarite",
    "list_modalites_paiement",
}


def _principal(user: Any, **overrides: bool) -> AgentPrincipal:
    values: dict[str, Any] = {
        "user_id": user.id,
        "role": user.role,
        "est_actif": True,
        "password_set": True,
        "email_verified": True,
    }
    values.update(overrides)
    return AgentPrincipal(**values)


class _SpyRegistry:
    """Enregistre les appels pour prouver qu'aucun handler n'est lancé."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], ToolExecutionContext]] = []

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
            status=ToolStatus.SUCCESS,
            data={"items": []},
            reference_fields=[],
        )


def _provider(decisions: list[dict[str, Any]]) -> tuple[Any, list[str]]:
    iterator = iter(decisions)
    prompts: list[str] = []

    def provider(prompt: str) -> dict[str, Any]:
        prompts.append(prompt)
        return next(iterator, {"tool_calls": []})

    return provider, prompts


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ---------- Règles de la politique ----------


def test_whitelist_contains_exactly_the_eight_read_only_tools() -> None:
    assert set(ALLOWED_TOOLS) == EXPECTED_TOOLS
    assert set(TOOL_NAMES) == EXPECTED_TOOLS
    assert all(set(roles) == set(UserRole) for roles in ALLOWED_TOOLS.values())


def test_check_principal_returns_structured_reasons(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "perm-check@test.com")
    policy = agent_permission_policy

    assert policy.check_principal(None) == "AGENT_PRINCIPAL_MISSING"
    assert policy.check_principal({"role": "ADMINISTRATEUR"}) == "AGENT_PRINCIPAL_INVALID"
    assert policy.check_principal(_principal(user)) is None
    assert policy.check_principal(_principal(user, est_actif=False)) == "AGENT_PRINCIPAL_INACTIVE"
    assert (
        policy.check_principal(_principal(user, password_set=False))
        == "AGENT_PRINCIPAL_PASSWORD_NOT_SET"
    )
    assert (
        policy.check_principal(_principal(user, email_verified=False))
        == "AGENT_PRINCIPAL_EMAIL_NOT_VERIFIED"
    )


@pytest.mark.parametrize(
    "tool_name",
    ["supprimer_tout", "create_candidature", "executer_sql", "list_formations_inconnu"],
)
def test_unknown_and_write_tools_are_denied_by_default(
    db_session: Any, tool_name: str
) -> None:
    user = create_user(db_session, "Candidat", f"perm-unknown-{tool_name}@test.com")
    context = ToolExecutionContext(db=db_session, principal=_principal(user))

    check = agent_permission_policy.authorize(tool_name, context, require_principal=True)

    assert not check.allowed
    assert check.reason_code == "AGENT_TOOL_NOT_ALLOWED"


def test_role_not_in_allowlist_is_denied(
    db_session: Any, monkeypatch: Any
) -> None:
    candidate = create_user(db_session, "Candidat", "perm-role-candidate@test.com")
    admin = create_user(
        db_session, "Admin", "perm-role-admin@test.com", role=UserRole.ADMINISTRATEUR
    )
    monkeypatch.setitem(
        ALLOWED_TOOLS, "list_formations", frozenset({UserRole.ADMINISTRATEUR})
    )

    denied = agent_permission_policy.authorize(
        "list_formations",
        ToolExecutionContext(db=db_session, principal=_principal(candidate)),
        require_principal=True,
    )
    allowed = agent_permission_policy.authorize(
        "list_formations",
        ToolExecutionContext(db=db_session, principal=_principal(admin)),
        require_principal=True,
    )

    assert denied.reason_code == "AGENT_ROLE_FORBIDDEN"
    assert not denied.allowed
    assert allowed.allowed


def test_legacy_caller_without_principal_is_not_forced_into_policy(db_session: Any) -> None:
    check = agent_permission_policy.authorize(
        "list_formations", ToolExecutionContext(db=db_session)
    )
    assert check.allowed


def test_present_principal_is_enforced_even_without_require_flag(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "perm-present@test.com")
    context = ToolExecutionContext(db=db_session, principal=_principal(user))

    check = agent_permission_policy.authorize("create_candidature", context)

    assert not check.allowed
    assert check.reason_code == "AGENT_TOOL_NOT_ALLOWED"


def test_denied_result_is_structurally_safe() -> None:
    result = agent_permission_policy.denied_result(3, "AGENT_TOOL_NOT_ALLOWED")

    assert result.step == 3
    assert result.tool == "outil_refuse"
    assert result.status is ToolStatus.FORBIDDEN_TOOL
    assert result.data == {}
    assert result.error_code == "AGENT_TOOL_NOT_ALLOWED"


def test_policy_logs_are_sanitized(db_session: Any, caplog: Any) -> None:
    user = create_user(db_session, "Candidat", "perm-logs@test.com")
    principal = _principal(user)
    hostile_tool = f"create_candidature {user.email} {user.id}"

    with caplog.at_level(logging.WARNING, logger="app.services.agent_permission_policy"):
        check = agent_permission_policy.authorize(
            hostile_tool,
            ToolExecutionContext(db=db_session, principal=principal),
            require_principal=True,
        )

    assert not check.allowed
    assert "tool=unknown" in caplog.text
    assert user.email not in caplog.text
    assert str(user.id) not in caplog.text

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="app.services.agent_permission_policy"):
        agent_permission_policy.authorize(
            "list_formations",
            ToolExecutionContext(db=db_session, principal=_principal(user, est_actif=False)),
            require_principal=True,
        )

    assert "reason=AGENT_PRINCIPAL_INACTIVE" in caplog.text
    assert str(user.id) not in caplog.text
    assert user.email not in caplog.text


# ---------- Refus dans l'orchestrateur ----------


def test_missing_principal_refused_before_llm_and_handler() -> None:
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)
    prompts: list[str] = []

    def provider(prompt: str) -> Any:
        prompts.append(prompt)
        raise AssertionError("Le LLM ne doit pas être appelé sans principal valide")

    run = orchestrator.run(
        "Quelles formations IIT sont disponibles ?",
        decision_provider=provider,
        db=None,
        require_principal=True,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "AGENT_PRINCIPAL_MISSING"
    assert prompts == []
    assert spy.calls == []
    assert run.data["tool_results"][0]["tool"] == "outil_refuse"
    assert run.data["tool_results"][0]["data"] == {}


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"est_actif": False}, "AGENT_PRINCIPAL_INACTIVE"),
        ({"password_set": False}, "AGENT_PRINCIPAL_PASSWORD_NOT_SET"),
        ({"email_verified": False}, "AGENT_PRINCIPAL_EMAIL_NOT_VERIFIED"),
    ],
)
def test_invalid_principal_refused_before_llm_and_handler(
    db_session: Any, overrides: dict[str, bool], expected: str
) -> None:
    user = create_user(db_session, "Candidat", f"perm-invalid-{expected}@test.com")
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)

    def provider(prompt: str) -> Any:
        raise AssertionError("Le LLM ne doit pas être appelé avec un principal invalide")

    run = orchestrator.run(
        "Quelles formations IIT sont disponibles ?",
        decision_provider=provider,
        db=db_session,
        principal=_principal(user, **overrides),
        require_principal=True,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == expected
    assert spy.calls == []


def test_unknown_tool_proposed_by_gemma_is_refused(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "perm-unknown-agent@test.com")
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)
    provider, _ = _provider(
        [{"tool_calls": [{"name": "supprimer_tout", "arguments": {}}]}]
    )

    run = orchestrator.run(
        "Quelles données sont disponibles via cet outil ?",
        decision_provider=provider,
        db=db_session,
        principal=_principal(user),
        require_principal=True,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "AGENT_TOOL_NOT_ALLOWED"
    assert spy.calls == []
    assert "supprimer_tout" not in run.model_dump_json()
    assert run.tool_results[0].status is ToolStatus.FORBIDDEN_TOOL
    assert run.tool_results[0].tool == "outil_refuse"
    assert run.tool_results[0].data == {}


def test_gemma_proposes_write_tool_and_backend_refuses(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "perm-write@test.com")
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)
    provider, _ = _provider(
        [
            {
                "tool_calls": [
                    {
                        "name": "create_candidature",
                        "arguments": {"formation": "Informatique"},
                    }
                ]
            }
        ]
    )

    run = orchestrator.run(
        "Quelles informations sont disponibles via cet outil ?",
        decision_provider=provider,
        db=db_session,
        principal=_principal(user),
        require_principal=True,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "AGENT_TOOL_NOT_ALLOWED"
    assert spy.calls == []
    assert "create_candidature" not in run.model_dump_json()


def test_no_handler_called_after_a_denied_second_tool(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "perm-denied-second@test.com")
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)
    provider, _ = _provider(
        [
            {
                "tool_calls": [
                    {"name": "list_formations", "arguments": {}},
                    {"name": "create_candidature", "arguments": {}},
                ]
            }
        ]
    )

    run = orchestrator.run(
        "Quelles formations et candidatures ?",
        decision_provider=provider,
        db=db_session,
        principal=_principal(user),
        require_principal=True,
    )

    assert [call[0] for call in spy.calls] == ["list_formations"]
    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "AGENT_TOOL_NOT_ALLOWED"
    assert run.tool_results[-1].tool == "outil_refuse"


def test_role_forbidden_refuses_before_handler(
    db_session: Any, monkeypatch: Any
) -> None:
    user = create_user(db_session, "Candidat", "perm-role-agent@test.com")
    monkeypatch.setitem(
        ALLOWED_TOOLS, "list_formations", frozenset({UserRole.ADMINISTRATEUR})
    )
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)
    provider, _ = _provider(
        [{"tool_calls": [{"name": "list_formations", "arguments": {}}]}]
    )

    run = orchestrator.run(
        "Quelles formations IIT sont disponibles ?",
        decision_provider=provider,
        db=db_session,
        principal=_principal(user),
        require_principal=True,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "AGENT_ROLE_FORBIDDEN"
    assert spy.calls == []


# ---------- Outils autorisés et non-régression ----------


@pytest.mark.parametrize("role", list(UserRole))
def test_all_eight_tools_execute_for_each_authorized_role(
    db_session: Any, role: UserRole
) -> None:
    user = create_user(
        db_session, "Utilisateur", f"perm-tools-{role.value}@test.com", role=role
    )
    principal = _principal(user)

    for tool_name in sorted(EXPECTED_TOOLS):
        spy = _SpyRegistry()
        orchestrator = AgentOrchestrator(registry=spy)
        provider, _ = _provider(
            [{"tool_calls": [{"name": tool_name, "arguments": {}}]}]
        )

        run = orchestrator.run(
            "Question neutre sur les données officielles ?",
            decision_provider=provider,
            db=db_session,
            principal=principal,
            require_principal=True,
        )

        assert run.status is AgentRunStatus.COMPLETED
        assert [call[0] for call in spy.calls] == [tool_name]
        assert run.tool_results[0].status is ToolStatus.SUCCESS


def test_from_step_reference_still_works_with_policy(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "perm-from-step@test.com")
    formation = Parcours(
        nom="Informatique",
        description="Formation IIT",
        etablissement=ParcoursEtablissement.IIT,
    )
    db_session.add(formation)
    db_session.commit()

    provider, _ = _provider(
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
    orchestrator = AgentOrchestrator(registry=tool_registry)

    run = orchestrator.run(
        "Quelles formations IIT et leurs détails ?",
        decision_provider=provider,
        db=db_session,
        principal=_principal(user),
        require_principal=True,
    )

    assert run.status is AgentRunStatus.COMPLETED
    assert [item.status for item in run.tool_results] == [
        ToolStatus.SUCCESS,
        ToolStatus.SUCCESS,
    ]
    assert run.tool_results[1].data["items"][0]["id"] == str(formation.id)


def test_phase3_legacy_unknown_tool_behaviour_preserved() -> None:
    orchestrator = AgentOrchestrator(registry=tool_registry)
    provider, _ = _provider(
        [{"tool_calls": [{"name": "supprimer_tout", "arguments": {}}]}]
    )

    run = orchestrator.run(
        "Peux-tu lancer l'outil lister_tout ?",
        decision_provider=provider,
        db=None,
    )

    assert run.status is AgentRunStatus.STOPPED
    assert run.error_code == "UNKNOWN_TOOL"
    assert "supprimer_tout" not in run.model_dump_json()


def test_phase41_principal_without_require_flag_still_works(db_session: Any) -> None:
    user = create_user(db_session, "Candidat", "perm-phase41@test.com")
    spy = _SpyRegistry()
    orchestrator = AgentOrchestrator(registry=spy)
    provider, _ = _provider(
        [{"tool_calls": [{"name": "list_formations", "arguments": {}}]}]
    )

    run = orchestrator.run(
        "Quelles formations IIT sont disponibles ?",
        decision_provider=provider,
        db=db_session,
        principal=_principal(user),
    )

    assert run.status is AgentRunStatus.COMPLETED
    assert [call[0] for call in spy.calls] == ["list_formations"]
    assert spy.calls[0][2].principal == _principal(user)


def test_general_chatbot_path_is_unaffected_by_require_principal(
    monkeypatch: Any,
) -> None:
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
        principal=None,
        require_principal=True,
    )

    assert reply == "réponse générale"
    assert chunks == []
    assert no_source is False
    assert "principal" not in captured


# ---------- Intégration backend HTTP ----------


def test_api_forwards_protected_flag_with_authenticated_principal(
    client: TestClient, db_session: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(chatbot_service, "is_chatbot_configured", lambda: True)
    captured: dict[str, Any] = {}

    def fake_generate_reply(
        conversation: Any,
        contenu: str,
        history=None,
        official_context=None,
        language=None,
        db=None,
        principal=None,
        require_principal: bool = False,
    ) -> str:
        captured["principal"] = principal
        captured["require_principal"] = require_principal
        return "réponse"

    monkeypatch.setattr(chatbot_service, "generate_reply", fake_generate_reply)

    user = create_user(db_session, "Candidat", "perm-api-flag@test.com")
    token = login_payload(client, user.email)["access_token"]
    response = client.post("/api/conversations", headers=_auth(token))
    assert response.status_code == 201, response.text
    conversation_id = response.json()["id"]

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"contenu": "Bonjour"},
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    assert captured["require_principal"] is True
    assert captured["principal"].user_id == user.id
    assert captured["principal"].role is UserRole.CANDIDAT


def test_api_refuses_agent_tool_with_invalid_principal(
    client: TestClient, db_session: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(chatbot_service, "is_chatbot_configured", lambda: True)
    monkeypatch.setattr(agent_chat, "route", lambda question: AgentRoute.AGENT)
    monkeypatch.setattr(chatbot_service, "_retrieve_chunks", lambda question, db=None: [])

    def invalid_principal(user: Any) -> AgentPrincipal:
        return AgentPrincipal(
            user_id=user.id,
            role=user.role,
            est_actif=False,
            password_set=True,
            email_verified=True,
        )

    monkeypatch.setattr(AgentPrincipal, "from_user", invalid_principal)

    def forbidden_llm_call(prompt: str) -> Any:
        raise AssertionError("Le LLM ne doit pas être appelé sur un principal inactif")

    monkeypatch.setattr(
        agent_chat.llm_provider, "generate_agent_decision", forbidden_llm_call
    )

    user = create_user(db_session, "Candidat", "perm-api-refusal@test.com")
    token = login_payload(client, user.email)["access_token"]
    response = client.post("/api/conversations", headers=_auth(token))
    assert response.status_code == 201, response.text
    conversation_id = response.json()["id"]

    response = client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"contenu": "Quelles formations IIT sont disponibles ?"},
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text

    history = client.get(
        f"/api/conversations/{conversation_id}/messages", headers=_auth(token)
    )
    assert history.status_code == 200, history.text
    messages = history.json()
    assert messages[-1]["est_assistant"] is True
    assert "n'est pas autorisée" in messages[-1]["contenu"]
    assert str(user.id) not in messages[-1]["contenu"]
