import logging
import re
from typing import Any
from uuid import UUID, uuid4

from app.chat.gemini import GeminiChatClient
from app.chat.memory import (
    ConversationStore,
    ConversationTurn,
    InMemoryConversationStore,
)
from app.chat.models import AnswerSource, ChatResponse, ChatSource, QuestionCategory
from app.retrieval.chroma_store import ChromaStoreError, ChromaVectorStore
from app.retrieval.embeddings import GeminiEmbedder, GeminiEmbeddingError

logger = logging.getLogger(__name__)
TOKEN_PATTERN = re.compile(r"[^\W_]+", re.UNICODE)
GREETING_PATTERN = re.compile(
    r"^(?:hi|hello|hey|good morning|good afternoon|good evening|namaste)[.!? ]*$",
    re.IGNORECASE,
)
CONTEXTUAL_FOLLOWUP_PATTERN = re.compile(
    r"^(?:"
    r"i(?:\s+really)?\s+(?:did not|didn't|do not|don't)\s+understand"
    r"|explain(?:\s+it)?\s+(?:again|more simply|in simpler (?:words|terms)|step by step)"
    r"|(?:can you )?(?:give|show)(?: me)?\s+(?:another|a different|an additional|a real[- ]life)\s+(?:example|way)"
    r"|why(?:\s+not|\s+is that)?\s*[.!?]?$"
    r"|how did you get\b"
    r"|explain the multiplication\b"
    r"|can you explain(?: it| that)?(?:\s+step by step)?"
    r"|what does (?:that|it) mean"
    r")",
    re.IGNORECASE,
)
SOURCE_PREFACE_PATTERN = re.compile(
    r"^(?:"
    r"based on (?:the )?uploaded notes"
    r"(?:, with an additional mathematical explanation)?"
    r"|additional mathematical explanation beyond the uploaded notes"
    r")\s*:\s*",
    re.IGNORECASE,
)
RECIPROCAL_RANK_CONSTANT = 60
MAX_CONTEXT_CHUNKS = 6
MAX_CONTEXT_CHARS = 14000
MAX_RETRIEVAL_HISTORY_ANSWER_CHARS = 1200

DECLINE_ANSWER = "I can help with mathematics. Could you ask a question about a maths topic?"
GREETING_ANSWER = "Hello! I’m ready to help with mathematics. What would you like to work on?"


