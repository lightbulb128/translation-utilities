# Manga Translation Utilities

Local web app for the non-scanning half of a manga translation workflow. The browser talks to a Python service on `127.0.0.1`. Saving writes straight to the workspace on disk.

Conventions and open work for coding agents: [AGENTS.md](AGENTS.md).

## Pipeline

Each tool is its own page. They share one workspace folder and do not link to each other. `/` lists them and picks the folder. The open page is kept in `?page=<id>`.

| Step | Page | Reads | Writes |
| --- | --- | --- | --- |
| Align & Crop | `/align` | `scan/` | `cut/` |
| Clean | n/a | n/a | out of scope; use a Photoshop batch |
| Translate | `/translate` | `raw/` | `translate/*.json` |
| Embed v3 | `/embed3` | `raw/` + `translate/` | `embed-v3/*.png` |
| Organize | `/organize` | `final/original/` | `final/transparency/`, `compressed/`, `censored/`, `merged/` |
| Upload | `/upload` | any `final/*/` | Bilibili URLs, or a browser handoff |

Put cleaned pages in `raw/` yourself. Translate and Embed never fall back to `scan/` or `cut/`.

## Requirements

- Windows, Python 3.11+ (`.venv` is created by install)
- Node.js 20+ to build the UI
- Chrome or Edge for the Xiaohongshu and E-Hentai handoffs

## Run

```powershell
.\run.ps1 install          # .venv, PyTorch (CUDA 12.8 if the driver allows, else CPU), backend, frontend
.\run.ps1 download_models  # optional; vision/OCR plus five inpainting models
.\run.ps1 build            # frontend\dist
.\run.ps1 run              # http://127.0.0.1:8030
.\run.ps1 buildrun         # rebuild, then serve
.\run.ps1 dev              # Vite on 5173, API on server.port
.\run.ps1 ps-plugin        # Photoshop sidecar; reuses the main backend when it is already up
```

`--port` / `-Port` changes the listen port. `dev --api-port` changes the API. Servers bind only to loopback. `run` rebuilds the UI only when `frontend\dist` is missing. `build` needs Node, not the virtualenv.

The index remembers the last workspace in `.state/workspace.json`. **Clear cache** there deletes that workspace's previews, renders and raw LLM archives. Saved documents, masks, patches, fonts, models and logins stay.

## Configuration

Copy [config.example.json](config.example.json) to a private, gitignored `config.json`. A missing file uses defaults. Check it without printing secrets:

```powershell
cd backend; ..\.venv\Scripts\python.exe -m app.config
```

| Field | Default | Role |
| --- | --- | --- |
| `server.port` | 8030 | backend, dev API, Photoshop |
| `server.devPort` | 5173 | Vite |
| `localModels.directory` | `.models` | weights and the sd.cpp runtime |
| `localModels.device` | `auto` | `auto`, `cuda` or `cpu` |
| `vision.detectionMaxSide` | 1600 | local layout detector |
| `llm.image` | 1920 px, quality 80 | JPEG sent to a vision LLM |
| `llm.profiles.<id>` | none | `model`, `endpoint`, `api_key` |
| `inpaint.sdCli` | none | optional stable-diffusion.cpp executable |

Profiles may also set `additional_parameters` (copied into each Responses request), an `image` override, and `webSearch` (`enabled`, free-form `tool`, optional `maxUses`). The API never returns endpoints or keys. Profiles are reread per request; the AI panel's **Reload** picks that up. Restart after changing ports, model paths or device.

`python -m app.probe_search` is how you tell whether a profile really searches. Doubao and Qwen do. Kimi does. DeepSeek accepts the tool and then ignores it, after which that process stops sending it.

## Workspace

```
scan/                     untouched scans
cut/                      cropped PNGs, _align.json, project.json
raw/                      Translate and Embed images (labelplus.txt may also be written here)
translate/*.json          annotation sidecars and masks/
embed-v3/                 page JSON, PNG export, masks/, patches/
final/original/           finished pages
final/transparency|compressed|censored|merged/
.cache/                   disposable proxies, renders, thumbnails, LLM archives
```

Outside the workspace: `.fonts/`, `.models/`, and `.state/` (last workspace, upload cookies, browser profiles, shared font cache).

`rename_scan.py` renumbers `rNNNN` files. Dry run unless `--apply`. Sorted by number, the first file becomes `01`, the second becomes the last number, and the rest shift up by one.

`tools\color_matcher.py` creates a reusable histogram transform from a source image to a reference image, then applies it to an image:

