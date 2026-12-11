"""AI objection handling: retrieval prefers objection scripts and auto is allowed."""

from __future__ import annotations

from app.ai.pipeline import PRIMARY_DEFAULT, _intent_allows_auto, _is_simple_greeting
from app.ai.rag import _score, is_no_orders_query, is_price_objection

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
