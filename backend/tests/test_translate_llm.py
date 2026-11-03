from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.jobs import Job, JobCancelled
from app.llm import FakeProvider, LLMConfig, LLMReply, ResponsesProvider, available_models, load_config
from app.models import DETECT_PROMPT_VERSION, TRANSLATE_PROMPT_VERSION, TranslateBubble
from app.translate import detect_page, detect_pages, ocr_bubble, translate_page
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


class MutatingProvider:
    model = "fake-model"

    def __init__(self, response: LLMReply, mutate) -> None:
        self.response = response
        self.mutate = mutate

    def respond(self, content: list[dict], schema: dict | None = None) -> LLMReply:
        self.mutate()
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


def test_text_translation_uses_previous_pages_and_respects_locked_translation(tmp_path: Path) -> None:
    store = make_store(tmp_path, ("01.png", "02.png", "03.png"))
    previous = store.load_document("01")
    previous.summary = "The heroine arrived at the station."
    previous.bubbles = [
        TranslateBubble(
            id="previous",
            box={"x": 0, "y": 0, "w": 20, "h": 20},
            order=0,
            speaker="Mio",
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
    assert "你好" not in sent
    saved = store.load_document("03")
    assert next(item for item in saved.bubbles if item.id == "locked").translation == "手動訳"
    assert next(item for item in saved.bubbles if item.id == "open").translation == "你好"
    assert saved.translationModel == "fake-model"
    assert saved.outputTokens == 7
    assert not any(block.get("type") == "input_image" for block in provider.calls[0][0])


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
    assert saved.ocrPromptVersion == "ocr.3"
    assert list((tmp_path / ".cache" / "llm").glob("01-ocr-run-ocr.json"))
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
    config_path = tmp_path / "models.json"
    config_path.write_text(
        json.dumps(
            {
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
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("app.llm.MODELS_PATH", config_path)
    from app.main import llm_status

    status = llm_status()
    assert status == {
        "configured": True,
        "models": [
            {"id": "first", "model": "test-model"},
            {"id": "second", "model": "another-model"},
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
