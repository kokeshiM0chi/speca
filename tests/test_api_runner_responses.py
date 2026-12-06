"""CodexAPIRunner over the OpenAI Responses API (GPT-6.x tool calling).

Drives the full tool loop against an httpx.MockTransport, so the request
shapes we send and the response shapes we parse are both pinned.
"""

import asyncio
import json
import os
import re
import sys

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from orchestrator.api_runner import (  # noqa: E402
    APIRunner,
    CodexAPIRunner,
    RESPONSES_TOOL_DEFINITIONS,
    TOOL_DEFINITIONS,
)
from orchestrator.config import get_phase_config  # noqa: E402

RESULT = {"items": [{"property_id": "PROP-x-001", "verdict": "ok"}]}


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("SPECA_OUTPUT_DIR", str(tmp_path / "outputs"))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-6.1-sol")
    monkeypatch.setenv("SPECA_API_REASONING_EFFORT", "medium")
    for k in ("OPENAI_API_MODE", "OPENAI_RESPONSES_STORE", "SPECA_API_MAX_TOKENS",
              "SPECA_API_TURN_TIMEOUT", "SPECA_PROMPT_CACHE", "OPENAI_BASE_URL"):
        monkeypatch.delenv(k, raising=False)


def _runner(handler, cls=CodexAPIRunner):
    runner = cls(get_phase_config("03"), asyncio.Semaphore(1))
    runner._http_transport = httpx.MockTransport(handler)
    return runner


def _output_file(body):
    first = body["input"][0] if "input" in body else body["messages"][0]
    # The template's own usage example also contains OUTPUT_FILE=...; the
    # real per-batch argument is the last occurrence (args block at the end).
    return re.findall(r"OUTPUT_FILE=(\S+)", first["content"])[-1]


def _write_call(path):
    return {
        "type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "Write",
        "arguments": json.dumps({"file_path": path, "content": json.dumps(RESULT)}),
        "status": "completed",
    }


REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc"}


def _final_message():
    return {
        "type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
        "content": [{"type": "output_text", "text": "done", "annotations": []}],
    }


def _resp(rid, output, status="completed", incomplete=None):
    return {
        "id": rid, "object": "response", "status": status,
        "incomplete_details": incomplete, "output": output,
        "usage": {"input_tokens": 100, "output_tokens": 20,
                  "input_tokens_details": {"cached_tokens": 40}},
    }


def test_defaults():
    r = CodexAPIRunner(get_phase_config("03"), asyncio.Semaphore(1))
    assert r.api_mode == "responses"
    assert r.max_tokens == 32768
    assert r.turn_timeout == 300.0
    assert r.prompt_cache_enabled is False
    base = APIRunner(get_phase_config("03"), asyncio.Semaphore(1))
    assert base.api_mode == "chat" and base.max_tokens == 16384


def test_responses_tool_shape():
    assert [t["name"] for t in RESPONSES_TOOL_DEFINITIONS] == [
        t["function"]["name"] for t in TOOL_DEFINITIONS
    ]
    for t in RESPONSES_TOOL_DEFINITIONS:
        assert t["type"] == "function" and t["strict"] is False
        assert "function" not in t and t["parameters"]["type"] == "object"


def test_stateless_tool_loop():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/responses")
        assert request.headers["authorization"] == "Bearer sk-test"
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            return httpx.Response(200, json=_resp("resp_1", [REASONING, _write_call(_output_file(body))]))
        return httpx.Response(200, json=_resp("resp_2", [_final_message()]))

    runner = _runner(handler)
    results = asyncio.run(runner._execute_batch([{"property_id": "PROP-x-001"}], 0, 0))
    assert results == RESULT["items"]

    first, second = requests
    for body in requests:
        assert body["model"] == "gpt-6.1-sol"
        assert body["reasoning"] == {"effort": "medium"}
        assert body["max_output_tokens"] == 32768
        assert body["store"] is False
        assert body["include"] == ["reasoning.encrypted_content"]
        assert "messages" not in body and "max_tokens" not in body
        assert "previous_response_id" not in body
    assert first["input"][0]["role"] == "user"
    # Turn 2 resends everything: user msg, reasoning, function_call, output.
    types = [it.get("type", "message") for it in second["input"]]
    assert types == ["message", "reasoning", "function_call", "function_call_output"]
    out = second["input"][-1]
    assert out["call_id"] == "call_1"
    assert isinstance(out["output"], str) and out["output"]
    assert not out["output"].startswith("Error")


def test_stateful_mode_chains_previous_response(monkeypatch):
    monkeypatch.setenv("OPENAI_RESPONSES_STORE", "1")
    requests = []

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            return httpx.Response(200, json=_resp("resp_1", [REASONING, _write_call(_output_file(body))]))
        return httpx.Response(200, json=_resp("resp_2", [_final_message()]))

    results = asyncio.run(_runner(handler)._execute_batch([{"property_id": "PROP-x-001"}], 0, 0))
    assert results == RESULT["items"]
    first, second = requests
    assert first["store"] is True and "previous_response_id" not in first
    assert "include" not in first
    assert second["previous_response_id"] == "resp_1"
    assert [it["type"] for it in second["input"]] == ["function_call_output"]


def test_unencrypted_reasoning_not_resent(monkeypatch):
    monkeypatch.delenv("SPECA_API_REASONING_EFFORT")
    requests = []

    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            bare = {"type": "reasoning", "id": "rs_1", "summary": []}
            return httpx.Response(200, json=_resp("resp_1", [bare, _write_call(_output_file(body))]))
        return httpx.Response(200, json=_resp("resp_2", [_final_message()]))

    asyncio.run(_runner(handler)._execute_batch([{"property_id": "PROP-x-001"}], 0, 0))
    first, second = requests
    assert "reasoning" not in first and "include" not in first
    assert "reasoning" not in [it.get("type") for it in second["input"]]


def test_incomplete_max_output_tokens_stops(capsys):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json=_resp(
            "resp_1", [REASONING], status="incomplete",
            incomplete={"reason": "max_output_tokens"}))

    results = asyncio.run(_runner(handler)._execute_batch([{"property_id": "PROP-x-001"}], 0, 0))
    assert results is None
    assert len(calls) == 1
    assert "SPECA_API_MAX_TOKENS" in capsys.readouterr().err


def test_chat_mode_opt_out(monkeypatch):
    monkeypatch.setenv("OPENAI_API_MODE", "chat")
    paths = []

    def handler(request):
        paths.append(request.url.path)
        body = json.loads(request.content)
        assert "messages" in body and body["reasoning_effort"] == "medium"
        if len(paths) == 1:
            return httpx.Response(200, json={
                "choices": [{"finish_reason": "tool_calls", "message": {
                    "role": "assistant", "content": None,
                    "tool_calls": [{"id": "c1", "type": "function", "function": {
                        "name": "Write",
                        "arguments": json.dumps({"file_path": _output_file(body),
                                                 "content": json.dumps(RESULT)})}}]}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "done"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    results = asyncio.run(_runner(handler)._execute_batch([{"property_id": "PROP-x-001"}], 0, 0))
    assert results == RESULT["items"]
    assert all(p.endswith("/chat/completions") for p in paths)


def test_invalid_mode_falls_back(monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_MODE", "bogus")
    r = CodexAPIRunner(get_phase_config("03"), asyncio.Semaphore(1))
    assert r.api_mode == "responses"
    assert "OPENAI_API_MODE" in capsys.readouterr().err
