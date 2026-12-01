from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.jobs import Job, JobCancelled
from app import main
from app.workspace import Workspace
from app.llm import (
    FakeProvider,
    ImageInputConfig,
    LLMConfig,
    LLMReply,
    ResponsesProvider,
    WebSearchSettings,
    available_models,
    load_config,
)
from app.models import DETECT_PROMPT_VERSION, TRANSLATE_PROMPT_VERSION, TranslateBubble
from app.translate import (
    DEFAULT_OCR_PROMPT,
    DEFAULT_TRANSLATE_PROMPT,
    clear_detection,
    clear_translation,
    detect_page,
    detect_pages,
    ocr_bubble,
    ocr_pages,
    translate_page,
    translate_pages,
)
from app.translate_store import TranslateStore


def write_page(path: Path, color: str = "white") -> None:
    Image.new("RGB", (120, 180), color).save(path)


def make_store(tmp_path: Path, names: tuple[str, ...] = ("01.png",)) -> TranslateStore:
    raw = tmp_path / "raw"
    raw.mkdir()
    for name in names:
        write_page(raw / name)
    return TranslateStore(tmp_path)


def reply(value: dict, input_tokens: int = 11, output_tokens: int = 7) -> LLMReply:
    return LLMReply(json.dumps(value, ensure_ascii=False), input_tokens, output_tokens, {"id": "response-test"})


def wait_for_job(client: TestClient, job_id: str) -> dict:
    for _ in range(100):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"done", "error", "cancelled"}:
            return job
        time.sleep(0.01)
    raise AssertionError(f"job {job_id} did not finish")


