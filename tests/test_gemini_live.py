import os
import time
import unittest

from app.config import get_settings
from app.chat.gemini import GeminiChatClient
from app.chat.memory import InMemoryConversationStore
from app.chat.service import ChatRAGService
from app.retrieval.embeddings import GeminiEmbedder
from google import genai


@unittest.skipUnless(
    os.getenv("RUN_GEMINI_INTEGRATION_TESTS") == "1",
    "Set RUN_GEMINI_INTEGRATION_TESTS=1 to call the real Gemini API",
)
class GeminiLiveIntegrationTests(unittest.TestCase):
    def test_real_gemini_embedding_api(self) -> None:
        settings = get_settings()
        if settings.gemini_api_key is None:
            self.fail("GEMINI_API_KEY must be configured for this live integration test")

        embedder = GeminiEmbedder(
            api_key=settings.gemini_api_key,
            model=settings.gemini_embedding_model,
            batch_size=settings.embedding_batch_size,
        )
        embeddings = embedder.embed_documents(
            ["A teacher-approved mathematics document for an integration test."]
        )

        self.assertEqual(len(embeddings), 1)
        self.assertGreater(len(embeddings[0]), 0)

    def test_real_gemini_chat_classification_and_answer(self) -> None:
        settings = get_settings()
        if settings.gemini_api_key is None:
            self.fail("GEMINI_API_KEY must be configured for this live integration test")

        client = GeminiChatClient(
            client=genai.Client(api_key=settings.gemini_api_key),
            model=settings.gemini_model,
        )
        category = client.classify(
            question="Why is the square of a negative number positive?",
            history=[],
        )
        answer = client.generate_answer(
            question="Why is the square of a negative number positive?",
            history=[],
            context=[],
            category=category,
        )

        self.assertEqual(category, "related_math")
        self.assertTrue(answer.answer)

    def test_real_gemini_tutor_handles_contextual_follow_ups(self) -> None:
        settings = get_settings()
        if settings.gemini_api_key is None:
            self.fail("GEMINI_API_KEY must be configured for this live integration test")

        class EmptyStore:
            def get_chunks(self):
                return {"ids": [], "documents": [], "metadatas": []}

        class RateLimitedModels:
            def __init__(self, models):
                self.models = models
                self.last_request = None

            def generate_content(self, **kwargs):
                if self.last_request is not None:
                    elapsed = time.monotonic() - self.last_request
                    time.sleep(max(0, 4.2 - elapsed))
                self.last_request = time.monotonic()
                return self.models.generate_content(**kwargs)

        class RateLimitedClient:
            def __init__(self):
                self.client = genai.Client(api_key=settings.gemini_api_key)
                self.models = RateLimitedModels(self.client.models)

        service = ChatRAGService(
            chat_client=GeminiChatClient(
                client=RateLimitedClient(),
                model=settings.gemini_model,
            ),
            embedder=None,
            store=EmptyStore(),
            conversations=InMemoryConversationStore(),
        )

        def conversation(*questions: str) -> list[str]:
            conversation_id = None
            answers = []
            for question in questions:
                response = service.ask(
                    student_id="live-tutor-test",
                    question=question,
                    conversation_id=conversation_id,
                )
                conversation_id = response.conversation_id
                answers.append(response.answer)
            return answers

        understanding = conversation(
            "What is a square number?",
            "I didn't understand.",
            "Give me another example.",
        )
        self.assertIn("square", understanding[0].lower())
        self.assertNotEqual(understanding[0].strip(), understanding[1].strip())
        self.assertTrue(
            any(term in understanding[1].lower() for term in ("square", "squared", "side"))
        )
        self.assertNotIn("repeat your question", understanding[1].lower())
        self.assertNotEqual(understanding[1].strip(), understanding[2].strip())

        steps = conversation(
            "How do I calculate the square of 15?",
            "How did you get 225?",
            "Explain the multiplication.",
        )
        self.assertIn("225", steps[0])
        self.assertIn("15", steps[1])
        self.assertIn("225", steps[1])
        self.assertIn("225", steps[2])
        self.assertTrue(
            any(
                term in steps[2].lower()
                for term in ("row", "group", "times", "multiply", "×", "15 x 15")
            )
        )

        prime = conversation(
            "What is a prime number?",
            "Is 9 a prime number?",
            "Why not?",
        )
        self.assertIn("prime", prime[0].lower())
        self.assertTrue(
            any(term in prime[1].lower() for term in ("not", "no", "composite"))
        )
        self.assertIn("9", prime[2])
        self.assertIn("3", prime[2])

        factors = conversation(
            "Explain factors.",
            "Explain in simpler words.",
            "Give me a real-life example.",
        )
        self.assertIn("factor", factors[0].lower())
        self.assertNotEqual(factors[0].strip(), factors[1].strip())
        self.assertTrue(factors[2].strip())

        topic_change = conversation(
            "What is a square number?",
            "Now explain cube numbers.",
        )
        self.assertIn("cube", topic_change[1].lower())
        self.assertNotIn("square number is", topic_change[1].lower())

        for answer in understanding + steps + prime + factors + topic_change:
            self.assertFalse(
                answer.lower().startswith(
                    (
                        "based on the uploaded notes",
                        "based on uploaded notes",
                        "additional mathematical explanation",
                    )
                )
            )


if __name__ == "__main__":
    unittest.main()