class ChatRAGService:
    def __init__(
        self,
        *,
        chat_client: GeminiChatClient,
        embedder: GeminiEmbedder,
        store: ChromaVectorStore,
        conversations: ConversationStore | None = None,
    ) -> None:
        self.chat_client = chat_client
        self.embedder = embedder
        self.store = store
        self.conversations = conversations or InMemoryConversationStore()

    def ask(
        self,
        *,
        student_id: str,
        question: str,
        conversation_id: UUID | None,
    ) -> ChatResponse:
        active_conversation_id = conversation_id or uuid4()
        history_turns = self.conversations.get_history(
            student_id, active_conversation_id
        )
        history = [
            {
                "question": turn.question,
                "answer": self._strip_source_preface(turn.answer),
            }
            for turn in history_turns
        ]

        if GREETING_PATTERN.fullmatch(question.strip()):
            answer = GREETING_ANSWER
            response = ChatResponse(
                answer=answer,
                question_category="in_chapter",
                conversation_id=active_conversation_id,
                sources=[],
                source_document_names=[],
                source_page_numbers=[],
                answer_source="none",
                based_on_uploaded_notes=False,
                retrieval_status="not_attempted",
            )
            self.conversations.add_turn(
                student_id,
                active_conversation_id,
                question,
                response.answer,
                response=response.model_dump(mode="json"),
            )
            return response

        category = self._inherited_followup_category(question, history_turns)
        if category is None:
            category = self.chat_client.classify(
                question=question,
                history=history,
            )

        if category == "unrelated":
            answer = DECLINE_ANSWER
            response = ChatResponse(
                answer=answer,
                question_category=category,
                conversation_id=active_conversation_id,
                sources=[],
                source_document_names=[],
                source_page_numbers=[],
                answer_source="none",
                based_on_uploaded_notes=False,
                retrieval_status="not_attempted",
            )
            self.conversations.add_turn(
                student_id,
                active_conversation_id,
                question,
                response.answer,
                response=response.model_dump(mode="json"),
            )
            return response

        context: list[dict[str, Any]] = []
        retrieval_status = "no_matches"
        try:
            retrieval_question = self._retrieval_question(question, history)
            context = self._retrieve(question=retrieval_question)
            if context:
                retrieval_status = "retrieved"
        except (GeminiEmbeddingError, ChromaStoreError) as error:
            retrieval_status = "unavailable"
            logger.warning(
                "Chat retrieval unavailable; continuing with general knowledge (%s)",
                type(error).__name__,
            )

        draft = self.chat_client.generate_answer(
            question=question,
            history=history,
            context=context,
            category=category,
        )
        allowed_chunks = {chunk["chunk_id"]: chunk for chunk in context}
        cited_ids = list(
            dict.fromkeys(
                chunk_id
                for chunk_id in draft.cited_chunk_ids
                if chunk_id in allowed_chunks
            )
        )
        cited_chunks = [allowed_chunks[chunk_id] for chunk_id in cited_ids]

        supplementary = draft.supplementary_explanation or not cited_chunks
        if cited_chunks and supplementary:
            answer_source: AnswerSource = "mixed"
        elif cited_chunks:
            answer_source = "uploaded_notes"
        else:
            answer_source = "general_mathematical_knowledge"
        answer = self._strip_source_preface(draft.answer)

        sources = self._unique_sources(cited_chunks)
        response = ChatResponse(
            answer=answer,
            question_category=category,
            conversation_id=active_conversation_id,
            sources=sources,
            source_document_names=list(
                dict.fromkeys(source.document_name for source in sources)
            ),
            source_page_numbers=sorted(
                {source.page_number for source in sources}
            ),
            answer_source=answer_source,
            based_on_uploaded_notes=bool(cited_chunks),
            retrieval_status=retrieval_status,
        )
        self.conversations.add_turn(
            student_id,
            active_conversation_id,
            question,
            response.answer,
            response=response.model_dump(mode="json"),
        )
        return response

    @staticmethod
    def _inherited_followup_category(
        question: str,
        history_turns: list[ConversationTurn],
    ) -> QuestionCategory | None:
        if not history_turns or not CONTEXTUAL_FOLLOWUP_PATTERN.match(question.strip()):
            return None
        previous_response = history_turns[-1].response
        if not isinstance(previous_response, dict):
            return None
        category = previous_response.get("question_category")
        if category in ("in_chapter", "related_math", "unrelated"):
            return category
        return None

    @staticmethod
    def _strip_source_preface(answer: str) -> str:
        return SOURCE_PREFACE_PATTERN.sub("", answer.strip(), count=1).strip()

    @staticmethod
    def _retrieval_question(
        question: str,
        history: list[dict[str, str]],
    ) -> str:
        if not history or not CONTEXTUAL_FOLLOWUP_PATTERN.match(question.strip()):
            return question

        previous = history[-1]
        previous_question = previous["question"][:500]
        previous_answer = previous["answer"][:MAX_RETRIEVAL_HISTORY_ANSWER_CHARS]
        return (
            f"Current follow-up: {question}\n"
            f"Previous student question: {previous_question}\n"
            f"Previous tutor explanation: {previous_answer}"
        )

    def _retrieve(
        self,
        *,
        question: str,
    ) -> list[dict[str, Any]]:
        corpus = self.store.get_chunks()
        ids = corpus.get("ids", [])
        documents = corpus.get("documents", [])
        metadatas = corpus.get("metadatas", [])
        if not ids:
            return []

        by_id = {
            chunk_id: {
                "chunk_id": chunk_id,
                "text": document,
                "metadata": metadata or {},
            }
            for chunk_id, document, metadata in zip(
                ids, documents, metadatas, strict=True
            )
        }
        query_embedding = self.embedder.embed_query(question)
        semantic = self.store.query(
            query_embedding,
            top_k=min(MAX_CONTEXT_CHUNKS * 3, len(ids)),
        )
        semantic_ids = semantic.get("ids", [[]])[0]

        tokenized_corpus = [
            TOKEN_PATTERN.findall(document.lower()) for document in documents
        ]
        bm25_ranks: list[str] = []
        if tokenized_corpus:
            from rank_bm25 import BM25Okapi

            bm25 = BM25Okapi(tokenized_corpus)
            scores = bm25.get_scores(TOKEN_PATTERN.findall(question.lower()))
            bm25_ranks = [
                ids[index]
                for index in sorted(
                    range(len(ids)),
                    key=lambda index: scores[index],
                    reverse=True,
                )[: MAX_CONTEXT_CHUNKS * 3]
            ]

        fused_scores: dict[str, float] = {}
        for ranked_ids in (semantic_ids, bm25_ranks):
            seen = set()
            rank = 0
            for chunk_id in ranked_ids:
                if chunk_id in seen or chunk_id not in by_id:
                    continue
                seen.add(chunk_id)
                rank += 1
                fused_scores[chunk_id] = fused_scores.get(chunk_id, 0.0) + (
                    1 / (RECIPROCAL_RANK_CONSTANT + rank)
                )

        ranked_chunks = sorted(
            fused_scores,
            key=lambda chunk_id: fused_scores[chunk_id],
            reverse=True,
        )
        selected = []
        context_characters = 0
        for chunk_id in ranked_chunks:
            chunk = by_id[chunk_id]
            metadata = chunk["metadata"]
            document_name = metadata.get("document_name")
            page_number = metadata.get("page_number")
            if not isinstance(document_name, str) or not isinstance(page_number, int):
                logger.warning("Skipping a retrieved chunk with invalid source metadata")
                continue
            text = chunk["text"]
            if not isinstance(text, str) or not text.strip():
                continue
            if context_characters + len(text) > MAX_CONTEXT_CHARS:
                continue
            selected.append(
                {
                    "chunk_id": chunk_id,
                    "document_name": document_name,
                    "page_number": page_number,
                    "text": text,
                }
            )
            context_characters += len(text)
            if len(selected) == MAX_CONTEXT_CHUNKS:
                break

        return selected

    @staticmethod
    def _unique_sources(chunks: list[dict[str, Any]]) -> list[ChatSource]:
        seen = set()
        sources = []
        for chunk in chunks:
            key = (chunk["document_name"], chunk["page_number"])
            if key in seen:
                continue
            seen.add(key)
            sources.append(
                ChatSource(
                    document_name=chunk["document_name"],
                    page_number=chunk["page_number"],
                )
            )
        return sources