def test_missing_translation_only_targets_nonempty_source_and_empty_translation(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    cases = [
        ("pending", "source", " \n ", True),
        ("existing", "source", "keep this", False),
        ("locked", "source", "locked text", True),
        ("empty-source", "", "", False),
        ("whitespace-source", " \n ", "", False),
    ]
    document.bubbles = [
        TranslateBubble(
            id=id_, box={"x": 1, "y": 2, "w": 20, "h": 30}, order=index,
            text=text, translation=translation, translationLocked=locked,
        )
        for index, (id_, text, translation, locked) in enumerate(cases)
    ]
    store.save_document("01", document)
    provider = FakeProvider([reply({"translations": [{"id": "pending", "translation": "new text"}]})])
    result = translate_pages(store, ["01"], 0, Job("translate"), provider, missing_only=True)
    assert result["failedPageIds"] == []
    saved = {bubble.id: bubble for bubble in store.load_document("01").bubbles}
    assert saved["pending"].translation == "new text"
    for id_, _text, translation, _locked in cases[1:]:
        assert saved[id_].translation == translation
    assert len(provider.calls) == 1
    prompt = provider.calls[0][0][0]["text"].split("Target text regions:\n")[1]
    assert [item["id"] for item in json.loads(prompt)] == ["pending"]
    # A second fill-missing request is a successful no-op, not an LLM call/error.
    result = translate_pages(store, ["01"], 0, Job("translate"), provider, missing_only=True)
    assert result["failedPageIds"] == [] and len(provider.calls) == 1


def test_missing_translation_on_unannotated_page_makes_no_model_call(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    provider = FakeProvider([])
    result = translate_pages(store, ["01"], 0, Job("translate"), provider, missing_only=True)
    assert result["failedPageIds"] == [] and provider.calls == []


def test_incremental_translation_api_and_clear_ocr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(id="pending", box={"x": 1, "y": 2, "w": 20, "h": 30},
                        order=0, text="original", edited=True),
        TranslateBubble(id="existing", box={"x": 25, "y": 2, "w": 20, "h": 30},
                        order=1, text="original", translation="keep", translationLocked=False),
    ]
    store.save_document("01", document)
    provider = FakeProvider([reply({"translations": [{"id": "pending", "translation": "new"}]})])
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    monkeypatch.setattr(main, "_llm_provider", lambda _model_id: provider)
    client = TestClient(main.app)
    response = client.post("/api/translate/run", json={"pageIds": ["01"], "modelId": "fake", "missingOnly": True})
    assert response.status_code == 200
    for _ in range(100):
        job = client.get(f"/api/jobs/{response.json()['id']}").json()
        if job["status"] in {"done", "error", "cancelled"}:
            break
        time.sleep(0.01)
    assert job["status"] == "done", job
    assert job["result"]["failedPageIds"] == []
    saved = store.load_document("01")
    assert [entry.translation for entry in saved.bubbles] == ["new", "keep"]
    before = [entry.model_dump() for entry in saved.bubbles]
    cleared = client.post("/api/translate/pages/01/clear-ocr")
    assert cleared.status_code == 200
    assert cleared.json()["bubbles"] == [{**entry, "text": ""} for entry in before]
    assert client.post("/api/translate/pages/unknown/clear-ocr").status_code == 404


class MutatingProvider:
    model = "fake-model"

    def __init__(self, response: LLMReply, mutate) -> None:
        self.response = response
        self.mutate = mutate

    def respond(
        self,
        content: list[dict],
        schema: dict | None = None,
        on_progress=None,
    ) -> LLMReply:
        self.mutate()
        return self.response


class ConfigurableProvider:
    """Fake provider that carries a model profile like ResponsesProvider."""

    def __init__(self, response: LLMReply, config: LLMConfig) -> None:
        self.response = response
        self.config = config
        self.model = config.model
        self.content: list[dict] = []

    def respond(
        self,
        content: list[dict],
        schema: dict | None = None,
        on_progress=None,
    ) -> LLMReply:
        self.content = content
        return self.response


def test_detection_scales_boxes_and_preserves_manual_annotations(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.summary = "Human summary"
    document.summaryEdited = True
    document.bubbles = [
        TranslateBubble(
            id="manual",
            box={"x": 1, "y": 2, "w": 20, "h": 30},
            order=0,
            text="手書き",
            origin="human",
        ),
        TranslateBubble(
            id="edited-ai",
            box={"x": 30, "y": 2, "w": 20, "h": 30},
            order=1,
            text="edited",
            origin="ai",
            edited=True,
        ),
        TranslateBubble(
            id="replace-ai",
            box={"x": 60, "y": 2, "w": 20, "h": 30},
            order=2,
            text="old",
            origin="ai",
        ),
    ]
    store.save_document("01", document)
    provider = FakeProvider(
        [
            reply(
                {
                    "summary": "generated summary",
                    "bubbles": [
                        {
                            "box": {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.25},
                            "kind": "inside_bubble",
                            "direction": "vertical",
                            "speaker": "Mio",
                            "text": "こんにちは",
                            "order": 0,
                        }
                    ],
                }
            )
        ]
    )

    detect_page(store, store.page("01"), "run-1", provider)

    saved = store.load_document("01")
    assert saved.summary == "Human summary"
    assert {bubble.id for bubble in saved.bubbles} >= {"manual", "edited-ai"}
    assert "replace-ai" not in {bubble.id for bubble in saved.bubbles}
    detected = next(bubble for bubble in saved.bubbles if bubble.text == "こんにちは")
    assert detected.box.model_dump() == {"x": 12, "y": 36, "w": 60, "h": 45}
    assert detected.origin == "ai"
    assert saved.detected
    assert saved.inputTokens == 11
    assert store.load_work_context().inputTokens == 11
    assert list((tmp_path / ".cache" / "llm").glob("01-run-1-detect.json"))
    detection_prompt = provider.calls[0][0][0]["text"]
    assert "tight around the text glyphs only" in detection_prompt
    assert "separate box for each distinct text area" in detection_prompt
    assert "connected speech bubbles touch" in detection_prompt
    assert "Preserve all line breaks exactly as they appear" in detection_prompt
    assert "do not join lines, omit breaks, or reflow the text" in detection_prompt
    assert '"inside_bubble", "outside_bubble"' in json.dumps(provider.calls[0][1]["schema"])
    assert "speaker" not in json.dumps(provider.calls[0][1]["schema"])


def test_detection_uses_configured_image_cap_and_quality(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    Image.new("RGB", (4000, 3000), "white").save(raw / "01.png")
    store = TranslateStore(tmp_path)
    config = LLMConfig(
        endpoint="https://models.example/v1",
        api_key="secret",
        model="fake-model",
        image=ImageInputConfig(max_side=1000, quality=60),
    )
    provider = ConfigurableProvider(reply({"summary": "page", "bubbles": []}), config)

    detect_page(store, store.page("01"), "run-image", provider)

    previews = list((tmp_path / ".cache" / "translate" / "preview").glob("*detect-1000-q60*.jpg"))
    assert len(previews) == 1
    with Image.open(previews[0]) as preview:
        assert preview.size == (1000, 750)
    data_url = provider.content[1]["image_url"]
    assert data_url.startswith("data:image/jpeg;base64,")


def test_detection_accepts_alternate_region_keys_and_box_shapes(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    provider = FakeProvider(
        [
            reply(
                {
                    "summary": "page",
                    "regions": [
                        {
                            "bbox": {"x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4},
                            "location": "outside_bubble",
                            "speaker": "Sign",
                            "text": "出口",
                        }
                    ],
                }
            )
        ]
    )

    detect_page(store, store.page("01"), "run-alias", provider)

    bubble = store.load_document("01").bubbles[0]
    assert bubble.box.model_dump() == {"x": 12, "y": 36, "w": 36, "h": 72}
    assert bubble.kind == "outside_bubble"
    assert bubble.direction == "unknown"
    assert bubble.text == "出口"


def test_json_object_extraction_handles_fences_prose_and_duplicates() -> None:
    from app.translate import _json_object

    assert _json_object('```json\n{"ok": true}\n```') == {"ok": True}
    assert _json_object('Here is the result: {"ok": true} — done') == {"ok": True}
    assert _json_object('{"a": 1}{"a": 2}') == {"a": 2}
    assert _json_object('{"text": "a } brace", "ok": true}') == {"text": "a } brace", "ok": True}
    assert _json_object('thinking\n<result>\n{"ok": true}\n</result>\nmore prose') == {"ok": True}
    assert _json_object("<result>```json\n{\"ok\": true}\n```</result>") == {"ok": True}
    with pytest.raises(ValueError, match="not valid JSON"):
        _json_object("no json here")


def test_response_text_ignores_reasoning_items() -> None:
    from app.llm import _response_text

    raw = {
        "output": [
            {"type": "reasoning", "content": [{"type": "reasoning_text", "text": "thinking"}]},
            {"type": "message", "content": [{"type": "output_text", "text": '{"ok": true}'}]},
        ]
    }
    assert _response_text(raw) == '{"ok": true}'


def test_schema_is_embedded_in_the_prompt() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"output_text": "{}", "usage": {"input_tokens": 1, "output_tokens": 1}},
        )

    provider = ResponsesProvider(
        LLMConfig("https://models.example/v1", "private-key", "test-model"),
        transport=httpx.MockTransport(handler),
    )
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
    provider.respond(
        [{"type": "input_text", "text": "hello"}],
        {"name": "probe", "example": {"ok": True}, "schema": schema},
    )
    prompt = seen[0]["input"][0]["content"][0]["text"]
    assert prompt.startswith("hello")
    assert "<result>" in prompt
    assert "Example:" in prompt
    assert "JSON schema" in prompt
    assert '"ok"' in prompt
    assert seen[0]["text"]["format"]["type"] == "json_schema"

    seen.clear()
    provider.respond([{"type": "input_text", "text": "plain"}])
    assert seen[0]["input"][0]["content"][0]["text"] == "plain"
    assert "text" not in seen[0]


def test_additional_parameters_are_parsed_and_sent_as_is() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"output_text": '{"ok":true}', "usage": {"input_tokens": 1, "output_tokens": 1}},
        )

    config = LLMConfig(
        "https://models.example/v1",
        "private-key",
        "test-model",
        additional={
            "reasoning_effort": "low",
            "temperature": 0.2,
            "model": "must-not-replace",
            "input": "must-not-replace",
            "text": {"verbosity": "low"},
        },
    )
    provider = ResponsesProvider(config, transport=httpx.MockTransport(handler))
    provider.respond(
        [{"type": "input_text", "text": "hello"}],
        {"name": "probe", "schema": {"type": "object"}},
    )

    payload = seen[0]
    assert payload["reasoning_effort"] == "low"
    assert payload["temperature"] == 0.2
    assert payload["model"] == "test-model"
    assert isinstance(payload["input"], list)
    assert payload["text"]["verbosity"] == "low"
    assert payload["text"]["format"]["type"] == "json_schema"
    assert payload["stream"] is True


def test_additional_parameters_can_disable_streaming() -> None:
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"output_text": '{"ok":true}', "usage": {"input_tokens": 1, "output_tokens": 1}},
        )

    provider = ResponsesProvider(
        LLMConfig("https://models.example/v1", "private-key", "test-model", additional={"stream": False}),
        transport=httpx.MockTransport(handler),
    )
    reply = provider.respond([{"type": "input_text", "text": "hello"}])

    assert reply.text == '{"ok":true}'
    assert len(calls) == 1
    assert "stream" not in calls[0]


