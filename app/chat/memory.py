from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
import json
import sqlite3
from threading import RLock
import time
from pathlib import Path
from typing import Any, Iterator, Protocol
from uuid import UUID


@dataclass(frozen=True)
class ConversationTurn:
    question: str
    answer: str
    response: dict[str, Any] | None = None


class ConversationAccessError(Exception):
    pass


class ConversationStore(Protocol):
    def get_history(
        self, student_id: str, conversation_id: UUID
    ) -> list[ConversationTurn]: ...

    def add_turn(
        self,
        student_id: str,
        conversation_id: UUID,
        question: str,
        answer: str,
        response: dict[str, Any] | None = None,
    ) -> None: ...


class InMemoryConversationStore:
    def __init__(self, *, max_conversations: int = 1000, max_turns: int = 8) -> None:
        if max_conversations < 1 or max_turns < 1:
            raise ValueError("Conversation limits must be positive")
        self.max_conversations = max_conversations
        self.max_turns = max_turns
        self._conversations: OrderedDict[
            tuple[str, UUID], list[ConversationTurn]
        ] = OrderedDict()
        self._lock = RLock()

    def get_history(self, student_id: str, conversation_id: UUID) -> list[ConversationTurn]:
        key = (student_id, conversation_id)
        with self._lock:
            turns = self._conversations.get(key)
            if turns is None:
                if any(existing_id == conversation_id for _, existing_id in self._conversations):
                    raise ConversationAccessError
                return []
            self._conversations.move_to_end(key)
            return list(turns)

    def add_turn(
        self,
        student_id: str,
        conversation_id: UUID,
        question: str,
        answer: str,
        response: dict[str, Any] | None = None,
    ) -> None:
        key = (student_id, conversation_id)
        with self._lock:
            if any(
                existing_id == conversation_id and existing_student != student_id
                for existing_student, existing_id in self._conversations
            ):
                raise ConversationAccessError
            turns = self._conversations.setdefault(key, [])
            turns.append(
                ConversationTurn(
                    question=question,
                    answer=answer,
                    response=response,
                )
            )
            del turns[:-self.max_turns]
            self._conversations.move_to_end(key)
            while len(self._conversations) > self.max_conversations:
                self._conversations.popitem(last=False)


class SQLiteConversationStore:
    def __init__(self, path: Path, *, max_turns: int = 8) -> None:
        if max_turns < 1:
            raise ValueError("max_turns must be positive")
        self.path = path
        self.max_turns = max_turns
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    conversation_id TEXT PRIMARY KEY,
                    student_id TEXT NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS conversations_student_updated_idx
                    ON conversations(student_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS conversation_turns (
                    turn_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id)
                        ON DELETE CASCADE,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    response_json TEXT,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS conversation_turns_conversation_idx
                    ON conversation_turns(conversation_id, turn_id);
                """
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def get_history(
        self, student_id: str, conversation_id: UUID
    ) -> list[ConversationTurn]:
        with self._connect() as connection:
            conversation = connection.execute(
                "SELECT student_id FROM conversations WHERE conversation_id = ?",
                (str(conversation_id),),
            ).fetchone()
            if conversation is None:
                return []
            if conversation["student_id"] != student_id:
                raise ConversationAccessError
            rows = connection.execute(
                """
                SELECT question, answer, response_json
                FROM conversation_turns
                WHERE conversation_id = ?
                ORDER BY turn_id DESC
                LIMIT ?
                """,
                (str(conversation_id), self.max_turns),
            ).fetchall()
        return [
            ConversationTurn(
                question=row["question"],
                answer=row["answer"],
                response=json.loads(row["response_json"])
                if row["response_json"]
                else None,
            )
            for row in reversed(rows)
        ]

    def add_turn(
        self,
        student_id: str,
        conversation_id: UUID,
        question: str,
        answer: str,
        response: dict[str, Any] | None = None,
    ) -> None:
        conversation_key = str(conversation_id)
        now = int(time.time())
        response_json = json.dumps(response, ensure_ascii=False) if response else None
        with self._connect() as connection:
            conversation = connection.execute(
                "SELECT student_id FROM conversations WHERE conversation_id = ?",
                (conversation_key,),
            ).fetchone()
            if conversation is not None and conversation["student_id"] != student_id:
                raise ConversationAccessError
            if conversation is None:
                connection.execute(
                    """
                    INSERT INTO conversations
                        (conversation_id, student_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (conversation_key, student_id, now, now),
                )
            turn_id = connection.execute(
                """
                INSERT INTO conversation_turns
                    (conversation_id, question, answer, response_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (conversation_key, question, answer, response_json, now),
            ).lastrowid
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (now, conversation_key),
            )
            connection.execute(
                """
                DELETE FROM conversation_turns
                WHERE conversation_id = ? AND turn_id NOT IN (
                    SELECT turn_id FROM conversation_turns
                    WHERE conversation_id = ?
                    ORDER BY turn_id DESC LIMIT ?
                )
                """,
                (conversation_key, conversation_key, self.max_turns),
            )
        if turn_id is None:
            raise RuntimeError("The conversation turn was not saved.")

    def list_conversations(self, student_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT conversations.conversation_id, conversations.updated_at,
                       (SELECT question FROM conversation_turns
                        WHERE conversation_turns.conversation_id = conversations.conversation_id
                        ORDER BY turn_id DESC LIMIT 1) AS last_question
                FROM conversations
                WHERE conversations.student_id = ?
                ORDER BY conversations.updated_at DESC
                """,
                (student_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_conversation(
        self, student_id: str, conversation_id: UUID
    ) -> list[ConversationTurn] | None:
        with self._connect() as connection:
            conversation = connection.execute(
                "SELECT student_id FROM conversations WHERE conversation_id = ?",
                (str(conversation_id),),
            ).fetchone()
            if conversation is None:
                return None
            if conversation["student_id"] != student_id:
                raise ConversationAccessError
        return self.get_history(student_id, conversation_id)
