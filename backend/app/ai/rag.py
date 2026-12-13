"""Department-scoped retrieval for AI context (KB + approved learning examples)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape

from sqlalchemy import case, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AiLearningExample,
    AiLearningStatus,
    KnowledgeArticle,
    KnowledgeFolder,
)

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[\wа-яёА-ЯЁ]{3,}", flags=re.IGNORECASE)

# Long KB articles (тарифы/комиссии) need more than a short head excerpt.
_CHUNK_CHARS = 4500
_TARIFF_CHUNK_CHARS = 7000

# Generic topic expansion (no park-specific facts — only retrieval hints).
_TOPIC_EXPAND: dict[str, tuple[str, ...]] = {
    "тариф": ("тариф", "комисс", "условия", "списан", "выплат", "процент"),
    "комисс": ("комисс", "тариф", "процент", "списан", "условия"),
    "условия": ("условия", "тариф", "комисс", "списан"),
    "заказ": ("заказ", "поездок", "спрос", "яндекс"),
    # Objection wording rarely mentions «комиссия» directly — expand to KB terms.
    "дорого": ("дорого", "комисс", "тариф", "возражен", "условия"),
    "дешевл": ("дешевл", "комисс", "возражен"),
    "скидк": ("скидк", "комисс", "возражен", "условия"),
    "конкурент": ("конкурент", "другой", "парк", "заказ", "возражен"),
    "невыгод": ("невыгод", "комисс", "возражен", "условия"),
    "возражен": ("возражен", "комисс", "тариф", "заказ", "условия"),
    # Onboarding wording: «что нужно, чтобы подключиться».
    "подключ": ("подключ", "регистрац", "документ", "данные", "самозанят"),
    "регистрац": ("регистрац", "подключ", "документ", "данные", "самозанят"),
    "зарегистр": ("регистрац", "подключ", "документ", "данные", "самозанят"),
    # Documents and insurance for taxi drivers.
    "осаго": ("осаго", "полис", "страховк", "такси", "документ"),
    "осгоп": ("осгоп", "полис", "страховк", "перевозчик", "пассажир"),
    "полис": ("полис", "осаго", "осгоп", "страховк"),
    "страховк": ("страховк", "полис", "осаго", "осгоп"),
    "фгис": ("фгис", "реестр", "такси", "выписк", "проверк"),
    "реестр": ("реестр", "фгис", "выписк", "такси", "перевозчик"),
    "перевозчик": ("перевозчик", "разрешен", "реестр", "фгис", "самозанят", "ип"),
    "разрешен": ("разрешен", "перевозчик", "реестр", "фгис"),
}


def _stem_variants(token: str) -> list[str]:
    variants = [token]
    for suf in ("ами", "ями", "ов", "ев", "ам", "ям", "ах", "ях", "ы", "и", "а", "у", "е"):
        if len(token) > 4 and token.endswith(suf):
            stem = token[: -len(suf)]
            if len(stem) >= 3:
                variants.append(stem)
            break
    return variants


def is_no_orders_query(query: str) -> bool:
    q = (query or "").lower()
    if "заказ" not in q and "поездок" not in q:
        return False
    return any(
        k in q
        for k in (
            "нет",
            "нету",
            "мало",
            "не приход",
            "не идут",
            "пропал",
            "снижен",
            "пустой",
        )
    )


def strip_html(html: str) -> str:
    text = _TAG_RE.sub(" ", html or "")
    text = unescape(text)
    return _WS_RE.sub(" ", text).strip()


@dataclass
class RagChunk:
    kind: str  # article | example
    ref_id: int
    title: str
    text: str

    def as_source(self) -> dict:
        return {"kind": self.kind, "id": self.ref_id, "title": self.title}


def _tokens(query: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(query or "")]


def is_price_objection(query: str) -> bool:
    """Price pushback / negotiation — not a request to list tariffs."""
    q = (query or "").lower().strip()
    if not q:
        return False
    markers = (
        "дорого",
        "дешевл",
        "скидк",
        "снизьте",
        "понизьте",
        "уменьшите",
        "сделайте ниже",
        "сделай ниже",
        "комиссию ниже",
        "комиссия ниже",
        "ниже комисс",
        "другой парк",
        "у другого",
        "конкурент",
        "не устраива",
        "высокая комисс",
        "комиссия высок",
        "слишком больш",
        "переплачива",
        "невыгод",
        "нет смысла",
        "зачем мне",
    )
    return any(m in q for m in markers)


def is_tariff_query(query: str) -> bool:
    """Info request about tariffs/commission — excludes price objections."""
    if is_price_objection(query):
        return False
    q = (query or "").lower()
    return any(
        k in q
        for k in (
            "тариф",
            "комисс",
            "условия",
            "вывод",
            "банк",
            "яндекс про",
            "сутки",
            "процент",
        )
    )


def _expanded_tokens(query: str) -> list[str]:
    base = _tokens(query)
    extra: list[str] = []
    q = (query or "").lower()
    for key, syns in _TOPIC_EXPAND.items():
        if key in q or any(key in t for t in base):
            extra.extend(syns)
    # preserve order, unique
    seen: set[str] = set()
    out: list[str] = []
    for t in [*base, *extra]:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def _score(query: str, title: str, body: str) -> int:
    q = (query or "").lower().strip()
    if not q:
        return 0
    title_l = (title or "").lower()
    body_l = (body or "").lower()
    hay = f"{title_l}\n{body_l}"
    score = 0
    title_hits = 0
    body_hits = 0
    for token in _expanded_tokens(q):
        matched_title = False
        matched_body = False
        for variant in _stem_variants(token):
            if variant in title_l:
                matched_title = True
            elif variant in body_l:
                matched_body = True
        if matched_title:
            title_hits += 1
            score += 4
        elif matched_body:
            body_hits += 1
            score += 1
    if q in hay:
        score += 5
    if title_hits >= 2:
        score += 8
    if is_tariff_query(q) and any(k in title_l for k in ("тариф", "комисс", "условия")):
        score += 6
    if is_no_orders_query(q):
        if any(k in title_l for k in ("заказ", "спрос", "поездок")):
            score += 10
        # Avoid leaking tariff article into «нет заказов» via weak body hits.
        if any(k in title_l for k in ("комисс", "тариф")) and title_hits == 0:
            score = min(score, 1)
    # Prefer dedicated objection scripts over plain tariff articles.
    if (is_price_objection(q) or is_no_orders_query(q)) and "возражен" in title_l:
        score += 10
    # Topic-specific titles should beat long generic articles on the same words.
    for key in (
        "отмен",
        "блокиров",
        "лиценз",
        "ндфл",
        "налог",
        "выплат",
        "самозанят",
        "доход",
        "распредел",
        "спрос",
        "рейтинг",
        "фотоконтрол",
        "ограничен",
        "доступ",
        "регистрац",
        "реквизит",
        "вывест",
        "осаго",
        "осгоп",
        "фгис",
        "перевозчик",
        "разрешен",
    ):
        if key in q and key in title_l:
            score += 8
    # Weak single body-token hits are noise.
    if title_hits == 0 and body_hits <= 1 and score < 5:
        return 0
    return score


def _excerpt(text: str, query: str, *, max_chars: int = _CHUNK_CHARS) -> str:
    """Prefer a window around the first query-token hit, not only article head."""
    plain = (text or "").strip()
    if not plain:
        return ""
    if len(plain) <= max_chars:
        return plain
    lower = plain.lower()
    positions: list[int] = []
    for token in _expanded_tokens(query):
        pos = lower.find(token)
        if pos >= 0:
            positions.append(pos)
    if not positions:
        return plain[:max_chars]
    anchor = min(positions)
    # Keep some lead-in before the match.
    start = max(0, anchor - max_chars // 4)
    end = min(len(plain), start + max_chars)
    if end - start < max_chars:
        start = max(0, end - max_chars)
    chunk = plain[start:end].strip()
    if start > 0:
        chunk = "… " + chunk
    if end < len(plain):
        chunk = chunk + " …"
    return chunk


# Strong match on a hand-written answer: send it verbatim, without the LLM.
MANUAL_DIRECT_MIN_SCORE = 18


def rank_examples(
    query: str, examples: list[AiLearningExample]
) -> list[tuple[int, AiLearningExample]]:
    """Score examples; hand-written answers from «База ответов» win over learned."""
    ranked: list[tuple[int, AiLearningExample]] = []
    for ex in examples:
        score = _score(query, ex.user_question or "", ex.operator_answer or "")
        if score > 0 and ex.source == "manual":
            # Проверенный вручную ответ важнее выученного из переписки.
            score += 6
        ranked.append((score, ex))
    ranked.sort(key=lambda x: x[0], reverse=True)
    return ranked


async def find_manual_answer(
    session: AsyncSession,
    *,
    department_id: int | None,
    query: str,
    use_articles: bool = True,
) -> str | None:
    """Return a curated answer for a strong question match, else None."""
    stmt = select(AiLearningExample).where(
        AiLearningExample.status == AiLearningStatus.APPROVED.value,
        AiLearningExample.source == "manual",
    )
    if use_articles and department_id is not None:
        stmt = stmt.where(AiLearningExample.department_id == department_id)
    examples = list(
        (
            await session.execute(
                stmt.order_by(AiLearningExample.created_at.desc()).limit(400)
            )
        )
        .scalars()
        .all()
    )
    ranked = rank_examples(query, examples)
    if not ranked:
        return None
    score, best = ranked[0]
    if score < MANUAL_DIRECT_MIN_SCORE:
        return None
    answer = (best.operator_answer or "").strip()
    return answer or None


async def retrieve_context(
    session: AsyncSession,
    *,
    department_id: int | None,
    query: str,
    limit: int = 6,
    use_articles: bool = True,
) -> list[RagChunk]:
    """Top-k published KB articles (optional) and approved operator examples."""
    chunks: list[RagChunk] = []

    folder_stmt = select(KnowledgeFolder.id)
    if department_id is not None:
        folder_stmt = folder_stmt.where(
            or_(
                KnowledgeFolder.department_id.is_(None),
                KnowledgeFolder.department_id == department_id,
            )
        )
    else:
        folder_stmt = folder_stmt.where(KnowledgeFolder.department_id.is_(None))
    folder_ids = list((await session.execute(folder_stmt)).scalars().all())

    if use_articles and folder_ids:
        articles = list(
            (
                await session.execute(
                    select(KnowledgeArticle)
                    .where(
                        KnowledgeArticle.folder_id.in_(folder_ids),
                        KnowledgeArticle.is_published.is_(True),
                    )
                    .order_by(KnowledgeArticle.updated_at.desc())
                    .limit(120)
                )
            )
            .scalars()
            .all()
        )
        ranked: list[tuple[int, KnowledgeArticle, str]] = []
        for article in articles:
            plain = strip_html(article.body_html or "")
            ranked.append((_score(query, article.title or "", plain), article, plain))
        ranked.sort(key=lambda x: x[0], reverse=True)
        tariff_q = is_tariff_query(query)
        top_score = ranked[0][0] if ranked else 0
        # Keep the champion plus closely competitive and clearly relevant
        # (>= half of the top score) articles, so answers can cite several KB
        # sources instead of one — but weak token matches (e.g. «заказов»)
        # still do not drag unrelated tariff text into a «нет заказов» question.
        min_keep = min(max(2, top_score - 3), max(3, top_score // 2)) if top_score > 0 else 1
        kept = 0
        for score, article, plain in ranked:
            if score <= 0 and query.strip():
                continue
            if score < min_keep:
                continue
            if tariff_q and kept == 0:
                window = max(_TARIFF_CHUNK_CHARS, min(len(plain) + 32, 12000))
            elif kept == 0:
                window = _CHUNK_CHARS
            else:
                window = max(1800, _CHUNK_CHARS // 2)
            chunks.append(
                RagChunk(
                    kind="article",
                    ref_id=article.id,
                    title=article.title or f"Статья #{article.id}",
                    text=_excerpt(plain, query, max_chars=window),
                )
            )
            kept += 1
            if kept >= limit:
                break

    if department_id is not None or not use_articles:
        examples_stmt = select(AiLearningExample).where(
            AiLearningExample.status == AiLearningStatus.APPROVED.value,
        )
        if use_articles and department_id is not None:
            examples_stmt = examples_stmt.where(
                AiLearningExample.department_id == department_id
            )
        examples = list(
            (
                await session.execute(
                    examples_stmt.order_by(
                        # Ручные ответы из «Базы ответов» — первыми и без отсечения.
                        case((AiLearningExample.source == "manual", 0), else_=1),
                        AiLearningExample.created_at.desc(),
                    ).limit(400)
                )
            )
            .scalars()
            .all()
        )
        ranked_ex = rank_examples(query, examples)
        # Up to two style examples, even when articles already filled the limit.
        added_examples = 0
        for score, ex in ranked_ex:
            # Weak single-token hits («авто» → «Автокурьером») only add noise.
            if score < 6:
                continue
            chunks.append(
                RagChunk(
                    kind="example",
                    ref_id=ex.id,
                    title="Пример ответа оператора",
                    text=f"Клиент: {ex.user_question}\nОператор: {ex.operator_answer}"[:700],
                )
            )
            added_examples += 1
            if added_examples >= 2:
                break

    # No silent fallback to random recent articles — that caused off-topic answers.
    return chunks