def test_additional_parameters_must_be_an_object(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.json"
    base = {
        "model": "vision-model",
        "endpoint": "https://models.example/v1",
        "api_key": "hidden",
    }
    config_path.write_text(
        json.dumps({"llm": {"profiles": {"ok": {**base, "additional_parameters": {"reasoning_effort": "low"}}}}}),
        encoding="utf-8",
    )
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)
    assert load_config("ok").additional == {"reasoning_effort": "low"}

    config_path.write_text(
        json.dumps({"llm": {"profiles": {"bad": {**base, "additional_parameters": "nope"}}}}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="additional_parameters"):
        load_config("bad")


def test_web_search_tool_is_sent_and_can_be_disabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.json"
    base = {
        "model": "vision-model",
        "endpoint": "https://models.example/v1",
        "api_key": "hidden",
    }
    config_path.write_text(
        json.dumps(
            {"llm": {"profiles": {
                "searching": {**base, "webSearch": {"tool": {"type": "web_search"}, "maxUses": 3}},
                "plain": base,
                "off": {**base, "webSearch": {"enabled": False}},
            }}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)

    searching = load_config("searching")
    assert searching.web_search is not None
    assert searching.web_search.tool == {"type": "web_search"}
    assert searching.web_search.max_uses == 3
    assert load_config("plain").web_search is None
    assert load_config("off").web_search is None

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"output_text": '{"ok":true}', "usage": {"input_tokens": 1, "output_tokens": 1}},
        )

    provider = ResponsesProvider(searching, transport=httpx.MockTransport(handler))
    provider.respond(
        [{"type": "input_text", "text": "hello"}],
        {"name": "probe", "schema": {"type": "object"}},
    )

    payload = seen[0]
    assert payload["tools"] == [{"type": "web_search", "max_uses": 3}]
    prompt = payload["input"][0]["content"][0]["text"]
    assert "Web search is available" in prompt
    assert "never add links" in prompt
    assert "<result>" in prompt
    assert payload["stream"] is True

    seen.clear()
    ResponsesProvider(load_config("plain"), transport=httpx.MockTransport(handler)).respond(
        [{"type": "input_text", "text": "hello"}]
    )
    assert "tools" not in seen[0]
    assert "Web search is available" not in seen[0]["input"][0]["content"][0]["text"]


def test_web_search_falls_back_when_the_endpoint_rejects_the_tool() -> None:
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        payloads.append(payload)
        if payload.get("tools"):
            return httpx.Response(400, json={"error": "unknown tool type"})
        return httpx.Response(
            200,
            json={"output_text": '{"ok":true}', "usage": {"input_tokens": 2, "output_tokens": 1}},
        )

    provider = ResponsesProvider(
        LLMConfig(
            "https://models.example/v1",
            "private-key",
            "test-model",
            web_search=WebSearchSettings(tool={"type": "web_search"}),
        ),
        transport=httpx.MockTransport(handler),
    )
    reply = provider.respond(
        [{"type": "input_text", "text": "hi"}],
        {"name": "probe", "schema": {"type": "object"}},
    )

    assert reply.text == '{"ok":true}'
    assert len(payloads) == 2
    assert payloads[0]["tools"] == [{"type": "web_search"}]
    assert "tools" not in payloads[1]
    assert "Web search is available" not in payloads[1]["input"][0]["content"][0]["text"]


def test_web_search_citations_are_collected_from_response_items() -> None:
    from app.llm import _citations

    raw = {
        "output": [
            {
                "type": "web_search_call",
                "action": {
                    "type": "search",
                    "sources": [
                        {"url": "https://example.com/a", "title": "A"},
                        {"url": "https://example.com/b"},
                    ],
                },
            },
            {
                "type": "message",
                "content": [
                    {
                        "type": "output_text",
                        "text": "<result>{}</result>",
                        "annotations": [
                            {"type": "url_citation", "url": "https://example.com/a"},
                            {"type": "url_citation", "url": "https://example.com/c"},
                        ],
                    }
                ],
            },
            {"type": "web_search_call", "action": {"sources": [{"url": "ftp://ignored"}]}},
        ]
    }
    assert _citations(raw) == (
        "https://example.com/a",
        "https://example.com/b",
        "https://example.com/c",
    )
    assert _citations({}) == ()


def test_web_search_usage_is_detected_and_remembered() -> None:
    from app.llm import _search_used, _stream_is_control_only

    assert _search_used({"output": [{"type": "web_search_call"}]}) is True
    assert _search_used({"output": [{"type": "message"}]}) is False
    assert _search_used({}) is False

    assert _stream_is_control_only("<|open|>tools<|sep|><|open|>call tool=web_search<|sep|>")
    assert not _stream_is_control_only('<result>{"ok": true}</result>')
    assert not _stream_is_control_only("The answer is 42.")

    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        payloads.append(payload)
        # Accepts the tool but never reports a search call: DeepSeek's behaviour.
        return httpx.Response(
            200,
            json={
                "output_text": "an answer",
                "usage": {"input_tokens": 1, "output_tokens": 1},
                "output": [{"type": "message", "content": [{"type": "output_text", "text": "an answer"}]}],
            },
        )

    provider = ResponsesProvider(
        LLMConfig(
            "https://models.example/v1",
            "private-key",
            "test-model",
            web_search=WebSearchSettings(tool={"type": "web_search"}),
        ),
        transport=httpx.MockTransport(handler),
    )
    first = provider.respond([{"type": "input_text", "text": "one"}])
    assert first.search_used is False
    assert payloads[0]["tools"] == [{"type": "web_search"}]

    # The tool is dropped from later requests, so the extra prompt text is not paid twice.
    second = provider.respond([{"type": "input_text", "text": "two"}])
    assert second.text == "an answer"
    assert "tools" not in payloads[1]
    assert "Web search is available" not in payloads[1]["input"][0]["content"][0]["text"]


def test_web_search_kept_when_the_provider_reports_a_call() -> None:
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "usage": {"input_tokens": 1, "output_tokens": 1},
                "output": [
                    {"type": "web_search_call", "action": {"sources": [{"url": "https://example.com/x"}]}},
                    {"type": "message", "content": [{"type": "output_text", "text": "grounded"}]},
                ],
            },
        )

    provider = ResponsesProvider(
        LLMConfig(
            "https://models.example/v1",
            "private-key",
            "test-model",
            web_search=WebSearchSettings(tool={"type": "web_search"}, max_uses=2),
        ),
        transport=httpx.MockTransport(handler),
    )
    reply = provider.respond([{"type": "input_text", "text": "one"}])
    assert reply.search_used is True
    assert reply.citations == ("https://example.com/x",)

    provider.respond([{"type": "input_text", "text": "two"}])
    assert len(payloads) == 2
    assert payloads[1]["tools"] == [{"type": "web_search", "max_uses": 2}]


