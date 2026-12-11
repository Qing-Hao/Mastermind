"""The AI review suggestions, mirroring `app/ai.py`. Offline: the provider is an
`httpx.MockTransport` behind the one `http_client` seam."""

import json

import httpx
import pytest

from app import ai


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in (ai.ENV_KEY, ai.ENV_MODEL, ai.ENV_BASE_URL):
        monkeypatch.delenv(name, raising=False)
    ai._cache.clear()
    yield
    ai._cache.clear()


def stub(monkeypatch, handler):
    calls = []

    def record(request):
        calls.append(request)
        return handler(request)

    monkeypatch.setattr(ai, "http_client",
                        lambda timeout=None: httpx.Client(transport=httpx.MockTransport(record)))
    return calls


def reply(patterns, questions):
    content = json.dumps({"patterns": patterns, "questions": questions})
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


DIGEST = {"year": 2026, "subject": "team", "sprint_work": {"product": {"sp": 9, "items": 2}}}


def test_without_a_key_it_is_off_and_calls_nobody(monkeypatch):
    calls = stub(monkeypatch, lambda request: reply([], []))
    found = ai.suggest(DIGEST)
    assert found["status"] == "off"
    assert ai.ENV_KEY in found["detail"]
    assert calls == []


def test_with_a_key_it_asks_once_and_reuses_the_answer(monkeypatch):
    monkeypatch.setenv(ai.ENV_KEY, "sk-test")
    calls = stub(monkeypatch, lambda request: reply(["Steady SP"], ["Why Q3?"]))

    first = ai.suggest(DIGEST)
    second = ai.suggest(DIGEST)
    assert first["status"] == "ok" and first["patterns"] == ["Steady SP"]
    assert (first["cached"], second["cached"]) == (False, True)
    assert len(calls) == 1

    ai.suggest(DIGEST, refresh=True)
    assert len(calls) == 2


def test_changed_figures_ask_again(monkeypatch):
    monkeypatch.setenv(ai.ENV_KEY, "sk-test")
    calls = stub(monkeypatch, lambda request: reply(["a"], ["b"]))
    ai.suggest(DIGEST)
    ai.suggest({**DIGEST, "year": 2025})
    assert len(calls) == 2


def test_the_request_carries_the_key_model_and_figures(monkeypatch):
    monkeypatch.setenv(ai.ENV_KEY, "sk-test")
    monkeypatch.setenv(ai.ENV_MODEL, "openai:gpt-test")
    monkeypatch.setenv(ai.ENV_BASE_URL, "https://proxy.example/v1/")
    calls = stub(monkeypatch, lambda request: reply([], []))
    ai.suggest(DIGEST)

    request = calls[0]
    assert str(request.url) == "https://proxy.example/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-test"
    body = json.loads(request.content)
    assert body["model"] == "gpt-test"
    assert json.loads(body["messages"][1]["content"]) == DIGEST
    assert "Do not rate" in body["messages"][0]["content"]


def test_a_provider_error_is_a_state_and_never_echoes_the_key(monkeypatch):
    monkeypatch.setenv(ai.ENV_KEY, "sk-secret")
    stub(monkeypatch, lambda request: httpx.Response(
        401, json={"error": {"message": "Incorrect API key provided"}}))
    found = ai.suggest(DIGEST)
    assert found["status"] == "error"
    assert "401" in found["detail"] and "Incorrect API key" in found["detail"]
    assert "sk-secret" not in json.dumps(found)


def test_an_unreachable_provider_is_a_state(monkeypatch):
    monkeypatch.setenv(ai.ENV_KEY, "sk-test")

    def refuse(request):
        raise httpx.ConnectError("no route")

    stub(monkeypatch, refuse)
    assert ai.suggest(DIGEST)["status"] == "error"


def test_an_unreadable_reply_is_an_error_not_a_crash(monkeypatch):
    monkeypatch.setenv(ai.ENV_KEY, "sk-test")
    stub(monkeypatch, lambda request: httpx.Response(
        200, json={"choices": [{"message": {"content": "not json"}}]}))
    assert ai.suggest(DIGEST)["status"] == "error"


def test_replies_are_trimmed_and_capped():
    content = json.dumps({"patterns": ["  one\n two ", ""] + ["x"] * 10, "questions": []})
    found = ai.parse_reply({"choices": [{"message": {"content": content}}]})
    assert found["patterns"][0] == "one two"
    assert len(found["patterns"]) == ai.MAX_ITEMS


def test_the_digest_drops_positions_and_keeps_figures():
    review = {
        "year": 2026, "subject": "team", "settings": {"big_points": 15},
        "work": {"product": {"sp": 9, "items": 2},
                 "platform": {"sp": 5, "items": 1, "list": [{"task": "CI", "sp": 5, "sprint": 1}]},
                 "interrupts": {"hours": 1.5, "items": 1, "no_time": 0, "list": []},
                 "reviews": {"count": 3, "credit": 3}, "per_sprint": [], "projects": [],
                 "unlinked": {"items": 0, "sp": 0}},
        "problems": [{"block": 2, "row": 3, "cell": "x"}],
        "glance": [{"handle": "QingHao", "product_sp": 5}],
    }
    digest = ai.review_digest(review)
    assert digest["rows_that_count_for_nobody"] == 1
    assert digest["sprint_work"]["platform_items"] == [{"task": "CI", "sp": 5, "sprint": 1}]
    assert digest["people"] == [{"handle": "QingHao", "product_sp": 5}]
    assert "block" not in json.dumps(digest)


def test_a_person_gets_the_one_to_one_instruction():
    assert "1:1" in ai.review_prompt({"subject": "QingHao"})
    assert "whole team" in ai.review_prompt({"subject": "team"})
