from pathlib import Path
import json
import tempfile
import unittest
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.auth.dependencies import get_auth_store
from app.auth.store import AuthStore
from app.chat.dependencies import get_chat_service
from app.chat.gemini import ChatModelError, GeminiChatClient, GeneratedAnswer
from app.chat.memory import ConversationAccessError, InMemoryConversationStore
from app.chat.service import ChatRAGService
from app.main import app
from app.retrieval.chroma_store import ChromaVectorStore


class FakeEmbedder:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return [0.1, 0.2, 0.3]


class FakeStore:
    def __init__(self, chunks: list[dict] | None = None) -> None:
        self.chunks = chunks or []
        self.queries = 0
        self.queried_ids: list[str] = []

    def get_chunks(self):
        return {
            "ids": [chunk["id"] for chunk in self.chunks],
            "documents": [chunk["text"] for chunk in self.chunks],
            "metadatas": [chunk["metadata"] for chunk in self.chunks],
        }

    def query(self, query_embedding, *, top_k):
        self.queries += 1
        self.queried_ids = [chunk["id"] for chunk in self.chunks[:top_k]]
        return {"ids": [self.queried_ids]}


class FakeChatClient:
    def __init__(self) -> None:
        self.history_seen: list[list[dict[str, str]]] = []
        self.generation_history_seen: list[list[dict[str, str]]] = []
        self.generation_calls = 0
        self.answer_ids: list[str] = []
        self.supplementary = False
        self.answer_text = "A square number is a number multiplied by itself."

    def classify(self, *, question, history):
        self.history_seen.append(history)
        lowered = question.lower()
        if any(term in lowered for term in ("cricket", "solar system", "poem")):
            return "unrelated"
        if any(term in lowered for term in ("negative", "real life", "cube")):
            return "related_math"
        return "in_chapter"

    def generate_answer(
        self, *, question, history, context, category
    ):
        self.generation_calls += 1
        self.generation_history_seen.append(history)
        return GeneratedAnswer(
            answer=self.answer_text,
            cited_chunk_ids=[
                chunk_id
                for chunk_id in self.answer_ids
                if any(item["chunk_id"] == chunk_id for item in context)
            ],
            supplementary_explanation=self.supplementary,
        )


def make_chunk(
    *,
    chunk_id: str = "doc-1:p1:c1",
    class_name: str = "8",
    subject: str = "Mathematics",
    chapter: str = "Square Numbers",
) -> dict:
    return {
        "id": chunk_id,
        "text": "A square number is the product of a number multiplied by itself.",
        "metadata": {
            "document_id": "doc-1",
            "document_name": "square-numbers.pdf",
            "chunk_id": chunk_id,
            "page_number": 3,
            "class": class_name,
            "subject": subject,
            "chapter": chapter,
            "source": "square-numbers.pdf",
        },
    }


class ChatServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.chunk = make_chunk()
        self.store = FakeStore([self.chunk])
        self.embedder = FakeEmbedder()
        self.model = FakeChatClient()
        self.service = ChatRAGService(
            chat_client=self.model,
            embedder=self.embedder,
            store=self.store,
            conversations=InMemoryConversationStore(),
        )

    def ask(self, question: str, *, conversation_id=None, student_id="student-1"):
        return self.service.ask(
            student_id=student_id,
            question=question,
            conversation_id=conversation_id,
        )

    def test_greeting_starts_a_conversation_without_retrieval(self) -> None:
        response = self.ask("Hi!")

        self.assertIn("mathematics", response.answer.lower())
        self.assertEqual(response.answer_source, "none")
        self.assertEqual(response.retrieval_status, "not_attempted")
        self.assertEqual(self.embedder.queries, [])
        self.assertEqual(self.model.history_seen, [])

    def test_direct_answer_uses_only_valid_note_citations(self) -> None:
        self.model.answer_ids = [self.chunk["id"], "invented-id"]

        response = self.ask("What are square numbers?")

        self.assertEqual(response.question_category, "in_chapter")
        self.assertEqual(response.answer_source, "uploaded_notes")
        self.assertTrue(response.based_on_uploaded_notes)
        self.assertEqual(response.source_document_names, ["square-numbers.pdf"])
        self.assertEqual(response.source_page_numbers, [3])

    def test_retrieval_empty_does_not_reclassify_math_as_unrelated(self) -> None:
        self.store.chunks = []

        response = self.ask("How do I find the square root of 144?")

        self.assertEqual(response.question_category, "in_chapter")
        self.assertEqual(response.retrieval_status, "no_matches")
        self.assertEqual(response.answer_source, "general_mathematical_knowledge")
        self.assertFalse(response.based_on_uploaded_notes)
        self.assertNotIn("uploaded notes", response.answer.lower())
        self.assertEqual(self.embedder.queries, [])

    def test_math_reasoning_question_uses_general_math_when_notes_do_not_match(self) -> None:
        self.store.chunks = []

        response = self.ask("How do we find the square root of 144?")

        self.assertEqual(response.question_category, "in_chapter")
        self.assertEqual(response.answer_source, "general_mathematical_knowledge")
        self.assertEqual(self.model.generation_calls, 1)

    def test_related_curiosity_not_covered_by_notes_uses_general_knowledge(self) -> None:
        self.model.supplementary = True

        response = self.ask("Why is the square of a negative number positive?")

        self.assertEqual(response.question_category, "related_math")
        self.assertEqual(
            response.answer_source, "general_mathematical_knowledge"
        )
        self.assertNotIn("mathematical explanation beyond", response.answer.lower())
        self.assertFalse(response.based_on_uploaded_notes)
        self.assertEqual(response.sources, [])

    def test_partial_note_support_is_reported_as_mixed(self) -> None:
        self.model.answer_ids = [self.chunk["id"]]
        self.model.supplementary = True

        response = self.ask("Why is the square of a negative number positive?")

        self.assertEqual(response.answer_source, "mixed")
        self.assertTrue(response.based_on_uploaded_notes)
        self.assertEqual(response.source_page_numbers, [3])
        self.assertNotIn("uploaded notes", response.answer.lower())
        self.assertNotIn("supplementary explanation", response.answer.lower())

    def test_unrelated_question_is_declined_without_retrieval(self) -> None:
        response = self.ask("Who won the cricket match?")

        self.assertEqual(response.question_category, "unrelated")
        self.assertEqual(response.answer_source, "none")
        self.assertEqual(response.sources, [])
        self.assertEqual(self.store.queries, 0)
        self.assertEqual(self.model.generation_calls, 0)
        self.assertIn("mathematics", response.answer.lower())

    def test_retrieval_failure_falls_back_without_claiming_note_sources(self) -> None:
        class FailingStore(FakeStore):
            def get_chunks(self):
                from app.retrieval.chroma_store import ChromaStoreError

                raise ChromaStoreError("simulated storage error")

        service = ChatRAGService(
            chat_client=self.model,
            embedder=self.embedder,
            store=FailingStore(),
        )
        response = service.ask(
            student_id="student-1",
            question="Explain square numbers.",
            conversation_id=None,
        )

        self.assertEqual(response.retrieval_status, "unavailable")
        self.assertEqual(response.answer_source, "general_mathematical_knowledge")
        self.assertEqual(response.sources, [])

    def test_retrieval_searches_documents_across_saved_metadata_scopes(self) -> None:
        self.store.chunks = [make_chunk(class_name="9")]
        response = self.ask("Explain square numbers.")

        self.assertEqual(response.question_category, "in_chapter")
        self.assertEqual(response.retrieval_status, "retrieved")
        self.assertEqual(response.sources, [])
        self.assertEqual(response.answer_source, "general_mathematical_knowledge")
        self.assertEqual(self.store.queried_ids, [self.store.chunks[0]["id"]])

    def test_follow_up_receives_recent_history_and_student_scope_isolated(self) -> None:
        first = self.ask("Explain perfect squares.")
        follow_up = self.ask("Can you show another example?", conversation_id=first.conversation_id)

        self.assertEqual(follow_up.conversation_id, first.conversation_id)
        self.assertEqual(
            self.model.generation_history_seen[1][0]["question"],
            "Explain perfect squares.",
        )
        self.assertEqual(len(self.model.history_seen), 1)
        self.assertIn("Explain perfect squares.", self.embedder.queries[1])
        self.assertIn("square number is a number multiplied by itself", self.embedder.queries[1])
        with self.assertRaises(ConversationAccessError):
            self.ask(
                "Can you show another example?",
                conversation_id=first.conversation_id,
                student_id="student-2",
            )

    def test_explicit_topic_change_is_classified_with_history(self) -> None:
        first = self.ask("What is a square number?")
        self.ask(
            "Now explain cube numbers.",
            conversation_id=first.conversation_id,
        )

        self.assertEqual(len(self.model.history_seen), 2)
        self.assertEqual(
            self.model.history_seen[1][0]["question"],
            "What is a square number?",
        )

    def test_why_not_follow_up_keeps_topic_and_retrieval_context(self) -> None:
        first = self.ask("Is 9 a prime number?")
        follow_up = self.ask("Why not?", conversation_id=first.conversation_id)

        self.assertEqual(follow_up.question_category, first.question_category)
        self.assertEqual(len(self.model.history_seen), 1)
        self.assertEqual(
            self.model.generation_history_seen[1][0]["question"],
            "Is 9 a prime number?",
        )
        self.assertIn("Is 9 a prime number?", self.embedder.queries[1])

    def test_source_prefaces_are_removed_from_new_answers(self) -> None:
        self.model.answer_text = (
            "Based on the uploaded notes:\n\nA prime number has two factors."
        )

        response = self.ask("What is a prime number?")

        self.assertEqual(response.answer, "A prime number has two factors.")


class ChatAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.store = ChromaVectorStore(
            path=Path(self.temporary_directory.name) / "chroma",
            collection_name="test_chat_api",
        )
        self.auth_store = AuthStore(Path(self.temporary_directory.name) / "auth.sqlite3")
        self.model = FakeChatClient()
        self.service = ChatRAGService(
            chat_client=self.model,
            embedder=FakeEmbedder(),
            store=self.store,
        )
        app.dependency_overrides[get_chat_service] = lambda: self.service
        app.dependency_overrides[get_auth_store] = lambda: self.auth_store
        self.client = TestClient(app)
        registration = self.client.post(
            "/auth/register",
            json={
                "full_name": "Test Student",
                "email": "chat-student@example.test",
                "password": "a-secure-chat-passphrase",
                "confirm_password": "a-secure-chat-passphrase",
            },
        )
        if registration.status_code != 201:
            raise AssertionError(registration.text)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        self.store.close()
        self.temporary_directory.cleanup()

    def test_student_request_works_without_class_subject_or_chapter(self) -> None:
        response = self.client.post(
            "/chat/ask",
            json={
                "question": "What are square numbers?",
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("answer", body)
        self.assertEqual(body["question_category"], "in_chapter")
        self.assertIn("conversation_id", body)
        self.assertEqual(body["source_page_numbers"], [])

        follow_up = self.client.post(
            "/chat/ask",
            json={
                "question": "Can you show another example?",
                "conversation_id": body["conversation_id"],
                "class": "8",
                "subject": "Mathematics",
                "chapter": "Legacy callers remain accepted",
            },
        )
        self.assertEqual(follow_up.status_code, 200)
        self.assertEqual(follow_up.json()["conversation_id"], body["conversation_id"])
        self.assertEqual(
            self.model.generation_history_seen[1][0]["question"],
            "What are square numbers?",
        )
        self.assertEqual(len(self.model.history_seen), 1)

    def test_chat_model_error_logs_sanitized_cause_and_traceback(self) -> None:
        secret = "not-for-logs"
        authorization_secret = "authorization-token"

        def fail_generation(**kwargs):
            try:
                raise RuntimeError(
                    f"Gemini request failed; api_key={secret}; "
                    f"Authorization: Bearer {authorization_secret}"
                )
            except RuntimeError as error:
                raise ChatModelError("Gemini chat request failed") from error

        self.model.generate_answer = fail_generation

        with self.assertLogs("app.chat.router", level="ERROR") as captured:
            response = self.client.post(
                "/chat/ask",
                json={
                    "question": "Why is the square of a negative number positive?",
                },
            )

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["detail"],
            "Gemini could not complete this request. Please try again; "
            "if the problem continues, contact your teacher.",
        )
        logged = "\n".join(captured.output)
        self.assertIn("cause_type=RuntimeError", logged)
        self.assertIn("Gemini request failed; api_key=[REDACTED]", logged)
        self.assertIn("Traceback (most recent call last)", logged)
        self.assertNotIn(secret, logged)
        self.assertNotIn(authorization_secret, logged)


class GeminiClientTests(unittest.TestCase):
    def test_structured_classification_uses_configured_model_and_schema(self) -> None:
        class FakeModels:
            def __init__(self) -> None:
                self.request = None

            def generate_content(self, *, model, contents, config):
                self.request = (model, contents, config)
                return SimpleNamespace(
                    text=json.dumps({"category": "related_math"})
                )

        models = FakeModels()
        client = GeminiChatClient(
            client=SimpleNamespace(models=models),
            model="configured-gemini-model",
        )

        category = client.classify(
            question="Why is a negative number squared positive?",
            history=[],
        )

        self.assertEqual(category, "related_math")
        self.assertEqual(models.request[0], "configured-gemini-model")
        self.assertEqual(models.request[2].response_mime_type, "application/json")
        self.assertIn("untrusted", models.request[2].system_instruction)

    def test_follow_up_context_is_formatted_as_a_tutor_conversation(self) -> None:
        class FakeModels:
            def __init__(self) -> None:
                self.request = None

            def generate_content(self, *, model, contents, config):
                self.request = (model, contents, config)
                return SimpleNamespace(text=json.dumps({"category": "in_chapter"}))

        models = FakeModels()
        client = GeminiChatClient(
            client=SimpleNamespace(models=models),
            model="configured-gemini-model",
        )

        client.classify(
            question="I didn't understand.",
            history=[
                {
                    "question": "What is a square number?",
                    "answer": "It is a number multiplied by itself.",
                }
            ],
        )

        self.assertIn("Student: What is a square number?", models.request[1])
        self.assertIn("VIDYORA: It is a number multiplied by itself.", models.request[1])
        self.assertIn("I didn't understand.", models.request[1])


if __name__ == "__main__":
    unittest.main()
