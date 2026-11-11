"""Local bubble-crop OCR models: Baberu OCR (ONNX) and manga-ocr (Torch)."""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image

from .base import VisionUnavailable
from .config import model_dir

BABERU_REPO = "genshiai-daichi/baberu-ocr"
BABERU_FILES = (
    "onnx/vision_fp16.onnx",
    "onnx/decoder_prefill_int8.onnx",
    "onnx/decoder_step_int8.onnx",
    "tokenizer/vocab.json",
)
MANGA_REPO = "mayocream/manga-ocr"
MANGA_MAX_TOKENS = 300


def infer_direction(width: int, height: int) -> str:
    """Guess the text flow from the crop's shape (no OCR model reports it)."""
    if height >= width * 1.2:
        return "vertical"
    if width >= height * 1.2:
        return "horizontal"
    return "unknown"


class BaberuRecognizer:
    """Baberu OCR: a 115M character-level manga reader, ONNX only."""

    id = "baberu-ocr"

    _MEAN = np.array([0.485, 0.456, 0.406], np.float32)
    _STD = np.array([0.229, 0.224, 0.225], np.float32)
    _PAST = [f"past_k{index}" for index in range(6)] + [f"past_v{index}" for index in range(6)]

    def __init__(self) -> None:
        self._sessions = None
        self._vocab = None
        self._lock = threading.Lock()

    @property
    def root(self) -> Path:
        return model_dir() / BABERU_REPO

    def read(self, image: Image.Image) -> str:
        vision_session, prefill, step, vocab = self._ensure()
        pixels = self._preprocess(image)
        embeds = vision_session.run(["vision_embeds"], {"pixel_values": pixels})[0]
        output = prefill.run(None, {"vision_embeds": embeds, "input_ids": np.array([[vocab.bos]], np.int64)})
        logits, present = output[0][0, -1].astype(np.float64), output[1:]
        sequence, tokens, position = [vocab.bos], [], int(embeds.shape[1]) + 1
        for _ in range(256):
            self._penalise_repeats(logits, sequence)
            self._cap_runs(logits, tokens, vocab)
            next_id = int(np.argmax(logits))
            if next_id == vocab.eos:
                break
            tokens.append(next_id)
            sequence.append(next_id)
            feed = {
                "input_ids": np.array([[next_id]], np.int64),
                "position_ids": np.array([[position]], np.int64),
            }
            feed.update(dict(zip(self._PAST, present)))
            output = step.run(None, feed)
            logits, present = output[0][0, -1].astype(np.float64), output[1:]
            position += 1
        return _clean(vocab.decode(tokens))

    def _ensure(self):
        with self._lock:
            if self._sessions is not None:
                return self._sessions
            try:
                import onnxruntime as ort
            except Exception as exc:  # noqa: BLE001 - optional dependency
                raise VisionUnavailable("onnxruntime must be installed for Baberu OCR") from exc
            root = self.download_weights()
            options = ort.SessionOptions()
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            # CPU is ~0.8 s per crop for this 115M model and avoids the cuDNN/cuBLAS
            # download onnxruntime-gpu needs for a CUDA session.
            providers = ["CPUExecutionProvider"]
            sessions = tuple(
                _session(ort, path, options, providers)
                for path in (
                    root / "onnx" / "vision_fp16.onnx",
                    root / "onnx" / "decoder_prefill_int8.onnx",
                    root / "onnx" / "decoder_step_int8.onnx",
                )
            )
            vocab = _BaberuVocab(root / "tokenizer" / "vocab.json")
            self._sessions = sessions + (vocab,)
            self._vocab = vocab
            return self._sessions

    def download_weights(self) -> Path:
        root = self.root
        if all((root / name).is_file() for name in BABERU_FILES):
            return root
        try:
            from huggingface_hub import snapshot_download
        except Exception as exc:  # noqa: BLE001 - optional dependency
            raise VisionUnavailable("huggingface_hub is not installed") from exc
        try:
            snapshot_download(
                repo_id=BABERU_REPO,
                local_dir=str(root),
                allow_patterns=list(BABERU_FILES),
            )
        except Exception as exc:  # noqa: BLE001 - network/auth failures are runtime errors
            raise VisionUnavailable(f"could not download {BABERU_REPO}: {exc}") from exc
        return root

    def _preprocess(self, image: Image.Image) -> np.ndarray:
        resized = image.convert("RGB").resize((224, 224), Image.Resampling.BICUBIC)
        array = (np.asarray(resized, np.float32) / 255.0 - self._MEAN) / self._STD
        return array.transpose(2, 0, 1)[None]

    def _penalise_repeats(self, logits: np.ndarray, sequence: list[int], penalty: float = 1.2) -> None:
        for token in set(sequence):
            score = logits[token]
            logits[token] = score * penalty if score < 0 else score / penalty

    @staticmethod
    def _cap_runs(logits: np.ndarray, tokens: list[int], vocab: "_BaberuVocab") -> None:
        """Published decode guard: stop a character (or symbol) repeating forever."""
        if not tokens:
            return
        last = tokens[-1]
        cap = 12 if last in vocab.content_ids else 16 if last > 3 else 0
        if not cap:
            return
        run = 0
        for token in reversed(tokens):
            if token != last:
                break
            run += 1
        if run >= cap:
            logits[last] = -np.inf


