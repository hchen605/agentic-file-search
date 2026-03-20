"""
Indexed learning and quiz interactions built on top of corpus search.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from google.genai import Client as GenAIClient
from google.genai.types import HttpOptions
from pydantic import BaseModel, Field

from .embeddings import EmbeddingProvider
from .index_config import resolve_db_path
from .search import IndexedQueryEngine, SearchHit
from .storage import DuckDBStorage


class LearningGuide(BaseModel):
    """Structured study output for learn mode."""

    title: str
    overview: str
    key_points: list[str] = Field(default_factory=list)
    study_questions: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class QuizQuestion(BaseModel):
    """Structured question output for quiz mode."""

    question: str
    hint: str
    expected_answer: str
    explanation: str
    sources: list[str] = Field(default_factory=list)


class QuizEvaluation(BaseModel):
    """Structured grading output for a submitted answer."""

    verdict: Literal["correct", "partial", "incorrect"]
    score: int = Field(ge=0, le=100)
    feedback: str
    ideal_answer: str


@dataclass(frozen=True)
class RetrievedPassage:
    """A compact passage used as prompt context."""

    doc_id: str
    relative_path: str
    absolute_path: str
    text: str
    matched_by: str
    score: float

    @classmethod
    def from_hit(cls, hit: SearchHit) -> "RetrievedPassage":
        return cls(
            doc_id=hit.doc_id,
            relative_path=hit.relative_path,
            absolute_path=hit.absolute_path,
            text=hit.text.strip(),
            matched_by=hit.matched_by,
            score=hit.score,
        )


@dataclass
class QuizSession:
    """In-memory quiz session state."""

    session_id: str
    folder: str
    db_path: str
    topic: str
    passages: list[RetrievedPassage]
    asked_questions: list[str] = field(default_factory=list)
    current_question: QuizQuestion | None = None


class InteractionService:
    """Generate learning guides and quiz questions from indexed content."""

    def __init__(self) -> None:
        api_key = os.getenv("GOOGLE_API_KEY")
        if api_key is None:
            raise ValueError(
                "GOOGLE_API_KEY not found within the current environment: "
                "interaction mode requires a model-backed response."
            )
        self._client = GenAIClient(
            api_key=api_key,
            http_options=HttpOptions(api_version="v1beta"),
        )
        self._sessions: dict[str, QuizSession] = {}

    def create_learning_guide(
        self,
        *,
        folder: str,
        topic: str,
        db_path: str | None = None,
        limit: int = 6,
    ) -> LearningGuide:
        resolved_folder = str(Path(folder).resolve())
        passages = self._retrieve_passages(
            folder=resolved_folder,
            topic=topic,
            db_path=db_path,
            limit=limit,
        )
        prompt = (
            "You are creating a concise study guide from indexed source passages.\n"
            "Use only the provided passages. Do not invent facts. Keep the writing "
            "clear and practical for a learner.\n"
            "Return JSON matching the response schema.\n\n"
            f"Topic: {topic}\n\n"
            f"{self._format_passages(passages)}"
        )
        guide = self._generate_structured(
            prompt=prompt,
            response_schema=LearningGuide,
        )
        if not guide.sources:
            guide.sources = self._passage_sources(passages)
        return guide

    def start_quiz(
        self,
        *,
        folder: str,
        topic: str,
        db_path: str | None = None,
        limit: int = 8,
    ) -> QuizSession:
        resolved_folder = str(Path(folder).resolve())
        resolved_db_path = resolve_db_path(db_path)
        passages = self._retrieve_passages(
            folder=resolved_folder,
            topic=topic,
            db_path=resolved_db_path,
            limit=limit,
        )
        session_id = uuid.uuid4().hex
        session = QuizSession(
            session_id=session_id,
            folder=resolved_folder,
            db_path=resolved_db_path,
            topic=topic,
            passages=passages,
        )
        session.current_question = self._generate_quiz_question(session)
        self._sessions[session_id] = session
        return session

    def submit_quiz_answer(self, *, session_id: str, answer: str) -> QuizEvaluation:
        session = self._require_session(session_id)
        question = session.current_question
        if question is None:
            raise ValueError("Quiz session has no active question.")

        prompt = (
            "You are grading a learner's answer against indexed source material.\n"
            "Judge based only on the reference answer and passages. Be strict but fair.\n"
            "Return JSON matching the response schema.\n\n"
            f"Topic: {session.topic}\n"
            f"Question: {question.question}\n"
            f"Hint: {question.hint}\n"
            f"Ideal answer: {question.expected_answer}\n"
            f"Teacher explanation: {question.explanation}\n"
            f"Learner answer: {answer}\n\n"
            f"{self._format_passages(session.passages)}"
        )
        return self._generate_structured(
            prompt=prompt,
            response_schema=QuizEvaluation,
        )

    def next_quiz_question(self, *, session_id: str) -> QuizQuestion:
        session = self._require_session(session_id)
        session.current_question = self._generate_quiz_question(session)
        return session.current_question

    def _generate_quiz_question(self, session: QuizSession) -> QuizQuestion:
        prior_questions = "\n".join(f"- {q}" for q in session.asked_questions) or "- <none>"
        prompt = (
            "You are creating one short-answer quiz question from indexed source material.\n"
            "Use only the provided passages. Make the question answerable from the passages.\n"
            "Avoid repeating prior questions.\n"
            "Return JSON matching the response schema.\n\n"
            f"Topic: {session.topic}\n"
            f"Prior questions:\n{prior_questions}\n\n"
            f"{self._format_passages(session.passages)}"
        )
        question = self._generate_structured(
            prompt=prompt,
            response_schema=QuizQuestion,
        )
        session.asked_questions.append(question.question)
        if not question.sources:
            question.sources = self._passage_sources(session.passages)
        return question

    def _retrieve_passages(
        self,
        *,
        folder: str,
        topic: str,
        db_path: str | None,
        limit: int,
    ) -> list[RetrievedPassage]:
        resolved_db_path = resolve_db_path(db_path)
        storage = DuckDBStorage(resolved_db_path, read_only=True, initialize=False)
        try:
            corpus_id = storage.get_corpus_id(folder)
            if corpus_id is None:
                raise ValueError(
                    "No index found for the selected folder. Build an index first."
                )

            embedding_provider: EmbeddingProvider | None = None
            if storage.has_embeddings(corpus_id=corpus_id):
                try:
                    embedding_provider = EmbeddingProvider()
                except ValueError:
                    embedding_provider = None

            engine = IndexedQueryEngine(storage, embedding_provider=embedding_provider)
            hits = engine.search(
                corpus_id=corpus_id,
                query=topic,
                limit=limit,
                enable_semantic=True,
                enable_metadata=False,
            )
        finally:
            storage.close()

        passages = [RetrievedPassage.from_hit(hit) for hit in hits if hit.text.strip()]
        if not passages:
            raise ValueError(
                "No indexed passages matched that topic. Try a more specific topic or rebuild the index."
            )
        return passages

    def _generate_structured(self, *, prompt: str, response_schema: type[BaseModel]):
        response = self._client.models.generate_content(
            model="gemini-3-flash-preview",
            contents=prompt,
            config={
                "response_mime_type": "application/json",
                "response_schema": response_schema,
            },
        )
        if response.text is None:
            raise RuntimeError("Model returned an empty response.")
        return response_schema.model_validate_json(response.text)

    def _require_session(self, session_id: str) -> QuizSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise ValueError("Quiz session not found or expired.")
        return session

    @staticmethod
    def _passage_sources(passages: list[RetrievedPassage]) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []
        for passage in passages:
            if passage.relative_path not in seen:
                seen.add(passage.relative_path)
                ordered.append(passage.relative_path)
        return ordered

    @staticmethod
    def _format_passages(passages: list[RetrievedPassage]) -> str:
        lines = ["Indexed passages:"]
        for idx, passage in enumerate(passages, start=1):
            excerpt = " ".join(passage.text.split())
            if len(excerpt) > 700:
                excerpt = excerpt[:700] + "..."
            lines.extend(
                [
                    f"[{idx}] source={passage.relative_path}",
                    f"match={passage.matched_by} score={passage.score:.2f}",
                    excerpt,
                    "",
                ]
            )
        return "\n".join(lines)