def test_web_search_retries_without_the_tool_when_output_is_only_control_tokens() -> None:
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        payloads.append(payload)
        if payload.get("tools"):
            return httpx.Response(
                200,
                json={
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                    "output": [
                        {
                            "type": "message",
                            "content": [
                                {
                                    "type": "output_text",
                                    "text": '<|open|>tools<|sep|><|open|>call tool="web_search"<|sep|>',
                                }
                            ],
                        }
                    ],
                },
            )
        return httpx.Response(
            200,
            json={"output_text": '{"ok":true}', "usage": {"input_tokens": 1, "output_tokens": 1}},
        )

    provider = ResponsesProvider(
        LLMConfig(
            "https://models.example/v1",
            "private-key",
            "test-model",
            web_search=WebSearchSettings(tool={"type": "web_search"}),
        ),
        transport=httpx.MockTransport(handler),
    )
    reply = provider.respond(
        [{"type": "input_text", "text": "hi"}],
        {"name": "probe", "schema": {"type": "object"}},
    )

    assert reply.text == '{"ok":true}'
    assert len(payloads) == 2
    assert "tools" in payloads[0]
    assert "tools" not in payloads[1]


def test_web_search_config_is_validated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.json"
    base = {
        "model": "vision-model",
        "endpoint": "https://models.example/v1",
        "api_key": "hidden",
    }
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)

    config_path.write_text(
        json.dumps({"llm": {"profiles": {"bad": {**base, "webSearch": {"tool": {"type": " "}}}}}}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="webSearch.tool"):
        load_config("bad")

    config_path.write_text(
        json.dumps({"llm": {"profiles": {"bad": {**base, "webSearch": {"maxUses": 0}}}}}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="webSearch.maxUses"):
        load_config("bad")

    config_path.write_text(
        json.dumps({"llm": {"profiles": {"bad": {**base, "webSearch": {"unknown": True}}}}}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="webSearch"):
        load_config("bad")


def test_llm_status_reports_web_search_per_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.json"
    base = {
        "model": "vision-model",
        "endpoint": "https://models.example/v1",
        "api_key": "hidden",
    }
    config_path.write_text(
        json.dumps(
            {"llm": {"profiles": {
                "searching": {**base, "webSearch": {"tool": {"type": "web_search"}}},
                "plain": base,
            }}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)
    from app.main import llm_status

    models = llm_status()["models"]
    assert models[0] == {"id": "searching", "model": "vision-model", "webSearch": True}
    assert models[1]["webSearch"] is False


def test_streaming_reports_progress_and_result_tag() -> None:
    schema = {
        "name": "probe",
        "example": {"ok": True},
        "schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}},
    }
    events = [
        {"type": "response.output_text.delta", "delta": "<result>"},
        {"type": "response.reasoning_text.delta", "delta": "thinking..."},
        {"type": "response.output_text.delta", "delta": '\n{"ok": true}\n</result>'},
        {
            "type": "response.completed",
            "response": {
                "output_text": '<result>\n{"ok": true}\n</result>',
                "usage": {"input_tokens": 5, "output_tokens": 3},
            },
        },
    ]
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events).encode()

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["stream"] is True
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)

    provider = ResponsesProvider(
        LLMConfig("https://models.example/v1", "private-key", "test-model"),
        transport=httpx.MockTransport(handler),
    )
    updates: list[dict] = []
    reply = provider.respond(
        [{"type": "input_text", "text": "hi"}],
        schema,
        on_progress=updates.append,
    )

    assert reply.text == '<result>\n{"ok": true}\n</result>'
    assert reply.input_tokens == 5
    assert reply.output_tokens == 3
    assert any(update["result"] for update in updates)
    assert updates[-1]["tokens"] > 0


def test_streaming_falls_back_when_provider_rejects_it() -> None:
    payloads: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        payloads.append(payload)
        if payload.get("stream"):
            return httpx.Response(400, json={"error": "stream unsupported"})
        return httpx.Response(
            200,
            json={"output_text": '{"ok":true}', "usage": {"input_tokens": 1, "output_tokens": 1}},
        )

    provider = ResponsesProvider(
        LLMConfig("https://models.example/v1", "private-key", "test-model"),
        transport=httpx.MockTransport(handler),
    )
    reply = provider.respond(
        [{"type": "input_text", "text": "hi"}],
        {"name": "probe", "schema": {"type": "object"}},
    )

    assert reply.text == '{"ok":true}'
    assert [bool(payload.get("stream")) for payload in payloads] == [True, False]


def test_job_snapshot_exposes_stream_progress() -> None:
    job = Job("translate-detect")
    job.report_stream({"chars": 40, "tokens": 10, "result": False, "seconds": 1.5})
    assert job.snapshot()["stream"] == {"chars": 40, "tokens": 10, "result": False, "seconds": 1.5}


def test_text_translation_uses_previous_pages_and_respects_locked_translation(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png", "02.png", "03.png"))
    previous = store.load_document("01")
    previous.summary = "The heroine arrived at the station."
    previous.bubbles = [
        TranslateBubble(
            id="previous",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="行こう",
            translation="走吧",
        )
    ]
    store.save_document("01", previous)

    middle = store.load_document("02")
    middle.summary = "She meets Kenta."
    middle.bubbles = [
        TranslateBubble(
            id="middle",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="待って",
            translationLocked=True,
        )
    ]
    store.save_document("02", middle)

    target = store.load_document("03")
    target.bubbles = [
        TranslateBubble(
            id="locked",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="前の翻訳",
            translation="手動訳",
            translationLocked=True,
        ),
        TranslateBubble(
            id="open",
            box={"x": 20, "y": 0, "w": 20, "h": 20},
            order=1,
            text="こんにちは",
            translationLocked=False,
        ),
    ]
    store.save_document("03", target)
    provider = FakeProvider([reply({"translations": [{"id": "open", "translation": "你好"}]})])

    translate_page(store, store.page("03"), 2, "run-2", provider)

    sent = provider.calls[0][0][0]["text"]
    assert "The heroine arrived at the station." in sent
    assert '"pageId": "01"' in sent and '"pageId": "02"' in sent
    assert '"speaker"' not in sent
    assert "你好" not in sent
    saved = store.load_document("03")
    assert next(item for item in saved.bubbles if item.id == "locked").translation == "手動訳"
    assert next(item for item in saved.bubbles if item.id == "open").translation == "你好"
    assert saved.translationModel == "fake-model"
    assert saved.outputTokens == 7
    assert not any(block.get("type") == "input_image" for block in provider.calls[0][0])


def test_prompts_endpoint_returns_built_in_defaults() -> None:
    client = TestClient(main.app)
    response = client.get("/api/translate/prompts")
    assert response.status_code == 200
    assert response.json() == {
        "translation": DEFAULT_TRANSLATE_PROMPT,
        "ocr": DEFAULT_OCR_PROMPT,
    }


def test_custom_ocr_and_translation_prompts_replace_the_instruction(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="bubble",
            box={"x": 10, "y": 20, "w": 40, "h": 30},
            order=0,
            text="こんにちは",
            translationLocked=False,
        )
    ]
    store.save_document("01", document)
    provider = FakeProvider(
        [
            reply({"text": "こんにちは", "direction": "vertical"}),
            reply({"translations": [{"id": "bubble", "translation": "你好"}]}),
        ]
    )

    ocr_pages(
        store,
        ["01"],
        Job("ocr"),
        provider=provider,
        skip_existing=False,
        prompt="CUSTOM OCR",
    )
    assert provider.calls[0][0][0]["text"] == "CUSTOM OCR"

    translate_page(
        store, store.page("01"), 0, "run-custom", provider, prompt="CUSTOM TRANSLATE"
    )
    sent = provider.calls[1][0][0]["text"]
    assert sent.startswith("CUSTOM TRANSLATE\n")
    assert "Work and previous-page context:" in sent
    assert "Target text regions:" in sent


def test_blank_prompts_fall_back_to_the_built_in_instruction(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="bubble",
            box={"x": 10, "y": 20, "w": 40, "h": 30},
            order=0,
            translationLocked=False,
        )
    ]
    store.save_document("01", document)
    provider = FakeProvider(
        [
            reply({"text": "こんにちは", "direction": "vertical"}),
            reply({"translations": [{"id": "bubble", "translation": "你好"}]}),
        ]
    )

    ocr_bubble(store, "01", "bubble", "run-blank", provider, prompt="   ")
    assert provider.calls[0][0][0]["text"] == DEFAULT_OCR_PROMPT

    translate_page(store, store.page("01"), 0, "run-blank", provider, prompt="")
    assert provider.calls[1][0][0]["text"].startswith(DEFAULT_TRANSLATE_PROMPT)


def test_translate_apis_forward_custom_prompts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="bubble",
            box={"x": 10, "y": 20, "w": 40, "h": 30},
            order=0,
            text="こんにちは",
            translationLocked=False,
        )
    ]
    store.save_document("01", document)
    provider = FakeProvider(
        [
            reply({"translations": [{"id": "bubble", "translation": "你好"}]}),
            reply({"text": "こんにちは", "direction": "vertical"}),
            reply({"text": "こんばんは", "direction": "vertical"}),
        ]
    )
    monkeypatch.setitem(main._state, "workspace", Workspace(tmp_path))
    monkeypatch.setattr(main, "_llm_provider", lambda _model_id: provider)
    client = TestClient(main.app)

    response = client.post(
        "/api/translate/run",
        json={"pageIds": ["01"], "modelId": "fake", "prompt": "CUSTOM TRANSLATE"},
    )
    assert response.status_code == 200
    job = wait_for_job(client, response.json()["id"])
    assert job["status"] == "done", job
    assert provider.calls[0][0][0]["text"].startswith("CUSTOM TRANSLATE\n")

    response = client.post(
        "/api/translate/pages/01/ocr",
        json={
            "bubbleId": "bubble",
            "ocrModelId": "llm",
            "modelId": "fake",
            "prompt": "CUSTOM OCR",
        },
    )
    assert response.status_code == 200
    job = wait_for_job(client, response.json()["id"])
    assert job["status"] == "done", job
    assert provider.calls[1][0][0]["text"] == "CUSTOM OCR"

    response = client.post(
        "/api/translate/ocr",
        json={
            "pageIds": ["01"],
            "ocrModelId": "llm",
            "modelId": "fake",
            "skipExisting": False,
            "prompt": "BATCH OCR",
        },
    )
    assert response.status_code == 200
    job = wait_for_job(client, response.json()["id"])
    assert job["status"] == "done", job
    assert provider.calls[2][0][0]["text"] == "BATCH OCR"


