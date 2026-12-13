"""Build RAG learning examples from historical dialogs.

GigaChat API does not expose fine-tuning, so «обучение на диалогах» here means
turning real operator answers into approved few-shot examples that the RAG
retrieval adds to the prompt (see app/ai/rag.py).
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AiLearningExample,
    AiLearningStatus,
    ChatMessage,
    Dialog,
    MessageDirection,
)

_PHONE_RE = re.compile(
    r"(?:\+7|8|7)[\s\-()]*\d{3}[\s\-()]*\d{3}[\s\-()]*\d{2}[\s\-()]*\d{2}"
)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_WS_RE = re.compile(r"\s+")

# Answers that carry no knowledge (pure handoff / queue notices).
_ANSWER_NAME_PREFIX_RE = re.compile(r"^[А-ЯЁ][а-яё\-]{2,20},\s*")
_SKIP_ANSWER_MARKERS = (
    "передаю ваш диалог",
    "ожидайте ответа",
    "оператор скоро ответит",
    "передаю менеджеру",
    "передал менеджеру",
    "передаю оператору",
    "передал оператору",
    "уточню у менеджера",
    # Outdated / опасные факты, которых нет в актуальной базе.
    "лицензи",
    "медсправк",
    "свидетельство о прохождении обучения",
    "транспортной инспекц",
    "1,5%",
    "1.5%",
)
# Questions that teach the bot nothing.
_SKIP_QUESTIONS = {
    "привет",
    "здравствуйте",
    "добрый день",
    "добрый вечер",
    "доброе утро",
    "спасибо",
    "спасибо большое",
    "ок",
    "окей",
    "хорошо",
    "понял",
    "поняла",
    "да",
    "нет",
    "алло",
}

MIN_QUESTION_CHARS = 5
MAX_QUESTION_CHARS = 500
MIN_ANSWER_CHARS = 25
MAX_ANSWER_CHARS = 1500


def anonymize_text(text: str) -> str:
    """Remove phones, e-mails and leading client names from stored examples."""
    value = _EMAIL_RE.sub("[email]", text or "")
    value = _PHONE_RE.sub("[телефон]", value)
    value = _WS_RE.sub(" ", value).strip()
    value = _ANSWER_NAME_PREFIX_RE.sub("", value)
    return value


def normalize_question(text: str) -> str:
    value = (text or "").lower().strip()
    value = re.sub(r"[^\wа-яё\s]", " ", value, flags=re.IGNORECASE)
    return _WS_RE.sub(" ", value).strip()


def is_useful_pair(question: str, answer: str) -> bool:
    q = (question or "").strip()
    a = (answer or "").strip()
    if not (MIN_QUESTION_CHARS <= len(q) <= MAX_QUESTION_CHARS):
        return False
    if not (MIN_ANSWER_CHARS <= len(a) <= MAX_ANSWER_CHARS):
        return False
    if normalize_question(q) in _SKIP_QUESTIONS:
        return False
    answer_l = a.lower()
    if any(marker in answer_l for marker in _SKIP_ANSWER_MARKERS):
        return False
    digits = sum(ch.isdigit() for ch in q)
    if digits > len(q) * 0.5:
        return False
    return True


@dataclass
class TrainingStats:
    dialogs: int = 0
    messages: int = 0
    pairs: int = 0
    inserted: int = 0
    skipped: int = 0
    reasons: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def as_dict(self) -> dict:
        return {
            "dialogs": self.dialogs,
            "messages": self.messages,
            "pairs": self.pairs,
            "inserted": self.inserted,
            "skipped": self.skipped,
            "reasons": dict(self.reasons),
        }


def extract_pairs(messages: Iterable[ChatMessage]) -> list[tuple[ChatMessage, ChatMessage]]:
    """Client message → next human operator reply (AI/system/mailing skipped)."""
    pairs: list[tuple[ChatMessage, ChatMessage]] = []
    pending_inbound: ChatMessage | None = None
    for msg in messages:
        if msg.direction == MessageDirection.IN.value:
            pending_inbound = msg
            continue
        if msg.direction != MessageDirection.OUT.value or msg.operator_id is None:
            continue
        if pending_inbound is not None:
            pairs.append((pending_inbound, msg))
            pending_inbound = None
    return pairs


async def import_dialog_examples(
    session: AsyncSession,
    *,
    department_id: int | None = None,
    approve: bool = False,
    limit_examples: int = 3000,
    dry_run: bool = False,
) -> TrainingStats:
    stats = TrainingStats()

    dialog_stmt = select(Dialog.id, Dialog.department_id).where(
        Dialog.department_id.is_not(None)
    )
    if department_id is not None:
        dialog_stmt = dialog_stmt.where(Dialog.department_id == department_id)
    dialogs = list((await session.execute(dialog_stmt)).all())
    stats.dialogs = len(dialogs)
    if not dialogs:
        return stats
    dialog_ids = [row[0] for row in dialogs]
    dept_by_dialog = {row[0]: row[1] for row in dialogs}

    msg_stmt = (
        select(ChatMessage)
        .where(
            ChatMessage.dialog_id.in_(dialog_ids),
            ChatMessage.deleted_at.is_(None),
            ChatMessage.is_internal.is_(False),
        )
        .order_by(ChatMessage.dialog_id, ChatMessage.created_at, ChatMessage.id)
    )
    messages = list((await session.execute(msg_stmt)).scalars().all())
    stats.messages = len(messages)

    by_dialog: dict[int, list[ChatMessage]] = defaultdict(list)
    for msg in messages:
        by_dialog[msg.dialog_id].append(msg)

    existing = {
        (normalize_question(q), _WS_RE.sub(" ", (a or "").lower()).strip())
        for q, a in (
            await session.execute(
                select(AiLearningExample.user_question, AiLearningExample.operator_answer)
            )
        ).all()
    }

    status = (
        AiLearningStatus.APPROVED.value if approve else AiLearningStatus.PENDING_REVIEW.value
    )
    seen: set[tuple[str, str]] = set()

    for dialog_id, rows in by_dialog.items():
        dept = dept_by_dialog.get(dialog_id)
        if dept is None:
            continue
        for inbound, outbound in extract_pairs(rows):
            stats.pairs += 1
            question = anonymize_text(inbound.text or "")
            answer = anonymize_text(outbound.text or "")
            if not is_useful_pair(question, answer):
                stats.skipped += 1
                stats.reasons["not_useful"] += 1
                continue
            key = (
                normalize_question(question),
                _WS_RE.sub(" ", answer.lower()).strip(),
            )
            if key in existing or key in seen:
                stats.skipped += 1
                stats.reasons["duplicate"] += 1
                continue
            seen.add(key)
            stats.inserted += 1
            if dry_run:
                continue
            session.add(
                AiLearningExample(
                    department_id=dept,
                    dialog_id=dialog_id,
                    user_question=question[:4000],
                    operator_answer=answer[:4000],
                    quality="accepted",
                    status=status,
                )
            )
            if stats.inserted >= limit_examples:
                break
        if stats.inserted >= limit_examples:
            break

    if not dry_run:
        await session.commit()
    return stats
