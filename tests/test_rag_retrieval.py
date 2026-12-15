import pytest

from app.core.config import settings
from app.core.errors import APIError
from app.services import rag_retrieval


def _set_embedding_config(monkeypatch):
    monkeypatch.setattr(settings, "RAG_EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-mpnet-base-v2")
    monkeypatch.setattr(settings, "RAG_TOP_K", 5)
    monkeypatch.setattr(settings, "RAG_MIN_SIMILARITY", 0.35)


def test_retrieval_queries_existing_active_rag_chunks_with_cosine(monkeypatch):
    _set_embedding_config(monkeypatch)
    captured = {}

    class Model:
        def encode(self, question, **kwargs):
            captured["question"] = question
            captured["encode_options"] = kwargs

            class Vector:
                @staticmethod
                def tolist():
                    return [0.25] * 768

            return Vector()

    monkeypatch.setattr(rag_retrieval, "_load_embedding_model", lambda: Model())

    class Result:
        def mappings(self):
            return self

        @staticmethod
        def all():
            return [{"content": "IIT source", "institution": "IIT", "similarity": 0.8}]

    class DB:
        def execute(self, statement, params):
            captured["sql"] = str(statement)
            captured["params"] = params
            return Result()

    chunks = rag_retrieval.retrieve_relevant_chunks(DB(), "Quelle formation ?")

    assert chunks[0]["institution"] == "IIT"
    assert captured["question"] == "Quelle formation ?"
    assert captured["encode_options"] == {"normalize_embeddings": True}
    assert "FROM rag_chunks" in captured["sql"]
    assert "statut = 'ACTIVE'" in captured["sql"]
    assert "<=>" in captured["sql"]
    assert "rag_chunks.document_version_id IS NOT NULL" in captured["sql"]
    assert "d.candidature_id IS NULL" in captured["sql"]
    assert "d.statut = 'ACTIF'" in captured["sql"]
    assert "d.statut_publication = 'PUBLIE'" in captured["sql"]
    assert "d.version_courante = dv.numero" in captured["sql"]
    assert captured["params"]["top_k"] == 5
    assert len(captured["params"]["query_embedding"].strip("[]").split(",")) == 768


def test_retrieval_rejects_wrong_vector_dimension(monkeypatch):
    _set_embedding_config(monkeypatch)

    class Model:
        @staticmethod
        def encode(question, **kwargs):
            class Vector:
                @staticmethod
                def tolist():
                    return [0.25] * 7

            return Vector()

    monkeypatch.setattr(rag_retrieval, "_load_embedding_model", lambda: Model())

    with pytest.raises(APIError) as error:
        rag_retrieval.retrieve_relevant_chunks(object(), "Question")

    assert error.value.error_code == "RAG_EMBEDDING_INVALID"


def test_exact_specialization_code_supplements_low_similarity_result(monkeypatch):
    _set_embedding_config(monkeypatch)

    class Model:
        @staticmethod
        def encode(question, **kwargs):
            class Vector:
                @staticmethod
                def tolist():
                    return [0.25] * 768

            return Vector()

    monkeypatch.setattr(rag_retrieval, "_load_embedding_model", lambda: Model())

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class DB:
        calls = 0

        def execute(self, statement, params):
            self.calls += 1
            if self.calls == 1:
                return Result([])  # no semantic result exceeds the cutoff
            assert params["code_0"] == "%GLID%"
            assert "institution ILIKE '%IIT%'" in str(statement)
            return Result([{
                "content": "Code: GLID; spécialité en informatique.",
                "institution": "IIT",
                "source_file": "iit_formations.json",
                "chunk_type": "specialization",
                "similarity": 0.29,
            }])

    chunks = rag_retrieval.retrieve_relevant_chunks(DB(), "GLID à IIT après le bac ?")

    assert len(chunks) == 1
    assert chunks[0]["chunk_type"] == "specialization"
    assert chunks[0]["similarity"] == 0.29


def test_specialization_list_question_fetches_all_matching_record_chunks(monkeypatch):
    _set_embedding_config(monkeypatch)

    class Model:
        @staticmethod
        def encode(question, **kwargs):
            class Vector:
                @staticmethod
                def tolist():
                    return [0.25] * 768

            return Vector()

    monkeypatch.setattr(rag_retrieval, "_load_embedding_model", lambda: Model())

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class DB:
        def __init__(self):
            self.calls = []

        def execute(self, statement, params):
            sql = str(statement)
            self.calls.append(sql)
            if "chunk_type IN ('specialization', 'specializations')" in sql:
                return Result([{
                    "content": 'Element: Track One\n{ "code": "T1", "name": "Track One" }',
                    "institution": "IIT",
                    "source_file": "iit.json",
                    "chunk_type": "specialization",
                    "similarity": 0.2,
                }])
            return Result([])

    db = DB()
    chunks = rag_retrieval.retrieve_relevant_chunks(db, "شنوة الاختصاصات الموجودة في IIT؟")

    assert len(db.calls) == 2
    assert len(chunks) == 1
    assert chunks[0]["content"].find('"code": "T1"') >= 0


