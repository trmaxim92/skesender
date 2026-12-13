"""AI objection handling: retrieval prefers objection scripts and auto is allowed."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.ai.pipeline import (
    AI_CATEGORIES,
    PRIMARY_DEFAULT,
    REGISTRATION_LINK,
    _clean_reply,
    _detect_registration_status,
    _guess_category,
    _intent_allows_auto,
    _is_dismissive,
    _is_onboarding_query,
    _is_photo_only,
    _is_simple_greeting,
    _looks_like_person_name,
    _looks_like_personal_data,
    _mentions_registration,
    _normalize_category,
    _parse_llm_json,
    _unverified_claim_reason,
    _wants_self_registration,
)
from app.ai.rag import (
    _score,
    find_manual_answer,
    is_no_orders_query,
    is_price_objection,
    rank_examples,
)

_OBJECTION_TITLE = "Отработка возражения: «У вас высокая комиссия парка»"
_OBJECTION_BODY = (
    "Понимаю ваше беспокойство. Количество заказов зависит от спроса, района и тарифа, "
    "а не от размера парка. Комиссия парка — 2% с каждой поездки."
)
_TARIFF_TITLE = "Комиссия парка"
_TARIFF_BODY = "Комиссия парка 2% с каждой поездки. Тарифы и условия вывода."


def test_price_objection_retrieves_script_over_tariff_article() -> None:
    query = "Дорого, у другого парка комиссия ниже"
    assert is_price_objection(query) is True

    objection_score = _score(query, _OBJECTION_TITLE, _OBJECTION_BODY)
    tariff_score = _score(query, _TARIFF_TITLE, _TARIFF_BODY)
    assert objection_score > 0
    assert objection_score > tariff_score


def test_no_orders_retrieves_objection_script() -> None:
    query = "В вашем парке нет заказов"
    assert is_no_orders_query(query) is True

    script_title = "Отработка возражения: «В вашем парке нет заказов»"
    script_score = _score(
        query,
        script_title,
        "Количество заказов зависит от спроса пассажиров и района.",
    )
    tariff_score = _score(query, _TARIFF_TITLE, _TARIFF_BODY)
    assert script_score > 0
    assert script_score > tariff_score


def test_objection_intent_is_always_auto_eligible() -> None:
    assert "objection" in PRIMARY_DEFAULT
    assert _intent_allows_auto("objection", {"faq", "greeting"}) is True


def test_new_price_objection_markers() -> None:
    assert is_price_objection("Я переплачиваю, зачем мне парк") is True
    assert is_price_objection("Это невыгодно по комиссии") is True


def test_topic_title_wins_on_cancellation_question() -> None:
    query = "Что будет за отмену заказа"
    answer = _score(
        query,
        "Отмена заказа и работа с заказами: правила и приоритет",
        "Отмены и пропуски влияют на приоритет.",
    )
    generic = _score(
        query,
        "Мало заказов в Яндекс Про: причины снижения количества поездок",
        "Количество заказов зависит от спроса. Пропуски и отмены влияют на приоритет.",
    )
    assert answer > generic


def test_greeting_with_slang_is_still_greeting() -> None:
    assert _is_simple_greeting("Хай петушки") is True
    assert _is_simple_greeting("Привет") is True


def test_greeting_with_real_question_goes_to_llm() -> None:
    assert _is_simple_greeting("Привет, какие тарифы?") is False
    assert _is_simple_greeting("Привет какие тарифы") is False


def test_reply_drops_service_fields() -> None:
    assert _clean_reply("Вот данные для регистрации. needs_human=false") == (
        "Вот данные для регистрации."
    )


def test_truncated_json_recovers_reply_and_flags() -> None:
    raw = (
        '{"reply":"Для регистрации нужны ФИО и телефон","confidence":85,'
        '"intent":"faq","needs_human":false'
    )
    parsed = _parse_llm_json(raw)
    assert parsed["reply"] == "Для регистрации нужны ФИО и телефон"
    assert parsed["confidence"] == 85
    assert parsed["intent"] == "faq"
    assert parsed["needs_human"] is False


def test_unquoted_flags_are_recovered() -> None:
    raw = '{"reply":"Для подключения нужны ФИО и телефон. needs_human=false'
    parsed = _parse_llm_json(raw)
    assert parsed["reply"] == "Для подключения нужны ФИО и телефон."
    assert parsed["needs_human"] is False


def test_plain_text_answer_is_not_rejected() -> None:
    raw = "Здравствуйте! Для регистрации нужны ФИО, телефон и фото документов."
    parsed = _parse_llm_json(raw)
    assert parsed["reply"] == raw
    assert parsed["_degraded"] is True


def test_reply_drops_internal_article_references() -> None:
    text = (
        "Для регистрации нужны ФИО и телефон. "
        "Подробности — в статье «Регистрация в парке «Космо»: какие данные нужны». "
        "Подробности — в статье «Регистрация в парке «Космо»: какие данные нужны»."
    )
    assert _clean_reply(text) == "Для регистрации нужны ФИО и телефон."


def test_registration_query_prefers_registration_article() -> None:
    query = "Как зарегистрироваться"
    registration = _score(
        query,
        "Регистрация в парке «Космо»: какие данные и документы нужны",
        "Регистрация и подключение через парк: данные, документы.",
    )
    payout = _score(
        query,
        "Яндекс Про: выплаты, как вывести деньги на карту, документы и поддержка",
        "Вывод денег на карту и реквизиты.",
    )
    assert registration > payout


def test_insurance_query_prefers_matching_article() -> None:
    query = "Что такое ОСГОП"
    osgop = _score(
        query,
        "ОСГОП: зачем нужен полис, как оформить и уведомить",
        "Полис защищает пассажира.",
    )
    osago = _score(
        query,
        "ОСАГО на 1 день через Яндекс Про: как оформить и сколько стоит",
        "ОСАГО страхует водителя.",
    )
    assert osgop > osago


def test_detects_registration_data() -> None:
    assert (
        _looks_like_personal_data(
            "Тряпкин Максим Петрович 79022300680 Инсар Чернышевского 5а"
        )
        is True
    )
    assert _looks_like_personal_data("ИНН 123456789012 адрес регистрации") is True
    assert _looks_like_personal_data("Как зарегистрироваться?") is False


def test_photo_and_registration_context() -> None:
    assert _is_photo_only("📷 Фото", 0) is True
    assert _is_photo_only("", 2) is True
    assert _mentions_registration("Сейчас направлю данные для регистрации") is True
    assert _mentions_registration("Какая комиссия у вас?") is False


def test_self_registration_choice() -> None:
    assert _wants_self_registration("Хочу зарегистрироваться сам") is True
    assert _wants_self_registration("оформлю сам") is True
    assert REGISTRATION_LINK.startswith("https://forms.fleet.yandex.ru/")


def test_onboarding_queries_are_detected() -> None:
    assert _is_onboarding_query("Хочу работать в вашем парке") is True
    assert _is_onboarding_query("Как подключиться к вам?") is True
    assert _is_onboarding_query("Как зарегистрироваться в вашем парке") is True
    assert _is_onboarding_query("Хочу к вам устроиться") is True
    assert _is_onboarding_query("Как зарегистрироваться в Яндекс Про") is False
    assert _is_onboarding_query("Какая комиссия у вас?") is False


def test_person_name_is_personal_data() -> None:
    assert _looks_like_person_name("Тряпкин МАксим Петрович") is True
    assert _looks_like_person_name("Тряпкин Максим") is True
    assert _looks_like_person_name("Как зарегистрироваться") is False
    assert _looks_like_personal_data("Тряпкин МАксим Петрович") is True


def test_status_answer_is_detected() -> None:
    assert _detect_registration_status("Самозанятый") == "self"
    assert _detect_registration_status("Я самозанятый") == "self"
    assert _detect_registration_status("У меня ИП") == "ip"
    assert _detect_registration_status("Можно работать без самозанятости?") is None
    assert _detect_registration_status("Чем отличается самозанятый от ИП?") is None


def test_reply_is_plain_text_without_markdown() -> None:
    text = "**Важно**\n\n## Шаги\n\n1. Откройте `Деньги`\n2. Нажмите «Баланс»"
    cleaned = _clean_reply(text)
    assert "**" not in cleaned
    assert "##" not in cleaned
    assert "`" not in cleaned
    assert "Важно" in cleaned and "Деньги" in cleaned


def test_reply_is_capped_for_messengers() -> None:
    cleaned = _clean_reply("а" * 1200)
    assert len(cleaned) <= 950


def test_dismissive_messages_are_detected() -> None:
    assert _is_dismissive("Отвали") is True
    assert _is_dismissive("Хватит писать") is True
    assert _is_dismissive("Нет заказов сука") is False
    assert _is_dismissive("Почему не приходят заказы?") is False


def _example(question: str, answer: str, source: str = "learned"):
    return SimpleNamespace(
        user_question=question, operator_answer=answer, source=source
    )


def test_manual_answer_ranks_above_learned() -> None:
    learned = _example(
        "Как вывести деньги на карту?",
        "Откройте раздел «Деньги» и выведите на карту.",
    )
    manual = _example(
        "Как вывести деньги на карту?",
        "В Яндекс Про откройте «Деньги» → «Баланс» и нажмите «Вывести на карту».",
        "manual",
    )
    ranked = rank_examples("как вывести деньги на карту", [learned, manual])
    assert ranked[0][1] is manual


def test_manual_answer_without_topic_match_is_not_pulled() -> None:
    off_topic = _example(
        "Как поменять масло в машине?",
        "Замените масло по регламенту и проверьте фильтр.",
        "manual",
    )
    ranked = rank_examples("вывести деньги на карту", [off_topic])
    assert ranked[0][0] == 0


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _FakeSession:
    def __init__(self, rows):
        self._rows = rows

    async def execute(self, *_args, **_kwargs):
        return _FakeResult(self._rows)


@pytest.mark.asyncio
async def test_manual_answer_sent_only_on_strong_match() -> None:
    strong = _example(
        "Смена, добавление авто",
        "Для смены авто пришлите номер телефона и фото СТС нового авто.",
        "manual",
    )
    weak = _example("Автокурьером", "О готовности профиля сообщу", "learned")

    assert (
        await find_manual_answer(
            _FakeSession([weak]), department_id=None, query="Смена авто"
        )
        is None
    )
    answer = await find_manual_answer(
        _FakeSession([strong]), department_id=None, query="Смена авто"
    )
    assert answer == "Для смены авто пришлите номер телефона и фото СТС нового авто."


@pytest.mark.asyncio
async def test_manual_answer_ignores_off_topic_entry() -> None:
    off_topic = _example(
        "Как вывести деньги на карту?",
        "Откройте «Деньги» → «Баланс».",
        "manual",
    )
    assert (
        await find_manual_answer(
            _FakeSession([off_topic]), department_id=None, query="Смена авто"
        )
        is None
    )


def test_guess_category_covers_driver_wording() -> None:
    assert _guess_category("Стою час, заказы не приходят") == "no_orders"
    assert _guess_category("Смена авто") == "car"
    assert _guess_category("У вас дорого, комиссия высокая") == "commission"
    assert _guess_category("Не пришли деньги на карту") == "payouts"
    assert _guess_category("Просят разрешение перевозчика") == "carrier_permit"
    assert _guess_category("Как подключиться к парку?") == "onboarding"
    assert _guess_category("Спасибо") == "other"
    assert _guess_category("Смена авто") in AI_CATEGORIES


def test_normalize_category_accepts_russian_and_falls_back() -> None:
    assert _normalize_category("car") == "car"
    assert _normalize_category("самозанятость") == "self_employment"
    assert _normalize_category("other", text="не приходят заказы") == "no_orders"


def test_unverified_claim_and_promise_are_detected() -> None:
    assert _unverified_claim_reason("Я проверил ваш профиль, всё в порядке.") == "claims_checked"
    assert _unverified_claim_reason("Ваша выплата уже начислена.") == "claims_checked"
    assert _unverified_claim_reason("Гарантируем, что заказы будут.") == "unsafe_promise"
    assert _unverified_claim_reason("Проверьте раздел «Деньги» → «Баланс».") is None
