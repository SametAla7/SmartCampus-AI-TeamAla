from app.services.prompt_builder import build_messages


def test_prompt_includes_grounded_context_recent_history_and_question(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "LLM_CONTEXT_SIZE", 2048)
    question = "Quels parcours apr\u00e8s le bac ?"
    prior = "Je m'int\u00e9resse \u00e0 l'informatique."
    messages = build_messages(
        question,
        [{"institution": "IIT", "content": "Une classe pr\u00e9paratoire est requise."}],
        [{"role": "user", "content": prior}, {"role": "assistant", "content": "D'accord."}],
    )

    assert all(message["role"] in {"user", "assistant"} for message in messages)
    assert "N'invente" in messages[-1]["content"]
    assert "baccalaur\u00e9at seul" in messages[-1]["content"]
    assert "[\u00c9tablissement: IIT]" in messages[-1]["content"]
    assert messages[-2]["content"] == "D'accord."
    assert question in messages[-1]["content"]
    assert messages[-3] == {"role": "user", "content": prior}


def test_prompt_explicitly_marks_empty_retrieval_as_unavailable():
    messages = build_messages("Question sans source", [], [])
    assert "Aucun extrait institutionnel pertinent" in messages[-1]["content"]


def test_prompt_does_not_include_raw_metadata():
    messages = build_messages(
        "Question",
        [{"institution": "ISB", "content": "Licence disponible", "metadata": {"secret": "not for prompt"}}],
        [],
    )
    assert "Licence disponible" in messages[-1]["content"]
    assert "not for prompt" not in str(messages)


def test_prompt_drops_unanswered_user_tail_from_a_timed_out_turn():
    messages = build_messages(
        "Current question",
        [],
        [
            {"role": "user", "content": "Previous question"},
            {"role": "assistant", "content": "Previous answer"},
            {"role": "user", "content": "Persisted question with no answer"},
        ],
    )

    assert [message["role"] for message in messages] == ["user", "assistant", "user"]
    assert "Persisted question with no answer" not in str(messages)
    assert "Current question" in messages[-1]["content"]


def test_prompt_merges_duplicate_user_history_into_alternating_turns():
    messages = build_messages(
        "Current question",
        [],
        [
            {"role": "user", "content": "First persisted question"},
            {"role": "user", "content": "Retry after timeout"},
            {"role": "assistant", "content": "Combined response"},
        ],
    )

    assert [message["role"] for message in messages] == ["user", "assistant", "user"]
    assert "First persisted question\nRetry after timeout" in messages[0]["content"]
