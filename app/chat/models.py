from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

QuestionCategory = Literal["in_chapter", "related_math", "unrelated"]
AnswerSource = Literal[
    "uploaded_notes",
    "general_mathematical_knowledge",
    "mixed",
    "none",
]


class ChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=4000)
    conversation_id: UUID | None = None

    @field_validator("question")
    @classmethod
    def reject_blank_values(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field must not be blank")
        return normalized


class ChatSource(BaseModel):
    document_name: str
    page_number: int


class ChatResponse(BaseModel):
    answer: str
    question_category: QuestionCategory
    conversation_id: UUID
    sources: list[ChatSource]
    source_document_names: list[str]
    source_page_numbers: list[int]
    answer_source: AnswerSource
    based_on_uploaded_notes: bool
    retrieval_status: Literal[
        "retrieved", "no_matches", "unavailable", "not_attempted"
    ]


class ConversationTurnResponse(BaseModel):
    question: str
    answer: str
    response: ChatResponse | None = None


class ConversationResponse(BaseModel):
    conversation_id: UUID
    turns: list[ConversationTurnResponse]


class ConversationSummary(BaseModel):
    conversation_id: UUID
    updated_at: int
    last_question: str