def test_translation_rejects_missing_or_unexpected_ids(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="target",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="こんにちは",
            translationLocked=False,
        )
    ]
    store.save_document("01", document)
    provider = FakeProvider([reply({"translations": []})])
    with pytest.raises(ValueError, match="ids mismatch"):
        translate_page(store, store.page("01"), 0, "run-3", provider)


def test_batch_detection_reports_failed_pages_and_can_be_retried(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png", "02.png"))
    provider = FakeProvider(
        [
            reply({"summary": "page one", "bubbles": []}),
            LLMReply("not JSON", 11, 7, {}),
        ]
    )
    job = Job("detect")
    result = detect_pages(store, ["01", "02"], job, provider)
    assert result["failedPageIds"] == ["02"]
    assert job.errors and job.errors[0].startswith("02.png:")
    assert store.load_document("01").detected
    failed_document = store.load_document("02")
    assert failed_document.lastError == "ValueError: model output was not valid JSON"
    assert (failed_document.inputTokens, failed_document.outputTokens) == (11, 7)
    assert (store.load_work_context().inputTokens, store.load_work_context().outputTokens) == (22, 14)


def test_detection_merges_manual_edits_saved_while_model_is_running(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    manual = TranslateBubble(
        id="manual-during-run",
        box={"x": 1, "y": 2, "w": 20, "h": 30},
        order=0,
        text="new human annotation",
        origin="human",
    )

    def save_manual_edit() -> None:
        document = store.load_document("01")
        document.bubbles.append(manual)
        store.save_document("01", document)

    provider = MutatingProvider(reply({"summary": "page", "bubbles": []}), save_manual_edit)
    detect_page(store, store.page("01"), "run-4", provider)
    assert [bubble.id for bubble in store.load_document("01").bubbles] == [manual.id]


def test_cancelled_detection_returns_pages_completed_before_cancellation(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png", "02.png"))
    job = Job("detect")
    provider = MutatingProvider(
        reply({"summary": "page", "bubbles": []}),
        lambda: setattr(job, "cancel_requested", True),
    )
    result = detect_pages(store, ["01", "02"], job, provider)
    assert result["pages"] == ["01"]
    assert result["failedPageIds"] == []
    assert "cancelled" in job.message


def test_translation_does_not_overwrite_edit_made_during_model_call(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="target",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="こんにちは",
            translationLocked=False,
        )
    ]
    store.save_document("01", document)

    def save_manual_translation() -> None:
        latest = store.load_document("01")
        latest.bubbles[0].translation = "手動訳"
        latest.bubbles[0].translationLocked = True
        store.save_document("01", latest)

    provider = MutatingProvider(
        reply({"translations": [{"id": "target", "translation": "你好"}]}),
        save_manual_translation,
    )
    with pytest.raises(ValueError, match="changed while translation was running"):
        translate_page(store, store.page("01"), 0, "run-5", provider)
    saved = store.load_document("01").bubbles[0]
    assert saved.translation == "手動訳"
    assert saved.translationLocked


def test_manual_translation_is_not_marked_as_prompt_stale(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="manual",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="こんにちは",
            translation="你好",
            origin="human",
        )
    ]
    store.save_document("01", document)
    assert not store.info().pages[0].staleTranslation


def test_translation_does_not_clear_stale_source_marker(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="target",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="こんにちは",
            translationLocked=False,
        )
    ]
    store.save_document("01", document)
    write_page(store.page("01").path, "black")
    provider = FakeProvider([reply({"translations": [{"id": "target", "translation": "你好"}]})])

    translate_page(store, store.page("01"), 0, "run-6", provider)

    assert store.info().pages[0].staleSource