class MangaRecognizer:
    """manga-ocr (ViT encoder + Japanese BERT decoder) via transformers."""

    id = "manga-ocr"

    def __init__(self) -> None:
        self._parts = None
        self._lock = threading.Lock()

    def read(self, image: Image.Image) -> str:
        processor, tokenizer, model, torch = self._ensure()
        pixels = processor(image.convert("L").convert("RGB"), return_tensors="pt").pixel_values
        with torch.inference_mode():
            generated = model.generate(pixels.to(model.device), max_length=MANGA_MAX_TOKENS)[0].cpu()
        text = tokenizer.decode(generated, skip_special_tokens=True)
        return _clean(_post_process_manga(text))

    def _ensure(self):
        with self._lock:
            if self._parts is not None:
                return self._parts
            try:
                import torch
                from transformers import AutoTokenizer, ViTImageProcessor, VisionEncoderDecoderModel
            except Exception as exc:  # noqa: BLE001 - optional dependencies
                raise VisionUnavailable(
                    "torch and transformers must be installed for manga-ocr"
                ) from exc
            cache = str(model_dir() / "hf")
            try:
                processor = ViTImageProcessor.from_pretrained(MANGA_REPO, cache_dir=cache)
                try:
                    tokenizer = AutoTokenizer.from_pretrained(
                        MANGA_REPO, cache_dir=cache, tokenizer_type="bert-japanese"
                    )
                except TypeError:
                    # transformers < 5.13 has no tokenizer_type override.
                    tokenizer = AutoTokenizer.from_pretrained(MANGA_REPO, cache_dir=cache)
                model = VisionEncoderDecoderModel.from_pretrained(MANGA_REPO, cache_dir=cache)
            except Exception as exc:  # noqa: BLE001 - network/auth failures are runtime errors
                raise VisionUnavailable(f"could not load {MANGA_REPO}: {exc}") from exc
            model.eval()
            model.to(torch.device(device()))
            self._parts = (processor, tokenizer, model, torch)
            return self._parts


class _BaberuVocab:
    """Character-level vocab: ids 0-3 are pad/bos/eos/unk, then the charset."""

    def __init__(self, path: Path) -> None:
        charset = json.loads(path.read_text(encoding="utf-8"))
        self.id2ch = {0: "", 1: "", 2: "", 3: ""}
        for index, char in enumerate(charset):
            self.id2ch[index + 4] = char
        self.bos, self.eos = 1, 2
        self.content_ids = {
            index + 4
            for index, char in enumerate(charset)
            if len(char) == 1 and char not in "ーｰ〜~" and unicodedata.category(char)[0] in "LN"
        }

    def decode(self, token_ids: list[int]) -> str:
        return "".join(self.id2ch.get(token, "") for token in token_ids if token >= 4)


def _session(ort, path: Path, options, providers):
    try:
        return ort.InferenceSession(str(path), options, providers=providers)
    except Exception:  # noqa: BLE001 - CUDA/op support failures must degrade to CPU
        return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def _post_process_manga(text: str) -> str:
    text = "".join(text.split())
    text = text.replace("…", "...")
    text = re.sub(r"[・.]{2,}", lambda match: (match.end() - match.start()) * ".", text)
    try:
        import jaconv

        text = jaconv.h2z(text, ascii=True, digit=True)
    except Exception:  # noqa: BLE001 - optional: only widens half-width glyphs
        pass
    return text


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u200b", "")
    lines = [line.strip() for line in text.split("\n")]
    cleaned: list[str] = []
    for line in lines:
        if not line and (not cleaned or not cleaned[-1]):
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip()
