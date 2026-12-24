# AGENTS.md

What a coding agent needs in this repo. How the app works for humans is [README.md](README.md). Do not copy that guide into here.

When you finish meaningful work:

- `pytest -q` in `backend/` and `npm run build` in `frontend/` pass, or say why not
- [TODO](#todo) matches what is still open, including anything you deliberately left
- the **Last updated** line is today's date plus one short clause

Do not append a validation write-up.

Last updated: 2026-12-22 (added standalone color histogram matching)

## What this is

Local manga translation tools. A browser UI on `127.0.0.1:8030` calls a Python service that owns the pixels and the disk. Pages: `/align`, `/translate`, `/embed3`, `/organize`, `/upload`. `/` is the index. The UI does not show step numbers. `/clean` is out of scope.

## Commands

```powershell
.\run.ps1 install | build | run | buildrun | dev | download_models | ps-plugin
cd backend; ..\.venv\Scripts\python.exe -m pytest -q
cd backend; ..\.venv\Scripts\python.exe -m app.config
cd frontend; npm run build
cd ps-plugin; node --test "test/*.test.js"
```

Python is the repo-root `.venv`. `run` serves `frontend/dist` and builds it only when missing. `buildrun` always rebuilds first. `dev --port` is Vite; `dev --api-port` is the API. `ps-plugin` reuses a running backend, otherwise starts the patch API. It does not serve the UI.

## Layout

- `backend/app/main.py` routes and the SPA fallback. `models.py` is the contract; mirror it in `frontend/src/api.ts`.
- `config.py` loads private root `config.json`. `llm.py` calls Responses API profiles.
- `geometry.py` / `detect.py` / `imaging.py` / `workspace.py`: Align & Crop.
- `translate.py`, `translate_store.py`, `vision/`: Step 4. Heavy imports stay inside `vision/registry.py` `_ensure()`.
- `embed3/`: Step 5b. `inpaint/`: LaMa, AOT, RORem, FLUX.2, FLUX.3, shared by the API, Embed and `patch_api.py`.
- `organize.py`, `upload/`, `jobs.py`, `overview.py`.
- `frontend/src/pages/` one page per tool. `store.ts` is the workspace store.
- `ps-plugin/`: UXP panel. It does not run models.

On disk: `scan/` (never modified), `cut/` + `cut/project.json`, `raw/` (images; the only write is `labelplus.txt`), `translate/*.json`, `embed-v3/`, `final/original|transparency|compressed|censored|merged/`, `<workspace>/.cache/`. Fonts: repo `.fonts/`. Font cache and upload cookies: repo `.state/`, never inside the workspace. Weights: `.models/`.

## Conventions

**Align.** `PageTransform.angle` is the correction passed to `cv2.getRotationMatrix2D` (positive is counter-clockwise), not the measured tilt. Konva uses `rotation={-angle}`. Crop rects live in `rotated_size` / `rotatedSize()`, which must match. Left-drag inside the crop moves it; left-drag outside, middle-drag and Space pan; Shift+left-drag is the reference line. Pan and move start only when the Konva target is the Stage, so crop handles still resize.

**Images.** Never send a full-resolution scan to the browser (320 / 1600 / 3200 previews). Routes send a one-year cache header, so every page image URL needs `sourceVersion` (`mtime_ns-size`). Builders live in `api.ts`.

**Config.** One private `config.json`. Unknown fields and bad values raise a redacted `ConfigError`. Do not log endpoints or keys. No `.env` and no ComfyUI fallback. Relative paths resolve against the config file.

**Translate.** Reads only `<workspace>/raw/` (409 if empty). Detect, OCR and translate are separate, for one page or all pages. Rewrite confirms; fill-empty does not. `origin == "human"` / edited text and locked translations survive. An optional `prompt` replaces only the instruction; the backend still appends the crop, schema, work context and regions. Defaults live in `translate.py` and `GET /api/translate/prompts`.

Koharu returns boxes and masks, not text. Kind comes from bubble-mask coverage. Reading order is `vision/reading_order.py`. There is no generated page summary. Union masks are 1-bit PNGs at detector resolution (`translate/masks/`), not glyph cutouts. Per-instance masks hang off `TranslateBubble.detection`. Clearing detection deletes them. Mask URLs need `?v=<sourceVersion>`.

LLM output is parsed from the last `<result>` block, not from provider-side JSON schema. `additional_parameters` are copied into the request; `model` and `input` stay app-owned. Web search is off unless the profile sets it. `search_used` means a real `web_search_call`. A 400/422, or a reply that never calls the tool, latches `_search_ignored` and later requests omit the tool. Citations stay out of the translation. Reload the page document before merging so edits made during the call are kept.

**No silent overwrite.** Align export, LabelPlus and Embed export return 409 when the target exists unless `overwrite` is set. The UI confirms first.

**Embed v3.** Selection first: background, one raster log, separate text layers. Fills and erase strokes are ops with immutable assets under `embed-v3/masks/` and `patches/`. Replay, undo and export must not run inference. `embed3/generate.py` holds the single accelerator lock. Export forces raster opacity to 1 and bakes accepted visible text only (`accepted` defaults to false). Editor previews show every layer. Rotation is around the top centre (`_rotate_about_top_centre`), not Pillow's centre pivot. Border rings are document pixels. Smart import inherits font and line height only; inside-balloon size comes from ink bands divided by `INK_TO_EM` (0.88), then snaps down to a multiple of 6. Suggested colour cleanup fills the eroded balloon interior, not the short text mask. Numeric fields commit on Enter or blur, never on each keystroke.

**Organize.** Grayscale check defaults to 98%. Transparency writes PNG (`LA` or `RGBA`). JPG may step quality down to a size cap; PNG is encoded once. Do not widen an `LA` page to `RGBA`. Do not infer grayscale from RGB pixels. Merge keeps spreads, refuses when the pages already fit, and puts a short batch's extra page at the end of the run.

**Upload.** Credentials in `.state/upload/<platform>.json`. Status returns cookie names only. Bilibili treats `-101`, `-111`, `-352` and HTTP 412 as fatal. Xiaohongshu and E-Hentai never click publish. Censored names (`32c`, `01ac`) are hidden; spreads (`02-04`) stay.

**Inpaint.** Call `inpaint.remove_mask`. Do not reimplement it in the plugin or Embed. LaMa/AOT are Torch. RORem is a one-shot `sd-cli`. FLUX.2/3 use the resident `sd-server` shared via `.models/inpaint/sd-cpp/server.json`. Loading another model there would evict FLUX, so the small models must not use that server. `POST /api/inpaint/unload` with no model stops it. Status must not load a model. FLUX.3 stays on the leejet Q4_K GGUF; sd.cpp cannot read the ComfyUI INT8 ConvRot single file.

**Photoshop.** Protocol 4, `engine: local-inpaint`. The panel plans, sends raw pixels, and pastes through the selection alpha. FLUX.3 also receives the unfeathered shape; other models infer a rectangle. New layer is `Inpaint patch N`, placed above the starting layer, and other layers' visibility is restored inside the same modal. Installer writes BOM-free UTF-8 and keeps `%APPDATA%\Adobe\UXP\PluginsInfo\v1\PS.json` as a directory. In `main.js`: no `<dialog>.showModal()`, no timer polling host DOM, no file I/O inside `executeAsModal`.

**UI.** Loopback only. Dark theme is default; chrome uses `--color-ink-*` (`ink-950` is the page background in light mode). Konva strokes that must stay 1 px use `strokeScaleEnabled: false`. The transformer border width is a plain `1`.

## TODO

- Color matcher: no ICC color conversion or cross-channel transform; histogram scores do not account for final RGB gamut clipping.
- Step 4: PaddleOCR-VL and Hayai OCR are not wired. No manual "apply reading order", no unload-models action, no OCR of a hand-drawn selection. Web search is still per page, citations are not shown, and DeepSeek has no external search fallback.
- Step 5b: no resumable import review, no glyph-level masks, no shared-balloon joint fit. Editor model fills have no prompt field and no result cache. Erase only restores the source. PSD text export would be a new tool.
- Step 6: no per-platform presets, output thumbnails, or a merge dry run.
- Step 7: no retry-failed-only, no drag reorder, no cover upload. E-Hentai still needs a real multi-batch append. Xiaohongshu still needs a real-account pass. Bilibili has no browser fallback when risk control blocks cookies.
- Photoshop: live check of shaped paste and CMYK; no batch mode; no before/after preview.
- Inpaint: RORem is still one CLI per tile. FLUX.3 Q4_K still needs a real-page quality pass. No idle timeout on the resident server, on purpose.
- Align: no 4-point perspective, no undo, no export at a lower DPI than the scan. No reviewed-page filter.

## Ideas

Plain folders stay the archive (CBZ/PDF later). A glossary shared across a series. Optional price estimates next to token totals. A desktop shell only if localhost stops being enough.