```powershell
.\.venv\Scripts\python.exe tools\color_matcher.py match tools\01.png tools\02.jpg
.\.venv\Scripts\python.exe tools\color_matcher.py apply tools\01.png tools\01.color.json
```

The default output is `01.transformed.png`; use an optional output path or `-o` to choose another. Existing outputs require `--overwrite`. Use `--help` for color-space and sampling options. Matching samples resized images, although decoding formats such as PNG may still require full-resolution memory. Colors are assumed to be sRGB; the per-channel transform cannot reproduce every color relationship, and matching unrelated images can give unexpected colors. The reported CDF score is measured in the selected color space before conversion and gamut clipping. Output is 8-bit; alpha is preserved except when saving to a format without alpha, such as JPEG (flattened against white).

## Tools

**Align & Crop.** Finds the sheet and suggests a rotation correction plus a crop, then exports PNG to `cut/` (source mode and DPI kept). The stored angle is the correction, not the observed tilt. Drag inside the crop to move it; drag outside, middle-button or Space to pan; Shift-drag draws the reference line. Export will not overwrite without confirmation. The browser only receives downscaled previews.

**Translate.** Boxes on `raw/` pages, edited by hand or filled by three separate phases: Koharu layout detection (vision LLM optional), OCR (Baberu, manga-ocr, or a vision LLM), then an LLM translation. Human-edited boxes, text and locked translations are kept. Rewrite-all asks first; fill-empty does not. LabelPlus export writes the same UTF-8 BOM + CRLF file to `translate/labelplus.txt` and `raw/labelplus.txt`, and skips regions that have no translation.

**Text removal.** Shared by Embed and Photoshop: LaMa and AOT in PyTorch; RORem, FLUX.2 and FLUX.3 through stable-diffusion.cpp. FLUX.2 and FLUX.3 stay loaded in one resident server. The smaller models never unload it. Except FLUX.3 (one crop near 1 MP), masks are tiled as 512 px cores with 128 px of context, and only masked pixels are written back. White in a mask means replace. `python -m app.inpaint --status`.

**Embed v3.** The source stays the background. One raster layer holds colour fills, model patches and erase strokes (a replayable log, not a flattened bitmap). Text layers are separate, rendered from `.fonts/`, and start unaccepted. PNG export includes the background, a fully opaque raster layer, and accepted visible text only. Unaccepted text is written to `embed-v3/labelplus.txt` for a later typesetting pass. Smart import places translations; it takes the panel's font and line height, and otherwise fits inside-balloon text from the source.

**Photoshop.** UXP panel for Photoshop 25+. A selection becomes a new `Inpaint patch N` layer via the same inpainting code. Setup: [ps-plugin/README.md](ps-plugin/README.md). `.\run.ps1 ps-plugin` starts or reuses the API.

**Organize.** From `final/original/`: grayscale check, near-white/black knocked out to transparency, JPG or PNG compression, an `x` / `xc` censor split, then merge into upload-sized batches. Each generated folder is replaced only after confirmation. PNG is encoded once; shrinking it is done with the scale, not by chasing a byte cap. Grayscale pages stay grayscale.

**Upload.** Reads `final/` only. Bilibili uses cookies stored in `.state/upload/` (the API returns cookie names, never values) and can save a column draft. Xiaohongshu (max 18 images) and E-Hentai (creates the gallery, max 2000) open a browser and stop before publish.

## Code

```
backend/app/     FastAPI. models.py is the API contract
frontend/src/    React, Vite, Konva. api.ts must match models.py
ps-plugin/       Photoshop panel; pixel work stays on the backend
run.ps1          install, build, run, dev, download_models, ps-plugin
```

Image routes cache for a year, so every page image URL carries a content stamp (`sourceVersion`). A URL without one will show the previous workspace's pixels.

## Tests

```powershell
cd backend;  ..\.venv\Scripts\python.exe -m pytest -q
cd frontend; npm run build
cd ps-plugin; node --test "test/*.test.js"
```

## License

[MIT](LICENSE). Copyright (c) 2026 lightbulb128.

## Limits

- Align & Crop is angle + crop + stretch. No perspective warp, and no undo (per-page Reset only).
- Embed exports a flattened PNG. The text is not editable type in Photoshop.
- Live provider calls are not part of the test suite. Structured output is enforced in the prompt, because not every endpoint honours JSON schema.
- Photoshop has been exercised on RGB and grayscale, not CMYK. A running generation cannot be cancelled mid-request.
