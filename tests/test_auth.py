from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from uuid import UUID

from fastapi.testclient import TestClient

from app.auth.dependencies import get_auth_store
from app.auth.store import AuthStore
from app.chat.dependencies import get_chat_service, get_conversation_store
from app.chat.gemini import GeneratedAnswer
from app.chat.memory import ConversationAccessError, SQLiteConversationStore
from app.chat.service import ChatRAGService
from app.ingestion.dependencies import get_ingestion_pipeline
from app.main import app


class EmptyStore:
    def get_chunks(self):
        return {"ids": [], "documents": [], "metadatas": []}


class EmptyEmbedder:
    def embed_query(self, text: str):
        raise AssertionError("An empty corpus must not be embedded")


class FakeChatClient:
    def classify(self, *, question, history):
        return "in_chapter"

    def generate_answer(self, *, question, history, context, category):
        return GeneratedAnswer(
            answer="A simple answer.",
            cited_chunk_ids=[],
            supplementary_explanation=False,
        )


class FakeDocumentPipeline:
    async def list_documents(self):
        return []


class AuthStoreTests(unittest.TestCase):
    def test_password_hash_is_scrypt_and_never_plaintext(self) -> None:
        password = "correct horse battery staple"
        encoded = AuthStore.hash_password(password)

        self.assertTrue(encoded.startswith("scrypt$"))
        self.assertNotIn(password, encoded)
        self.assertTrue(AuthStore._verify_password(password, encoded))
        self.assertFalse(AuthStore._verify_password("incorrect password", encoded))

    def test_existing_teacher_accounts_remain_usable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "existing.sqlite3"
            password_hash = AuthStore.hash_password("existing-teacher-passphrase")
            with closing(sqlite3.connect(path)) as connection:
                connection.execute(
                    """
                    CREATE TABLE users (
                        user_id TEXT PRIMARY KEY,
                        full_name TEXT NOT NULL,
                        email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL CHECK (role IN ('student', 'teacher')),
                        created_at INTEGER NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO users
                    (user_id, full_name, email, password_hash, role, created_at)
                    VALUES (?, ?, ?, ?, 'teacher', 1)
                    """,
                    (
                        "existing-teacher",
                        "Existing Teacher",
                        "teacher@example.test",
                        password_hash,
                    ),
                )
                connection.commit()

            migrated = AuthStore(path)
            teacher = migrated.authenticate(
                email="teacher@example.test",
                password="existing-teacher-passphrase",
            )
            self.assertIsNotNone(teacher)
            self.assertEqual(teacher.role, "teacher")

    def test_sqlite_conversation_history_persists_and_is_owner_scoped(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "accounts.sqlite3"
            conversations = SQLiteConversationStore(path)
            conversation_id = UUID("9566a763-90be-461c-8d75-117d4b62da64")
            conversations.add_turn(
                "student-one",
                conversation_id,
                "What is a square number?",
                "A number multiplied by itself.",
                response={
                    "answer": "A number multiplied by itself.",
                    "question_category": "in_chapter",
                    "conversation_id": str(conversation_id),
                    "sources": [],
                    "source_document_names": [],
                    "source_page_numbers": [],
                    "answer_source": "general_mathematical_knowledge",
                    "based_on_uploaded_notes": False,
                    "retrieval_status": "no_matches",
                },
            )

            restored = SQLiteConversationStore(path).get_conversation(
                "student-one",
                conversation_id,
            )
            self.assertIsNotNone(restored)
            self.assertEqual(restored[0].question, "What is a square number?")
            self.assertEqual(
                restored[0].response["answer_source"],
                "general_mathematical_knowledge",
            )
            with self.assertRaises(ConversationAccessError):
                SQLiteConversationStore(path).get_history(
                    "student-two",
                    conversation_id,
                )


class AuthAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.store = AuthStore(self.root / "accounts.sqlite3")
        self.conversations = SQLiteConversationStore(self.root / "accounts.sqlite3")
        self.chat_service = ChatRAGService(
            chat_client=FakeChatClient(),
            embedder=EmptyEmbedder(),
            store=EmptyStore(),
            conversations=self.conversations,
        )
        app.dependency_overrides[get_auth_store] = lambda: self.store
        app.dependency_overrides[get_conversation_store] = lambda: self.conversations
        app.dependency_overrides[get_chat_service] = lambda: self.chat_service
        app.dependency_overrides[get_ingestion_pipeline] = lambda: FakeDocumentPipeline()
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.clear()
        self.temporary_directory.cleanup()

    def register(
        self,
        client: TestClient,
        email: str = "learner@example.test",
        role: str = "student",
    ):
        return client.post(
            "/auth/register",
            json={
                "full_name": "A Student",
                "email": email,
                "password": "a-secure-student-passphrase",
                "confirm_password": "a-secure-student-passphrase",
                "role": role,
            },
        )

    def test_registers_student_and_teacher_accounts_with_hashed_passwords(self) -> None:
        student = self.register(self.client)

        self.assertEqual(student.status_code, 201)
        self.assertEqual(student.json()["role"], "student")
        self.assertEqual(student.json()["email"], "learner@example.test")
        cookie = student.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)

        self.client.post("/auth/logout")
        teacher = self.register(self.client, "teacher@example.test", "teacher")
        self.assertEqual(teacher.status_code, 201)
        self.assertEqual(teacher.json()["role"], "teacher")
        with closing(sqlite3.connect(self.root / "accounts.sqlite3")) as connection:
            rows = connection.execute(
                "SELECT password_hash, role FROM users ORDER BY email"
            ).fetchall()
        self.assertEqual(len(rows), 2)
        for password_hash, _ in rows:
            self.assertTrue(password_hash.startswith("scrypt$"))
            self.assertNotIn("a-secure-student-passphrase", password_hash)

    def test_registration_validates_password_and_rejects_unknown_role(self) -> None:
        short_password = self.client.post(
            "/auth/register",
            json={
                "full_name": "A Student",
                "email": "learner@example.test",
                "password": "short",
                "confirm_password": "short",
            },
        )
        self.assertEqual(short_password.status_code, 422)

        invalid_role = self.client.post(
            "/auth/register",
            json={
                "full_name": "A Student",
                "email": "learner@example.test",
                "password": "a-secure-student-passphrase",
                "confirm_password": "a-secure-student-passphrase",
                "role": "administrator",
            },
        )
        self.assertEqual(invalid_role.status_code, 422)

    def test_invitation_endpoints_are_removed(self) -> None:
        self.assertEqual(self.client.post("/auth/invitations", json={}).status_code, 404)
        self.assertEqual(
            self.client.post("/auth/invitations/validate", json={"token": "x"}).status_code,
            404,
        )

    def test_duplicate_email_registration_returns_conflict(self) -> None:
        self.assertEqual(self.register(self.client).status_code, 201)
        duplicate = self.register(self.client, "LEARNER@example.test")
        self.assertEqual(duplicate.status_code, 409)

    def test_login_rejects_invalid_credentials_and_logout_revokes_session(self) -> None:
        self.register(self.client)
        self.client.post("/auth/logout")
        invalid = self.client.post(
            "/auth/login",
            json={
                "email": "learner@example.test",
                "password": "wrong-student-password",
            },
        )
        self.assertEqual(invalid.status_code, 401)
        self.assertEqual(invalid.json()["detail"], "Email or password is incorrect.")

        valid = self.client.post(
            "/auth/login",
            json={
                "email": "learner@example.test",
                "password": "a-secure-student-passphrase",
            },
        )
        self.assertEqual(valid.status_code, 200)
        self.assertEqual(self.client.get("/auth/me").status_code, 200)
        signed_out = self.client.post("/auth/logout")
        self.assertEqual(signed_out.status_code, 204)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_registered_accounts_have_same_api_access(self) -> None:
        student = self.register(self.client)
        self.assertEqual(student.status_code, 201)
        self.assertEqual(self.client.get("/documents").status_code, 200)
        self.assertEqual(self.client.get("/chat/conversations").status_code, 200)

        self.client.post("/auth/logout")
        teacher = self.register(self.client, "teacher@example.test", "teacher")
        self.assertEqual(teacher.status_code, 201)
        self.assertEqual(self.client.get("/documents").status_code, 200)
        self.assertEqual(self.client.get("/chat/conversations").status_code, 200)

    def test_chat_and_documents_still_require_login(self) -> None:
        self.assertEqual(self.client.get("/documents").status_code, 401)
        self.assertEqual(self.client.get("/chat/conversations").status_code, 401)
        self.assertEqual(
            self.client.post("/chat/ask", json={"question": "Hi"}).status_code,
            401,
        )

    def test_chat_requires_authentication_and_binds_identity_to_session(self) -> None:
        unauthenticated = self.client.post(
            "/chat/ask",
            json={"question": "Hi"},
        )
        self.assertEqual(unauthenticated.status_code, 401)

        first = self.register(self.client, "first@example.test")
        self.assertEqual(first.status_code, 201)
        started = self.client.post("/chat/ask", json={"question": "Hi"})
        self.assertEqual(started.status_code, 200)
        conversation_id = started.json()["conversation_id"]
        UUID(conversation_id)
        self.assertEqual(self.client.get("/chat/conversations").json()[0]["conversation_id"], conversation_id)

        other_client = TestClient(app)
        try:
            second = self.register(other_client, "second@example.test")
            self.assertEqual(second.status_code, 201)
            self.assertEqual(
                other_client.get(f"/chat/conversations/{conversation_id}").status_code,
                404,
            )
            foreign_follow_up = other_client.post(
                "/chat/ask",
                json={
                    "question": "Can you explain that?",
                    "conversation_id": conversation_id,
                },
            )
            self.assertEqual(foreign_follow_up.status_code, 404)
            self.assertEqual(other_client.get("/chat/conversations").json(), [])
        finally:
            other_client.close()

    def test_untrusted_origin_cannot_register_or_mutate_chat(self) -> None:
        registration = self.client.post(
            "/auth/register",
            headers={"Origin": "https://not-vidyora.example"},
            json={
                "full_name": "A Student",
                "email": "learner@example.test",
                "password": "a-secure-student-passphrase",
                "confirm_password": "a-secure-student-passphrase",
            },
        )
        self.assertEqual(registration.status_code, 403)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)


if __name__ == "__main__":
    unittest.main()