def test_reread_bubble_updates_source_text_without_touching_translation(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="bubble",
            box={"x": 10, "y": 20, "w": 40, "h": 30},
            order=0,
            text="old",
            translation="locked translation",
            translationLocked=True,
        )
    ]
    store.save_document("01", document)
    provider = FakeProvider(
        [
            reply(
                {
                    "text": "新しい文",
                    "direction": "vertical",
                    "speaker": "Mio",
                }
            )
        ]
    )

    ocr_bubble(store, "01", "bubble", "ocr-run", provider)
    saved = store.load_document("01")
    bubble = saved.bubbles[0]
    assert bubble.text == "新しい文"
    assert bubble.kind == "inside_bubble"
    assert bubble.translation == "locked translation"
    assert bubble.translationLocked
    assert saved.ocrModel == "fake-model"
    assert saved.ocrPromptVersion == "ocr.4"
    assert list((tmp_path / ".cache" / "llm").glob("01-ocr-run-ocr.json"))
    assert "speaker" not in json.dumps(provider.calls[0][1]["schema"])
    ocr_prompt = provider.calls[0][0][0]["text"]
    assert "preserve all line breaks exactly as shown" in ocr_prompt
    assert "do not join lines with spaces" in ocr_prompt


def test_reread_does_not_overwrite_manual_edit_made_during_model_call(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.bubbles = [
        TranslateBubble(
            id="bubble",
            box={"x": 10, "y": 20, "w": 40, "h": 30},
            order=0,
            text="old",
            translation="manual translation",
        )
    ]
    store.save_document("01", document)

    def save_manual_source_edit() -> None:
        latest = store.load_document("01")
        latest.bubbles[0].text = "human correction"
        latest.bubbles[0].origin = "human"
        latest.bubbles[0].edited = True
        store.save_document("01", latest)

    provider = MutatingProvider(
        reply({"text": "model text", "direction": "vertical", "speaker": ""}),
        save_manual_source_edit,
    )
    with pytest.raises(ValueError, match="changed while OCR was running"):
        ocr_bubble(store, "01", "bubble", "ocr-run-2", provider)
    saved = store.load_document("01").bubbles[0]
    assert saved.text == "human correction"
    assert saved.translation == "manual translation"


def test_detect_all_skips_pages_that_already_have_annotations(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png", "02.png", "03.png"))
    annotated = store.load_document("01")
    annotated.bubbles = [
        TranslateBubble(
            id="manual",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="手書き",
            origin="human",
        )
    ]
    store.save_document("01", annotated)
    summarized = store.load_document("02")
    summarized.summary = "already described"
    store.save_document("02", summarized)

    provider = FakeProvider([reply({"summary": "page three", "bubbles": []})])
    job = Job("detect")

    result = detect_pages(store, ["01", "02", "03"], job, provider, skip_annotated=True)

    assert result["pages"] == ["03"]
    assert result["skippedPageIds"] == ["01", "02"]
    assert len(provider.calls) == 1
    assert store.load_document("03").detected
    assert "skipped 2 page(s)" in job.message
    assert store.load_document("01").bubbles[0].id == "manual"


def test_translate_all_skips_pages_that_already_have_any_translation(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png", "02.png", "03.png"))
    translated = store.load_document("01")
    translated.bubbles = [
        TranslateBubble(
            id="done",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="一",
            translation="一譯",
            origin="human",
        )
    ]
    store.save_document("01", translated)

    partial = store.load_document("02")
    partial.bubbles = [
        TranslateBubble(
            id="translated",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="一",
            translation="一譯",
            origin="human",
        ),
        TranslateBubble(
            id="untranslated",
            box={"x": 20, "y": 0, "w": 20, "h": 20},
            order=1,
            text="二",
            translationLocked=False,
        ),
    ]
    store.save_document("02", partial)

    pending = store.load_document("03")
    pending.bubbles = [
        TranslateBubble(
            id="open",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="こんにちは",
            translationLocked=False,
        )
    ]
    store.save_document("03", pending)

    provider = FakeProvider([reply({"translations": [{"id": "open", "translation": "你好"}]})])
    job = Job("translate")

    result = translate_pages(
        store,
        ["01", "02", "03"],
        0,
        job,
        provider,
        skip_translated=True,
    )

    assert result["pages"] == ["03"]
    assert result["skippedPageIds"] == ["01", "02"]
    assert len(provider.calls) == 1
    assert store.load_document("03").bubbles[0].translation == "你好"
    assert store.load_document("02").bubbles[1].translation == ""
    assert "skipped 2 page(s)" in job.message


def test_clear_detection_removes_ai_regions_and_unedited_summary(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png", "02.png"))
    document = store.load_document("01")
    document.detected = True
    document.detectionModel = "fake-model"
    document.detectionPromptVersion = DETECT_PROMPT_VERSION
    document.summary = "AI generated summary"
    document.bubbles = [
        TranslateBubble(
            id="manual",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="手書き",
            translation="手動訳",
            origin="human",
        ),
        TranslateBubble(
            id="ai",
            box={"x": 20, "y": 0, "w": 20, "h": 20},
            order=1,
            text="モデル",
            origin="ai",
        ),
        TranslateBubble(
            id="edited",
            box={"x": 40, "y": 0, "w": 20, "h": 20},
            order=2,
            text="修正済み",
            origin="ai",
            edited=True,
        ),
    ]
    store.save_document("01", document)

    cleared = clear_detection(store, "01")

    assert [bubble.id for bubble in cleared.bubbles] == ["manual", "edited"]
    assert cleared.bubbles[0].translation == "手動訳"
    assert not cleared.detected
    assert cleared.detectionModel is None
    assert cleared.detectionPromptVersion is None
    assert cleared.summary == ""
    assert [bubble.id for bubble in store.load_document("01").bubbles] == ["manual", "edited"]

    edited_summary = store.load_document("02")
    edited_summary.summary = "Human summary"
    edited_summary.summaryEdited = True
    store.save_document("02", edited_summary)

    assert clear_detection(store, "02").summary == "Human summary"


def test_clear_translation_empties_text_and_unlocks_regions(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.translationModel = "fake-model"
    document.translationPromptVersion = TRANSLATE_PROMPT_VERSION
    document.bubbles = [
        TranslateBubble(
            id="first",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            text="一",
            translation="一譯",
            translationLocked=True,
        ),
        TranslateBubble(
            id="second",
            box={"x": 20, "y": 0, "w": 20, "h": 20},
            order=1,
            text="二",
            translation="二譯",
            translationLocked=False,
        ),
    ]
    store.save_document("01", document)

    cleared = clear_translation(store, "01")

    assert [bubble.translation for bubble in cleared.bubbles] == ["", ""]
    assert not any(bubble.translationLocked for bubble in cleared.bubbles)
    assert cleared.translationModel is None
    assert cleared.translationPromptVersion is None
    saved = store.load_document("01")
    assert [bubble.text for bubble in saved.bubbles] == ["一", "二"]


def test_llm_status_rereads_config_json_on_every_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.json"
    base = {
        "model": "vision-model",
        "endpoint": "https://models.example/v1",
        "api_key": "hidden",
    }
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)
    from app.main import llm_status

    config_path.write_text(json.dumps({"llm": {"profiles": {"first": base}}}), encoding="utf-8")
    assert [model["id"] for model in llm_status()["models"]] == ["first"]

    config_path.write_text(
        json.dumps({"llm": {"profiles": {"first": base, "second": {**base, "model": "another-model"}}}}),
        encoding="utf-8",
    )
    status = llm_status()
    assert [model["id"] for model in status["models"]] == ["first", "second"]
    assert status["models"][1]["model"] == "another-model"


def test_image_input_settings_are_optional_and_validated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.json"
    base = {
        "model": "vision-model",
        "endpoint": "https://models.example/v1",
        "api_key": "hidden",
    }
    config_path.write_text(
        json.dumps(
            {"llm": {"profiles": {
                "capped": {**base, "image": {"maxSide": 1536, "quality": 70}},
                "default": base,
            }}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)

    assert load_config("capped").image == ImageInputConfig(max_side=1536, quality=70)
    assert load_config("default").image == ImageInputConfig()

    config_path.write_text(json.dumps({"llm": {
        "image": {"maxSide": 1600, "quality": 75}, "profiles": {"default": base},
    }}), encoding="utf-8")
    assert load_config("default").image == ImageInputConfig(max_side=1600, quality=75)

    config_path.write_text(json.dumps({"llm": {"profiles": {"bad": {**base, "image": {"quality": 10}}}}}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="image.quality"):
        load_config("bad")

    config_path.write_text(json.dumps({"llm": {"profiles": {"bad": {**base, "image": {"maxSide": 64}}}}}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="image.maxSide"):
        load_config("bad")


def test_page_info_reports_stale_prompt_versions(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    document = store.load_document("01")
    document.detected = True
    document.translationModel = "legacy-model"
    document.detectionPromptVersion = "old-detect"
    document.translationPromptVersion = "old-translate"
    document.bubbles = [
        TranslateBubble(
            id="bubble",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            translation="translated",
        )
    ]
    store.save_document("01", document)
    page_info = store.info().pages[0]
    assert DETECT_PROMPT_VERSION != document.detectionPromptVersion
    assert TRANSLATE_PROMPT_VERSION != document.translationPromptVersion
    assert page_info.staleDetection
    assert page_info.staleTranslation


def test_model_catalog_and_status_never_return_api_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {"llm": {"profiles": {
                "first": {
                    "model": "test-model",
                    "endpoint": "https://models.example/v1",
                    "api_key": "do-not-return-this",
                },
                "second": {
                    "model": "another-model",
                    "endpoint": "https://models.example/v1",
                    "api_key": "also-secret",
                },
            }}}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("app.config.CONFIG_PATH", config_path)
    from app.main import llm_status

    status = llm_status()
    assert status == {
        "configured": True,
        "models": [
            {"id": "first", "model": "test-model", "webSearch": False},
            {"id": "second", "model": "another-model", "webSearch": False},
        ],
        "defaultModelId": "first",
    }
    assert "do-not-return-this" not in repr(status)
    assert "also-secret" not in repr(status)
    assert [option.id for option in available_models()] == ["first", "second"]
    assert load_config("second").model == "another-model"
    with pytest.raises(RuntimeError, match="not defined"):
        load_config("missing")


def test_responses_provider_retries_and_never_exposes_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.llm.time.sleep", lambda _: None)
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path == "/v1/responses"
        assert request.headers["Authorization"] == "Bearer private-key"
        if calls == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            json={
                "output_text": "OK",
                "usage": {"input_tokens": 2, "output_tokens": 1},
            },
        )

    provider = ResponsesProvider(
        LLMConfig("https://models.example/v1", "private-key", "test-model"),
        transport=httpx.MockTransport(handler),
    )
    result = provider.respond([{"type": "input_text", "text": "test"}])
    assert result.text == "OK"
    assert result.input_tokens == 2
    assert result.output_tokens == 1
    assert calls == 2

    failing = ResponsesProvider(
        LLMConfig("https://models.example/v1", "private-key", "test-model"),
        transport=httpx.MockTransport(lambda _: httpx.Response(401)),
    )
    with pytest.raises(RuntimeError) as error:
        failing.respond([{"type": "input_text", "text": "test"}])
    assert "private-key" not in str(error.value)


def test_job_cancellation_signal_is_explicit() -> None:
    job = Job("translate")
    job.cancel_requested = True
    with pytest.raises(JobCancelled):
        job.check_cancelled()
