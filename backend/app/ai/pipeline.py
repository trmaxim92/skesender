"""AI decision pipeline: RAG + GigaChat → suggestion or auto-send."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.gigachat import GigaChatError, chat_completion
from app.ai.prompts import build_system_prompt, prompt_for_department_slug
from app.ai.rag import (
    RagChunk,
    find_manual_answer,
    is_no_orders_query,
    is_price_objection,
    is_tariff_query,
    retrieve_context,
)
from app.models import (
    AiAgentMode,
    AiDepartmentProfile,
    AiSuggestion,
    AiSuggestionStatus,
    Channel,
    ChannelStatus,
    ChatMessage,
    Department,
    Dialog,
    MessageDirection,
    MessageStatus,
)

logger = logging.getLogger(__name__)

_JSON_RE = re.compile(r"\{[\s\S]*\}")

PRIMARY_DEFAULT = {
    "faq",
    "status",
    "hours",
    "greeting",
    "thanks",
    "commission",
    "conditions",
    "tariff",
    "tariffs",
    "objection",
}


def _intent_tokens(intent: str) -> set[str]:
    return {
        part.strip().lower()
        for part in re.split(r"[|,/;]+", intent or "")
        if part.strip()
    }


def _intent_allows_auto(intent: str, primary: set[str]) -> bool:
    tokens = _intent_tokens(intent)
    if not tokens:
        return False
    if tokens & primary:
        return True
    # Objection scripts live in the KB; the model must be allowed to use them.
    if "objection" in tokens:
        return True
    # Models often return "faq|commission" — treat faq-family as auto-eligible.
    if "faq" in tokens and primary & {"faq", "commission", "conditions", "tariff", "tariffs"}:
        return True
    return False


# Категории обращений (ТЗ §4). Расширяемый список для журнала и аналитики.
AI_CATEGORIES = (
    "self_employment",
    "car",
    "no_orders",
    "few_orders",
    "order_price",
    "commission",
    "payouts",
    "carrier_permit",
    "yandex_pro",
    "profile",
    "onboarding",
    "other",
)

# Порядок важен: сначала более узкие темы, «other» — последним.
_CATEGORY_MARKERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "no_orders",
        (
            "нет заказ",
            "нету заказ",
            "не приход",
            "ничего не падает",
            "ничего не приходит",
            "не дают заказ",
            "тишина",
            "стою на месте",
            "ни одного заказ",
            "ни одного предложени",
        ),
    ),
    (
        "few_orders",
        ("мало заказ", "меньше заказ", "мало поездок", "заказов стало меньше"),
    ),
    (
        "carrier_permit",
        ("разрешени", "перевозчик", "фгис", "осгоп", "осаго", "лиценз"),
    ),
    (
        "self_employment",
        ("самозанят", "нпд", "не хочу быть самозанят", "налог"),
    ),
    (
        "car",
        ("смена авто", "сменить авто", "заменить авто", "добавить авто", "машин", "стс", "транспорт"),
    ),
    (
        "payouts",
        ("выплат", "вывести", "вывод", "деньги", "баланс", "начислен", "задерж"),
    ),
    (
        "order_price",
        ("стоимость заказ", "стоимость поездк", "дешев", "цена поездк", "маленькая стоимость"),
    ),
    (
        "commission",
        ("комисс", "тариф", "дорого", "процент", "удержан"),
    ),
    (
        "yandex_pro",
        ("яндекс про", "приложени", "на лини", "диагностик", "не работает приложени"),
    ),
    (
        "profile",
        ("рейтинг", "блокиров", "огранич", "профил", "активити"),
    ),
    (
        "onboarding",
        ("регистрац", "зарегистр", "подключ", "документ", "оформ"),
    ),
)


def _guess_category(text: str) -> str:
    t = (text or "").lower()
    if not t:
        return "other"
    for category, markers in _CATEGORY_MARKERS:
        if any(marker in t for marker in markers):
            return category
    return "other"


def _normalize_category(value: Any, *, text: str = "") -> str:
    raw = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if raw in AI_CATEGORIES:
        if raw == "other" and text:
            return _guess_category(text)
        return raw
    # Модель может вернуть категорию по-русски — распознаём по словам.
    if raw:
        guessed = _guess_category(raw)
        if guessed != "other":
            return guessed
    return _guess_category(text)


# Санкции: ИИ не должен заявлять о выполненных проверках и давать гарантии.
_CLAIM_DONE_RE = re.compile(
    r"(?i)(?:(?:^|[.!?]\s*)(?:я|мы)\s+(?:уже\s+)?(?:"
    r"проверил|проверила|проверили|оформил|оформила|оформили|"
    r"начислил|начислила|начислили|перевёл|перевела|перевели|"
    r"добавил|добавила|добавили|разблокировал|разблокировали|одобрил|одобрила|одобрили)\b"
    r"|ваш[аи]?\s+(?:выплата|заявка|документы)\s+(?:уже\s+)?(?:одобрен|начислен|проверен|оформлен))"
)
_UNSAFE_PROMISE_RE = re.compile(
    r"(?i)(?:гарантируем|гарантирую|"
    r"обязательно\s+(?:начислим|выплатим|вернём|подключим|разблокируем)|"
    r"точно\s+(?:начислят|выплатят|вернут)|"
    r"100\s*%\s*(?:одобрят|начислят|вернут))"
)


def _unverified_claim_reason(reply: str) -> str | None:
    text = reply or ""
    if _CLAIM_DONE_RE.search(text):
        return "claims_checked"
    if _UNSAFE_PROMISE_RE.search(text):
        return "unsafe_promise"
    return None


def _escalation_payload(
    *,
    dialog_id: int,
    message_id: int,
    category: str,
    summary: str,
    reason: str,
) -> dict[str, Any]:
    """Что проверить менеджеру (ТЗ §11) — хранится вместе с предложением ИИ."""
    text = (summary or "").strip()
    return {
        "dialog_id": dialog_id,
        "message_id": message_id,
        "category": category,
        "summary": text[:300],
        "collected": {
            "phone": bool(_PHONE_RE.search(text)),
            "personal_data": _looks_like_personal_data(text),
        },
        "reason": reason,
    }

# If the model admits it has no answer, never auto-send.
_ESCALATE_MARKERS = (
    "нет в базе",
    "отсутствует в нашей базе",
    "отсутствует в базе",
    "нет информации",
    "не могу найти",
    "данных нет",
    "дождаться оператора",
    "передам оператору",
    "нужна помощь оператора",
    "обратитесь к оператору",
)

# Explicit handoff only — do NOT match «куда писать менеджеру».
_OPERATOR_CMD_RE = re.compile(
    r"(?is)^\s*("
    r"оператор(?:а|у)?|менеджер(?:а|у)?|человек|human|operator|"
    r"(?:позови(?:те)?|дайте|нужен|нужна)\s+(?:оператора|менеджера|человека)|"
    r"свяжи(?:те)?\s+с\s+(?:оператором|менеджером)|"
    r"перевед(?:и|ите)\s+(?:на\s+)?(?:оператора|менеджера)|"
    r"живой\s+человек"
    r")\s*[!.]?$"
)

_FLUFF_SENTENCE_RE = re.compile(
    r"(?i)\s*(?:"
    r"точная сумма комиссии зависит[^.!?]*[.!?]"
    r"|для получения подробной информации[^.!?]*[.!?]"
    r"|пожалуйста,?\s*обратитесь к[^.!?]*[.!?]"
    r"|обратитесь к вашему личному менеджеру[^.!?]*[.!?]"
    r"|если у вас есть другие вопросы[^.!?]*[.!?]"
    r"|общая процентная комиссия[^.!?]*[.!?]"
    r"|общая комиссия по двум составляющим[^.!?]*[.!?]"
    r")"
)


# Self-registration form used by the park (Yandex Forms).
REGISTRATION_LINK = (
    "https://forms.fleet.yandex.ru/forms?ref_id=c4baf6a4aa5245af94412b78277e39ef"
)
_PHONE_RE = re.compile(
    r"(?:\+7|8|7)[\s\-()]*\d{3}[\s\-()]*\d{3}[\s\-()]*\d{2}[\s\-()]*\d{2}"
)
_REGISTRATION_MARKERS = (
    "регистрац",
    "зарегистр",
    "подключ",
    "документ",
    "оформ",
    "данные",
)
_SELF_REGISTRATION_MARKERS = (
    "сам зарегистр",
    "сама зарегистр",
    "самостоятельн",
    "по ссылке",
    "оформлю сам",
    "оформлю сама",
    "сам оформлю",
    "сама оформлю",
)
_SELF_REGISTRATION_RE = re.compile(
    r"(?:(?:сам|сама|самостоятельно|по\s+ссылке)[^.!?]{0,40}?"
    r"(?:зарегистр|оформ|подключ))"
    r"|(?:(?:зарегистр|оформ|подключ)[^.!?]{0,40}?(?:сам|сама|самостоятельно))",
    re.IGNORECASE,
)


_NAME_RE = re.compile(
    r"^[А-ЯЁ][А-ЯЁа-яё\-]{1,}(?:\s+[А-ЯЁ][А-ЯЁа-яё\-]{1,}){1,2}$"
)
_SELF_DATA = (
    "ФИО, номер телефона, адрес регистрации, фото водительского удостоверения "
    "и СТС с двух сторон"
)
_IP_DATA = (
    "ФИО, номер телефона, адрес регистрации, ИНН, адрес фактического проживания, "
    "адрес регистрации ИП, электронную почту и систему налогообложения, "
    "а также фото водительского удостоверения и СТС с двух сторон"
)
_STATUS_ANSWER_RE = re.compile(
    r"^\s*(?:да[,!.]?\s*)?(?:я\s+|у\s+меня\s+)?"
    r"(?P<status>самозанят\w*|ип|индивидуальн\w*\s+предпринимател\w*)"
    r"\s*[.!]?\s*$",
    re.IGNORECASE,
)


def _looks_like_person_name(text: str) -> bool:
    t = re.sub(r"[\s.,!?;:]+$", "", (text or "").strip())
    if not t or any(ch.isdigit() for ch in t):
        return False
    return bool(_NAME_RE.match(t))


def _looks_like_personal_data(text: str) -> bool:
    t = (text or "").lower()
    if _PHONE_RE.search(t):
        return True
    if any(k in t for k in ("инн", "снилс", "паспорт", "адрес регистрации")):
        return True
    if "@" in t and "." in t:
        return True
    return _looks_like_person_name(text)


def _detect_registration_status(text: str) -> str | None:
    """Only a short answer like «самозанятый» / «я ИП», not a general question."""
    match = _STATUS_ANSWER_RE.match((text or "").strip())
    if not match:
        return None
    value = match.group("status").lower()
    if value.startswith("самозанят"):
        return "self"
    return "ip"


def _is_photo_only(text: str, attachment_count: int) -> bool:
    t = (text or "").strip().lower()
    return attachment_count > 0 or t in {"фото", "📷 фото", "[фото]", "изображение"}


def _mentions_registration(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in _REGISTRATION_MARKERS)


def _wants_self_registration(text: str) -> bool:
    t = (text or "").lower()
    return bool(_SELF_REGISTRATION_RE.search(t)) or any(
        k in t for k in _SELF_REGISTRATION_MARKERS
    )


_DISMISSIVE_MARKERS = (
    "отвали",
    "отстань",
    "отвяжись",
    "заткнись",
    "иди на",
    "пошёл",
    "пошел",
    "надоел",
    "достал",
    "не пиши",
    "хватит",
    "уйди",
)


def _is_dismissive(text: str) -> bool:
    """Short «отвали / надоел» — close politely instead of arguing."""
    t = (text or "").strip().lower()
    if not t:
        return False
    words = re.findall(r"[\wа-яё\-]+", t)
    if len(words) > 4:
        return False
    return any(marker in t for marker in _DISMISSIVE_MARKERS)


_ONBOARDING_MARKERS = (
    "хочу работать",
    "хочу подключ",
    "как подключ",
    "как зарегистр",
    "как устроит",
    "устроиться в",
    "стать водител",
    "хочу начать",
    "как начать",
    "работать в вашем",
    "работать у вас",
    "работать в парке",
    "хочу к вам",
)


def _is_onboarding_query(text: str) -> bool:
    t = (text or "").lower()
    # Registration inside Yandex Pro is a different topic — not park onboarding.
    if "яндекс" in t:
        return False
    return any(k in t for k in _ONBOARDING_MARKERS)


def _wants_operator(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    # Whole-message command only (avoids pausing on «писать менеджеру»).
    return bool(_OPERATOR_CMD_RE.match(raw))


_GREETING_WORDS = {
    "привет",
    "здравствуйте",
    "здравствуй",
    "добрый",
    "доброе",
    "доброй",
    "hi",
    "hello",
    "хай",
    "салют",
}

# If a greeting is followed by a real question, the LLM must answer it.
_GREETING_QUESTION_WORDS = {
    "как",
    "какие",
    "какой",
    "какая",
    "сколько",
    "где",
    "когда",
    "почему",
    "что",
    "можно",
    "есть",
    "тариф",
    "тарифы",
    "комиссия",
    "комиссии",
    "заказ",
    "заказы",
    "условия",
    "подключ",
    "выплат",
    "работ",
}


def _is_simple_greeting(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    if "?" in raw:
        return False
    t = re.sub(r"[^\wа-яё]+", " ", raw.lower(), flags=re.IGNORECASE).strip()
    tokens = [x for x in t.split() if x]
    if not tokens or tokens[0] not in _GREETING_WORDS:
        return False
    rest = tokens[1:]
    if len(rest) > 3:
        return False
    # «Привет, какие тарифы» — это вопрос, а не приветствие.
    return not any(word in _GREETING_QUESTION_WORDS for word in rest)


_SERVICE_TAIL_RE = re.compile(
    r"\s*(?:needs_human|confidence|intent|citations)\s*[:=]\s*\"?[^\s\"}]*\"?\s*$",
    re.IGNORECASE,
)

# The client must never see internal KB references or source notes.
_INTERNAL_REF_MARKERS = (
    "в статье",
    "статье «",
    "базе знаний",
    "базы знаний",
    "источник",
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_MAX_CHAT_CHARS = 950


def _strip_internal_refs(text: str) -> str:
    """Remove KB citations/source notes and duplicate sentences, keeping paragraphs."""
    kept_lines: list[str] = []
    seen: set[str] = set()
    for line in (text or "").split("\n"):
        if not line.strip():
            if kept_lines and kept_lines[-1] != "":
                kept_lines.append("")
            continue
        parts = _SENTENCE_SPLIT_RE.split(line)
        kept: list[str] = []
        for part in parts:
            sentence = part.strip()
            if not sentence:
                continue
            low = sentence.lower()
            if any(marker in low for marker in _INTERNAL_REF_MARKERS):
                continue
            if low in seen:
                continue
            seen.add(low)
            kept.append(sentence)
        if kept:
            kept_lines.append(" ".join(kept))
    result = "\n".join(kept_lines)
    return re.sub(r"\n{3,}", "\n\n", result).strip()


def _sanitize_chat_text(text: str) -> str:
    """Plain-text formatting for messengers: no Markdown, readable paragraphs, length cap."""
    s = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s, flags=re.DOTALL)
    s = re.sub(r"__(.+?)__", r"\1", s, flags=re.DOTALL)
    s = s.replace("**", "").replace("__", "")
    s = re.sub(r"`([^`]+)`", r"\1", s).replace("`", "")
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s).strip()
    if len(s) > _MAX_CHAT_CHARS:
        s = s[: _MAX_CHAT_CHARS - 1].rstrip() + "…"
    return s


def _clean_reply(reply: str) -> str:
    """Drop service fields, internal references and Markdown from the client text."""
    text = (reply or "").strip()
    for _ in range(3):
        stripped = _SERVICE_TAIL_RE.sub("", text).strip()
        if stripped == text:
            break
        text = stripped
    return _sanitize_chat_text(_strip_internal_refs(text))


def _trim_fluff(reply: str) -> str:
    cleaned = _FLUFF_SENTENCE_RE.sub(" ", reply or "")
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r" *\n *", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned or (reply or "").strip()


def _normalize_for_sim(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[\wа-яёА-ЯЁ]{3,}", (text or "").lower(), flags=re.IGNORECASE)
    }


def _too_similar(a: str, b: str, *, threshold: float = 0.55) -> bool:
    ta, tb = _normalize_for_sim(a), _normalize_for_sim(b)
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    union = len(ta | tb)
    return (inter / union) >= threshold if union else False


def _looks_like_tariff_dump(text: str) -> bool:
    t = (text or "").lower()
    hits = sum(
        1
        for k in ("тариф", "комисс", "%", "вывод", "руб", "процент")
        if k in t
    )
    return hits >= 3


@dataclass
class PipelineResult:
    suggestion: AiSuggestion
    auto_sent: bool = False


def _parse_llm_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    match = _JSON_RE.search(text)
    if match:
        try:
            data = json.loads(match.group(0))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    # Lenient recovery: pull fields out of malformed / truncated JSON.
    reply_m = re.search(r'"reply"\s*:\s*"((?:[^"\\]|\\.)*)"', text, re.S)
    raw_reply = ""
    if reply_m:
        raw_reply = reply_m.group(1)
    else:
        # Truncated reply: take everything after "reply":" and strip service tails.
        tail_m = re.search(r'"reply"\s*:\s*"([\s\S]+)$', text)
        if tail_m:
            raw_reply = tail_m.group(1).split('",')[0]
    if raw_reply:
        try:
            reply = json.loads(f'"{raw_reply}"')
        except json.JSONDecodeError:
            reply = raw_reply.replace('\\n', "\n").replace('\\"', '"')
        conf_m = re.search(r'"confidence"\s*:\s*(\d{1,3})', text) or re.search(
            r"(?<![a-z_])confidence\s*[:=]\s*(\d{1,3})", text, re.IGNORECASE
        )
        intent_m = re.search(r'"intent"\s*:\s*"([^"]+)"', text) or re.search(
            r"(?<![a-z_])intent\s*[:=]\s*\"?([a-z_]+)", text, re.IGNORECASE
        )
        human_m = re.search(r'"needs_human"\s*:\s*(true|false)', text, re.IGNORECASE) or re.search(
            r"(?<![a-z_])needs_human\s*[:=]\s*(true|false)", text, re.IGNORECASE
        )
        category_m = re.search(r'"category"\s*:\s*"([^"]+)"', text) or re.search(
            r"(?<![a-z_])category\s*[:=]\s*\"?([a-z_]+)", text, re.IGNORECASE
        )
        return {
            "reply": _clean_reply(reply)[:4000],
            "confidence": int(conf_m.group(1)) if conf_m else 40,
            "intent": intent_m.group(1).strip().lower() if intent_m else "other",
            "needs_human": human_m.group(1).lower() == "true" if human_m else True,
            "category": category_m.group(1).strip().lower() if category_m else "other",
            "citations": [],
        }
    return {
        "reply": _clean_reply(text)[:4000],
        "confidence": 40,
        "intent": "other",
        "needs_human": True,
        "citations": [],
        # Model ignored the JSON envelope but wrote a plain-text answer.
        "_degraded": True,
    }


def _normalize_confidence(value: Any) -> int:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0
    if 0 <= num <= 1:
        num *= 100
    return max(0, min(100, int(round(num))))


async def _load_profile(
    session: AsyncSession, department_id: int | None
) -> AiDepartmentProfile | None:
    if department_id is None:
        return None
    result = await session.execute(
        select(AiDepartmentProfile).where(AiDepartmentProfile.department_id == department_id)
    )
    return result.scalar_one_or_none()


async def _history(session: AsyncSession, dialog_id: int, *, limit: int = 12) -> list[ChatMessage]:
    result = await session.execute(
        select(ChatMessage)
        .where(
            ChatMessage.dialog_id == dialog_id,
            ChatMessage.deleted_at.is_(None),
            ChatMessage.is_internal.is_(False),
        )
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(limit)
    )
    rows = list(result.scalars().all())
    rows.reverse()
    return rows


def _build_prompt(
    *,
    profile: AiDepartmentProfile,
    dialog: Dialog,
    history: list[ChatMessage],
    chunks: list[RagChunk],
    department_slug: str | None,
    max_reply_words: int,
    tariff_mode: bool = False,
    objection_mode: bool = False,
) -> list[dict[str, str]]:
    dept_prompt = (profile.system_prompt or "").strip() or prompt_for_department_slug(
        department_slug
    )
    has_rag = bool(chunks)
    system = build_system_prompt(
        department_prompt=dept_prompt,
        max_reply_words=max_reply_words,
        has_rag=has_rag,
    )
    kb_block = "\n\n".join(
        f"[{c.kind}:{c.ref_id}] {c.title}\n{c.text}" for c in chunks
    ) or "(нет фрагментов базы)"
    hist_lines = []
    last_inbound = ""
    for msg in history:
        role = "Клиент" if msg.direction == MessageDirection.IN.value else "Оператор"
        text = (msg.text or "").strip()[:500]
        hist_lines.append(f"{role}: {text}")
        if msg.direction == MessageDirection.IN.value and text:
            last_inbound = text
    hist_block = "\n".join(hist_lines) or "(пусто)"
    contact = dialog.contact_name or "Клиент"
    extra = ""
    if tariff_mode:
        extra = (
            "\nВажно: в базе могут быть несколько тарифов. Ответь только фактами из блока базы. "
            "Разделяй тарифы. Не смешивай комиссию парка и комиссию банка/вывода. "
            "Не считай «общую комиссию» суммированием разных строк.\n"
        )
    elif objection_mode:
        extra = (
            "\nВажно: клиент возражает (цена/комиссия/«нет заказов»/сравнение с другим парком). "
            "Найди в базе статью «Отработка возражений» и ответь по ней: "
            "1) коротко признай беспокойство; 2) объясни 1–2 факта из базы (от чего реально зависит); "
            "3) задай один уточняющий вопрос или предложи следующий шаг. "
            "Не перечисляй тарифы заново, не обещай скидки, не гарантируй количество заказов. "
            "Если подходящей статьи в базе нет — needs_human=true.\n"
        )
        if is_no_orders_query(last_inbound):
            extra += (
                "Клиент говорит, что нет или мало заказов. Дополнительно дай 3–4 конкретные проверки "
                "по шагам из базы: кнопка «На линии», раздел «Диагностика» и «Сообщения», "
                "включённые тарифы, карта спроса (фиолетовые зоны), приоритет/пропуски и отмены, "
                "связь и GPS, баланс Яндекс Про. Затем задай один уточняющий вопрос "
                "(например: горит ли «На линии» и что показывает «Диагностика»).\n"
            )
    user = (
        f"Контакт: {contact}\n"
        f"Телефон/username: {dialog.contact_phone or dialog.contact_username or '-'}\n\n"
        f"История:\n{hist_block}\n\n"
        f"База знаний и примеры:\n{kb_block}\n"
        f"{extra}\n"
        f"Текущий вопрос клиента (ответь ИМЕННО на него, не на прошлую тему):\n{last_inbound or '(см. историю)'}\n\n"
        "Сформулируй ответ клиенту строго по правилам system. "
        "Ответь одним живым сообщением в чат, как сотрудник парка: без заголовков «Рекомендации» "
        "и без шаблонных списков, если они не нужны по смыслу. "
        "Не повторяй предыдущий ответ бота, если вопрос изменился."
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


async def _count_auto_replies(session: AsyncSession, dialog: Dialog) -> int:
    """Substantive auto-replies inside the current appeal (greetings excluded).

    Per-appeal scope resets naturally when a new appeal opens; counting the whole
    dialog lifetime made the bot go silent after a few answers for good.
    """
    stmt = (
        select(func.count())
        .select_from(AiSuggestion)
        .join(ChatMessage, ChatMessage.id == AiSuggestion.message_id)
        .where(
            AiSuggestion.dialog_id == dialog.id,
            AiSuggestion.status == AiSuggestionStatus.AUTO_SENT.value,
            func.lower(func.coalesce(AiSuggestion.intent, "")) != "greeting",
        )
    )
    if dialog.current_appeal_id is not None:
        stmt = stmt.where(ChatMessage.appeal_id == dialog.current_appeal_id)
    result = await session.execute(stmt)
    return int(result.scalar_one() or 0)


async def process_inbound_message(
    session: AsyncSession,
    *,
    dialog_id: int,
    message_id: int,
) -> PipelineResult | None:
    from app.ai.outbound import send_ai_text
    from app.ai.settings_store import load_runtime_config

    runtime = await load_runtime_config(session)
    if not runtime.enabled:
        return None
    if not runtime.configured:
        logger.debug("AI skip: GigaChat not configured in module settings")
        return None

    dialog = await session.get(
        Dialog,
        dialog_id,
        options=[selectinload(Dialog.channel)],
    )
    if dialog is None:
        return None
    if bool(getattr(dialog, "ai_paused", False)):
        logger.debug("AI skip: paused for human dialog=%s", dialog_id)
        return None
    message = await session.get(ChatMessage, message_id)
    if message is None or message.dialog_id != dialog_id:
        return None
    if message.direction != MessageDirection.IN.value or message.is_internal:
        return None
    inbound_text = (message.text or "").strip()
    attachment_count = 0
    try:
        await session.refresh(message, attribute_names=["attachments"])
        attachment_count = len(message.attachments or [])
    except Exception:
        attachment_count = 0
    if not inbound_text and not attachment_count:
        return None

    profile = await _load_profile(session, dialog.department_id)
    if profile is None or not profile.enabled:
        return None

    existing = await session.scalar(
        select(AiSuggestion.id).where(
            AiSuggestion.message_id == message_id,
            AiSuggestion.status.in_(
                [
                    AiSuggestionStatus.PENDING.value,
                    AiSuggestionStatus.AUTO_SENT.value,
                ]
            ),
        )
    )
    if existing:
        return None

    inbound_text = (message.text or "").strip()

    # If a newer inbound already arrived, answer that one instead (debounce safety).
    newer = await session.scalar(
        select(ChatMessage.id)
        .where(
            ChatMessage.dialog_id == dialog_id,
            ChatMessage.direction == MessageDirection.IN.value,
            ChatMessage.deleted_at.is_(None),
            ChatMessage.is_internal.is_(False),
            ChatMessage.id > message_id,
        )
        .order_by(ChatMessage.id.desc())
        .limit(1)
    )
    if newer is not None:
        logger.info(
            "AI skip stale inbound dialog=%s msg=%s newer=%s",
            dialog_id,
            message_id,
            newer,
        )
        return None

    operator_request = _wants_operator(inbound_text)
    onboarding_mode = _is_onboarding_query(inbound_text)

    async def _send_direct(
        reply: str,
        *,
        intent: str,
        confidence: int,
        needs_human: bool = False,
        category: str = "other",
    ) -> PipelineResult:
        """Send a deterministic reply (greeting, data acknowledgment) without LLM."""
        suggestion = AiSuggestion(
            dialog_id=dialog_id,
            message_id=message_id,
            department_id=dialog.department_id,
            status=AiSuggestionStatus.PENDING.value,
            draft_text=reply,
            confidence=confidence,
            intent=intent,
            category=category,
            needs_human=needs_human,
            sources_json="[]",
            raw_response_json=json.dumps(
                {
                    "reply": reply,
                    "confidence": confidence,
                    "intent": intent,
                    "category": category,
                    "needs_human": needs_human,
                    **(
                        {
                            "escalation": _escalation_payload(
                                dialog_id=dialog_id,
                                message_id=message_id,
                                category=category,
                                summary=inbound_text,
                                reason="needs_human",
                            )
                        }
                        if needs_human
                        else {}
                    ),
                },
                ensure_ascii=False,
            ),
        )
        session.add(suggestion)
        await session.flush()
        mode = (profile.mode or AiAgentMode.HYBRID.value).strip().lower()
        can_auto = mode in {AiAgentMode.HYBRID.value, AiAgentMode.AUTO.value}
        channel = dialog.channel
        if channel is None:
            channel = await session.get(Channel, dialog.channel_id)
        if can_auto and channel is not None and channel.status == ChannelStatus.ONLINE.value:
            suggestion_id = suggestion.id
            try:
                sent = await send_ai_text(
                    session,
                    dialog=dialog,
                    channel=channel,
                    text=reply,
                    reply_to_message_id=message_id,
                )
                suggestion = await session.get(AiSuggestion, suggestion_id)
                if suggestion is not None:
                    suggestion.status = AiSuggestionStatus.AUTO_SENT.value
                    suggestion.auto_sent_message_id = sent.id
                    suggestion.resolved_at = sent.created_at
                    await session.flush()
                    await session.commit()
                    return PipelineResult(suggestion=suggestion, auto_sent=True)
            except Exception:
                logger.exception(
                    "AI direct send failed dialog=%s intent=%s", dialog_id, intent
                )
                suggestion = await session.get(AiSuggestion, suggestion_id)
                if suggestion is not None:
                    suggestion.status = AiSuggestionStatus.PENDING.value
                    suggestion.auto_sent_message_id = None
        await session.commit()
        return PipelineResult(suggestion=suggestion, auto_sent=False)

    # Short greeting without LLM — always answer, never pause the dialog.
    if _is_simple_greeting(inbound_text):
        return await _send_direct(
            "Здравствуйте! Чем могу помочь?",
            intent="greeting",
            confidence=95,
        )

    # Client is annoyed / asks to stop — close politely and flag to the manager.
    if _is_dismissive(inbound_text):
        return await _send_direct(
            "Хорошо, не буду отвлекать. Если понадобится помощь — напишите здесь: "
            "помогу с заказами, выплатами или подключением.",
            intent="faq",
            confidence=95,
            needs_human=True,
        )

    async def _handoff_reply(
        *,
        reply: str,
        intent: str,
        pause_reason: str,
        category: str = "other",
    ) -> PipelineResult:
        suggestion = AiSuggestion(
            dialog_id=dialog_id,
            message_id=message_id,
            department_id=dialog.department_id,
            status=AiSuggestionStatus.PENDING.value,
            draft_text=reply,
            confidence=100,
            intent=intent,
            category=category,
            needs_human=True,
            sources_json="[]",
            raw_response_json=json.dumps(
                {
                    "reply": reply,
                    "confidence": 100,
                    "intent": intent,
                    "category": category,
                    "needs_human": True,
                    "citations": [],
                    "escalation": _escalation_payload(
                        dialog_id=dialog_id,
                        message_id=message_id,
                        category=category,
                        summary=inbound_text,
                        reason=pause_reason,
                    ),
                },
                ensure_ascii=False,
            ),
        )
        session.add(suggestion)
        await session.flush()
        from app.ai.handoff import pause_ai_for_dialog

        await pause_ai_for_dialog(session, dialog, reason=pause_reason)

        mode = (profile.mode or AiAgentMode.HYBRID.value).strip().lower()
        can_auto = mode in {AiAgentMode.HYBRID.value, AiAgentMode.AUTO.value}
        channel = dialog.channel
        if channel is None:
            channel = await session.get(Channel, dialog.channel_id)
        if can_auto and channel is not None and channel.status == ChannelStatus.ONLINE.value:
            try:
                sent = await send_ai_text(
                    session,
                    dialog=dialog,
                    channel=channel,
                    text=reply,
                    reply_to_message_id=message_id,
                )
                suggestion.status = AiSuggestionStatus.AUTO_SENT.value
                suggestion.auto_sent_message_id = sent.id
                suggestion.resolved_at = sent.created_at
                await session.flush()
                await session.commit()
                return PipelineResult(suggestion=suggestion, auto_sent=True)
            except Exception:
                logger.exception(
                    "AI handoff send failed dialog=%s intent=%s", dialog_id, intent
                )
                suggestion.status = AiSuggestionStatus.PENDING.value
                suggestion.auto_sent_message_id = None
        await session.commit()
        return PipelineResult(suggestion=suggestion, auto_sent=False)

    # Explicit «оператор» / «менеджер» → handoff without waiting for LLM.
    if operator_request:
        return await _handoff_reply(
            reply="Передаю ваш диалог менеджеру. Ожидайте ответа.",
            intent="operator",
            pause_reason="operator_command",
            category=_guess_category(inbound_text),
        )

    # Price objection/negotiation is handled by the LLM with the KB
    # «Отработка возражений» article instead of a canned handoff.
    objection_mode = is_price_objection(inbound_text) or is_no_orders_query(inbound_text)

    dept_slug = None
    if dialog.department_id is not None:
        dept = await session.get(Department, dialog.department_id)
        if dept is not None:
            dept_slug = dept.slug or dept.name

    history = await _history(session, dialog_id)

    # Registration flow: the client sends personal data / document photos.
    # Acknowledge receipt without echoing the data and hand it to the manager.
    recent_text = " ".join((m.text or "") for m in history[-6:])
    registration_context = _mentions_registration(
        inbound_text
    ) or _mentions_registration(recent_text)
    if registration_context and _wants_self_registration(inbound_text):
        return await _send_direct(
            "Можете оформиться самостоятельно: заполните заявку по ссылке "
            f"{REGISTRATION_LINK}. После отправки её увидит менеджер парка "
            "и поможет с подключением. Если удобнее — пришлите данные в чат, "
            "и мы оформим всё сами.",
            intent="faq",
            confidence=95,
            category="onboarding",
        )
    if registration_context and (
        _looks_like_personal_data(inbound_text)
        or _is_photo_only(inbound_text, attachment_count)
        or any(
            k in inbound_text.lower()
            for k in (
                "когда зарегистр",
                "когда подключ",
                "сколько ждать",
                "что дальше",
                "какой статус",
            )
        )
    ):
        name = (dialog.contact_name or "").strip()
        prefix = f"{name}, " if name else ""
        return await _send_direct(
            f"{prefix}спасибо, данные приняты. Передаю менеджеру парка на проверку — "
            "он свяжется с вами и подскажет следующий шаг. "
            "Если хотите оформиться самостоятельно, заполните заявку по ссылке: "
            f"{REGISTRATION_LINK}",
            intent="faq",
            confidence=95,
            needs_human=True,
            category="onboarding",
        )

    # Onboarding: status is known / they want to join the park.
    if registration_context or onboarding_mode:
        status = _detect_registration_status(inbound_text)
        name = (dialog.contact_name or "").strip()
        prefix = f"{name}, " if name else ""
        if status is not None:
            data = _SELF_DATA if status == "self" else _IP_DATA
            who = "самозанятый" if status == "self" else "ИП"
            return await _send_direct(
                f"{prefix}отлично, для подключения как {who} нужны: {data}. "
                "Пришлите данные сюда — проверим и подключим. Или оформитесь "
                f"самостоятельно по ссылке: {REGISTRATION_LINK}",
                intent="faq",
                confidence=95,
                category="onboarding",
            )
        if onboarding_mode:
            return await _send_direct(
                f"{prefix}мы подключаем самозанятых и ИП. Вы самозанятый или ИП? "
                "Для подключения понадобятся ФИО, телефон, адрес регистрации "
                "и фото водительского удостоверения и СТС с двух сторон. "
                "Можно прислать данные сюда — или оформиться самостоятельно "
                f"по ссылке: {REGISTRATION_LINK}",
                intent="faq",
                confidence=95,
                category="onboarding",
            )

    # Hand-written answer from «База ответов» with a strong match — send it as is,
    # so the model cannot pull unrelated details from older dialog messages.
    if not onboarding_mode:
        manual_answer = await find_manual_answer(
            session,
            department_id=dialog.department_id,
            query=inbound_text,
            use_articles=runtime.use_kb_articles,
        )
        if manual_answer:
            return await _send_direct(
                _clean_reply(manual_answer),
                intent="faq",
                confidence=92,
                category=_guess_category(inbound_text),
            )

    chunks = await retrieve_context(
        session,
        department_id=dialog.department_id,
        query=(
            "как подключиться к парку регистрация данные документы самозанятый или ИП"
            if onboarding_mode
            else inbound_text
        ),
        limit=6 if onboarding_mode else (5 if is_tariff_query(inbound_text) else 4),
        use_articles=runtime.use_kb_articles,
    )
    has_rag = bool(chunks)

    # No KB match: never invent an answer, but do not leave the client in silence.
    if not has_rag and "?" in inbound_text:
        return await _send_direct(
            "Сейчас уточню у менеджера и вернусь с ответом в этом чате.",
            intent="faq",
            confidence=95,
            needs_human=True,
            category=_guess_category(inbound_text),
        )

    tariff_mode = is_tariff_query(inbound_text)
    reply_words = int(runtime.max_reply_words or 150)
    # Listing tariffs from KB may need a bit more room — still no hard-coded facts.
    if tariff_mode:
        reply_words = max(reply_words, 180)
    elif objection_mode:
        # Objection scripts need a couple of sentences, not a one-liner.
        reply_words = max(reply_words, 120)
    else:
        # Comprehensive FAQ answers: facts + explanation + recommendation.
        reply_words = max(80, min(reply_words, 220))
    # Несколько вопросов в одном сообщении — даём место ответить на каждый.
    if inbound_text.count("?") >= 2:
        reply_words = max(reply_words, 240)
    prompt = _build_prompt(
        profile=profile,
        dialog=dialog,
        history=history,
        chunks=chunks,
        department_slug=dept_slug,
        max_reply_words=reply_words,
        tariff_mode=tariff_mode,
        objection_mode=objection_mode,
    )

    try:
        raw = await chat_completion(
            messages=prompt,
            model=(profile.gigachat_model or runtime.default_model or "GigaChat"),
            # Factual tariff/commission answers: stick closer to KB text.
            temperature=0.1 if tariff_mode else None,
            # JSON envelope + reply needs room; 512 truncates and breaks parsing.
            max_tokens=max(int(runtime.max_tokens or 512), 1200),
            cfg=runtime,
        )
    except GigaChatError:
        logger.exception("GigaChat completion failed dialog=%s", dialog_id)
        return None

    parsed = _parse_llm_json(raw)
    reply = _trim_fluff(_clean_reply(str(parsed.get("reply") or "")))
    if not reply:
        return None
    confidence = _normalize_confidence(parsed.get("confidence"))
    intent = str(parsed.get("intent") or "other").strip().lower()[:64]
    category = _normalize_category(parsed.get("category"), text=inbound_text)
    needs_human = bool(parsed.get("needs_human", True))
    # The model sometimes answers with plain text instead of JSON. If the
    # answer is substantive and grounded in KB, treat it as a normal reply.
    if parsed.get("_degraded") and has_rag and len(reply) >= 60:
        needs_human = False
        confidence = max(confidence, 75)
        if intent in {"", "other"}:
            intent = "faq"
    # Sber-style RAG gate: no knowledge context → escalate, never auto.
    escalate_reason = "needs_human"
    if not has_rag:
        needs_human = True
        confidence = min(confidence, 40)
        escalate_reason = "no_rag"
    reply_l = reply.lower()
    if any(marker in reply_l for marker in _ESCALATE_MARKERS):
        needs_human = True
    # Safety validator (ТЗ §10): no «я проверил», no guarantees.
    safety_reason = _unverified_claim_reason(reply)
    if safety_reason:
        needs_human = True
        confidence = min(confidence, 60)
        escalate_reason = safety_reason

    last_ai_text = ""
    for msg in reversed(history):
        if msg.direction == MessageDirection.OUT.value and bool(getattr(msg, "is_ai", False)):
            last_ai_text = (msg.text or "").strip()
            break
    # Never auto-spam the same tariff blurb when the client changed the topic.
    similar_to_last = bool(last_ai_text and _too_similar(reply, last_ai_text))
    repeating_tariff_wall = bool(
        last_ai_text
        and _looks_like_tariff_dump(last_ai_text)
        and _looks_like_tariff_dump(reply)
        and not tariff_mode
    )
    block_duplicate_auto = similar_to_last or repeating_tariff_wall
    if block_duplicate_auto:
        # Don't leave the client in silence — escalate instead of re-sending the wall.
        return await _handoff_reply(
            reply=(
                "По этому вопросу уже ответил выше. Передаю менеджеру — "
                "он продолжит диалог."
            ),
            intent="objection" if repeating_tariff_wall else "other",
            pause_reason="duplicate_ai_reply",
        )

    sources = [c.as_source() for c in chunks]

    raw_payload: dict[str, Any] = {"raw": raw[:6000], "category": category}
    if needs_human:
        raw_payload["escalation"] = _escalation_payload(
            dialog_id=dialog_id,
            message_id=message_id,
            category=category,
            summary=inbound_text,
            reason=escalate_reason,
        )

    suggestion = AiSuggestion(
        dialog_id=dialog_id,
        message_id=message_id,
        department_id=dialog.department_id,
        status=AiSuggestionStatus.PENDING.value,
        draft_text=reply[:4000],
        confidence=confidence,
        intent=intent,
        category=category,
        needs_human=needs_human,
        sources_json=json.dumps(sources, ensure_ascii=False),
        raw_response_json=json.dumps(raw_payload, ensure_ascii=False)[:8000],
    )
    session.add(suggestion)
    await session.flush()

    # Do NOT pause the whole dialog on LLM needs_human — that blocked follow-ups
    # like «Привет» → pause → «какие условия парка» ignored. Pause only on
    # explicit operator / price objection / duplicate wall / human outbound.

    mode = (profile.mode or AiAgentMode.HYBRID.value).strip().lower()
    primary = {
        p.strip().lower()
        for p in (profile.primary_intents or "").split(",")
        if p.strip()
    } or set(PRIMARY_DEFAULT)

    confidence_min = int(profile.auto_confidence_min or 55)
    intent_tokens = _intent_tokens(intent)
    # Safe short intents: slightly lower bar when RAG matched.
    if intent_tokens & {"greeting", "thanks"} and has_rag:
        confidence_min = min(confidence_min, 50)
    can_auto = (
        mode in {AiAgentMode.HYBRID.value, AiAgentMode.AUTO.value}
        and not needs_human
        and confidence >= confidence_min
        and _intent_allows_auto(intent, primary)
        and not block_duplicate_auto
    )
    if runtime.require_rag_for_auto and not has_rag:
        can_auto = False
    # Greetings may auto without RAG; factual answers still need KB when required.
    if (
        runtime.require_rag_for_auto
        and not has_rag
        and intent_tokens & {"greeting", "thanks"}
    ):
        can_auto = mode in {AiAgentMode.HYBRID.value, AiAgentMode.AUTO.value}
    auto_limit = int(profile.max_auto_replies_per_dialog or 0)
    auto_count = 0
    cap_reached = False
    if can_auto:
        auto_count = await _count_auto_replies(session, dialog)
        if auto_limit > 0 and auto_count >= auto_limit:
            cap_reached = True
            can_auto = False
    if can_auto:
        # Idempotency: an AI reply already exists for this inbound message
        # (e.g. crash after send, then retry) — never auto-reply twice.
        already = await session.scalar(
            select(ChatMessage.id)
            .where(
                ChatMessage.reply_to_message_id == message_id,
                ChatMessage.is_ai.is_(True),
                ChatMessage.status != MessageStatus.FAILED.value,
            )
            .limit(1)
        )
        if already is not None:
            logger.info(
                "AI skip auto-send: reply already exists dialog=%s msg=%s",
                dialog_id,
                message_id,
            )
            can_auto = False
    logger.info(
        "AI decide dialog=%s msg=%s intent=%s conf=%s needs_human=%s has_rag=%s "
        "dup=%s can_auto=%s auto_count=%s auto_limit=%s cap=%s",
        dialog_id,
        message_id,
        intent,
        confidence,
        needs_human,
        has_rag,
        block_duplicate_auto,
        can_auto,
        auto_count,
        auto_limit,
        cap_reached,
    )

    channel = dialog.channel
    if channel is None:
        channel = await session.get(Channel, dialog.channel_id)
    if can_auto and channel is not None and channel.status == ChannelStatus.ONLINE.value:
        suggestion_id = suggestion.id
        try:
            sent = await send_ai_text(
                session,
                dialog=dialog,
                channel=channel,
                text=reply,
                reply_to_message_id=message_id,
            )
            # send_ai_text commits its own session work — reload suggestion row.
            suggestion = await session.get(AiSuggestion, suggestion_id)
            if suggestion is None:
                await session.commit()
                return None
            suggestion.status = AiSuggestionStatus.AUTO_SENT.value
            suggestion.auto_sent_message_id = sent.id
            suggestion.resolved_at = sent.created_at
            await session.flush()
            await session.commit()
            return PipelineResult(suggestion=suggestion, auto_sent=True)
        except Exception:
            logger.exception("AI auto-send failed dialog=%s", dialog_id)
            suggestion = await session.get(AiSuggestion, suggestion_id)
            if suggestion is not None:
                suggestion.status = AiSuggestionStatus.PENDING.value
                suggestion.auto_sent_message_id = None

    await session.commit()
    return PipelineResult(suggestion=suggestion, auto_sent=False)
