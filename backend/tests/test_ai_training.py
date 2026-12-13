"""Historical dialogs → AI learning examples (RAG few-shot), no fine-tuning."""

from __future__ import annotations

from types import SimpleNamespace

from app.ai.training import (
    anonymize_text,
    extract_pairs,
    is_useful_pair,
    normalize_question,
)


def _msg(direction: str, text: str, operator_id: int | None = None):
    return SimpleNamespace(direction=direction, text=text, operator_id=operator_id)


def test_anonymize_removes_phone_and_email() -> None:
    text = "Позвоните +7 902 230-06-80 или напишите ivan@example.com"
    cleaned = anonymize_text(text)
    assert "902" not in cleaned
    assert "ivan@" not in cleaned
    assert "[телефон]" in cleaned and "[email]" in cleaned


def test_anonymize_strips_leading_client_name() -> None:
    assert anonymize_text("Максим, откройте «Деньги»") == "откройте «Деньги»"


def test_useful_pair_filters_handoffs_and_greetings() -> None:
    assert is_useful_pair("Как вывести деньги на карту?", "Откройте «Деньги» → «Баланс».") is True
    assert is_useful_pair("Привет", "Здравствуйте! Чем могу помочь?") is False
    assert is_useful_pair(
        "Как привязать карту?",
        "Передаю ваш диалог менеджеру. Ожидайте ответа.",
    ) is False


def test_extract_pairs_uses_human_answers_only() -> None:
    messages = [
        _msg("in", "Как вывести деньги?"),
        _msg("out", "Автоответ ИИ", operator_id=None),
        _msg("in", "Как привязать карту?"),
        _msg("out", "Откройте «Деньги» → «Баланс» → «Ещё» → «Реквизиты».", operator_id=7),
    ]
    pairs = extract_pairs(messages)
    assert len(pairs) == 1
    assert "привязать" in pairs[0][0].text
    assert "Реквизиты" in pairs[0][1].text


def test_normalize_question_is_stable() -> None:
    assert normalize_question("  Как вывести ДЕНЬГИ?! ") == "как вывести деньги"