def test_comparison_question_supplements_both_institution_records(monkeypatch):
    _set_embedding_config(monkeypatch)

    class Model:
        @staticmethod
        def encode(question, **kwargs):
            class Vector:
                @staticmethod
                def tolist():
                    return [0.25] * 768

            return Vector()

    monkeypatch.setattr(rag_retrieval, "_load_embedding_model", lambda: Model())

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class DB:
        def execute(self, statement, params):
            sql = str(statement)
            if "chunk_type = 'institution'" in sql:
                return Result([
                    {"content": "IIT record", "institution": "IIT", "chunk_type": "institution"},
                    {"content": "ISB record", "institution": "ISB", "chunk_type": "institution"},
                ])
            return Result([])

    chunks = rag_retrieval.retrieve_relevant_chunks(DB(), "What is the difference between IIT and ISB?")

    assert {chunk["institution"] for chunk in chunks} == {"IIT", "ISB"}


def test_after_baccalaureate_query_supplements_formation_admission_records(monkeypatch):
    _set_embedding_config(monkeypatch)

    class Model:
        @staticmethod
        def encode(question, **kwargs):
            class Vector:
                @staticmethod
                def tolist():
                    return [0.25] * 768

            return Vector()

    monkeypatch.setattr(rag_retrieval, "_load_embedding_model", lambda: Model())

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class DB:
        def execute(self, statement, params):
            sql = str(statement)
            if "content ILIKE '%bac%'" in sql:
                return Result([
                    {
                        "content": f'{{ "name": "Program {index}", "prerequisites": "Baccalauréat" }}',
                        "institution": "IIT",
                        "chunk_type": "formation",
                        "similarity": 0.2,
                    }
                    for index in range(7)
                ])
            return Result([])

    chunks = rag_retrieval.retrieve_relevant_chunks(DB(), "Quels parcours possibles après le bac ?")

    assert len(chunks) == 7
    assert chunks[0]["chunk_type"] == "formation"


def test_all_retrieval_paths_require_published_institutional_document_versions(monkeypatch):
    _set_embedding_config(monkeypatch)

    class Model:
        @staticmethod
        def encode(question, **kwargs):
            class Vector:
                @staticmethod
                def tolist():
                    return [0.25] * 768

            return Vector()

    monkeypatch.setattr(rag_retrieval, "_load_embedding_model", lambda: Model())

    class Result:
        @staticmethod
        def mappings():
            return Result

        @staticmethod
        def all():
            return []

    class DB:
        statements = []

        def execute(self, statement, params):
            self.statements.append(str(statement))
            return Result()

    db = DB()
    rag_retrieval.retrieve_relevant_chunks(
        db,
        "Compare IIT and ISB specializations after bac: GLID",
    )

    assert len(db.statements) == 5
    for statement in db.statements:
        assert "rag_chunks.document_version_id IS NOT NULL" in statement
        assert "d.candidature_id IS NULL" in statement
        assert "dv.statut = 'DISPONIBLE'" in statement
        assert "d.statut = 'ACTIF'" in statement
        assert "d.statut_publication = 'PUBLIE'" in statement
        assert "d.version_courante = dv.numero" in statement


def test_duplicate_content_is_normalized_and_keeps_highest_similarity(monkeypatch):
    _set_embedding_config(monkeypatch)

    class Model:
        @staticmethod
        def encode(question, **kwargs):
            class Vector:
                @staticmethod
                def tolist():
                    return [0.25] * 768

            return Vector()

    monkeypatch.setattr(rag_retrieval, "_load_embedding_model", lambda: Model())

    class Result:
        def __init__(self, rows):
            self.rows = rows

        def mappings(self):
            return self

        def all(self):
            return self.rows

    class DB:
        def execute(self, statement, params):
            if "chunk_type IN ('specialization', 'specializations')" in str(statement):
                return Result([{
                    "content": " Track   A ",
                    "chunk_type": "specialization",
                    "similarity": 0.4,
                }])
            return Result([{
                "content": "track A",
                "chunk_type": "knowledge_document",
                "similarity": 0.9,
            }])

    chunks = rag_retrieval.retrieve_relevant_chunks(DB(), "List specializations")

    assert len(chunks) == 1
    assert chunks[0]["similarity"] == 0.9
    assert chunks[0]["chunk_type"] == "knowledge_document"
