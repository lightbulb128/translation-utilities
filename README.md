# Manga Translation Utilities

Local-only web app for the non-scanning half of a traditional manga translation
workflow. Runs in your browser (`127.0.0.1`) while a small Python service owns the
files, so **Save writes straight to disk** — no download prompts.

> Working on this repo with an agent? Read [AGENTS.md](AGENTS.md) first — it holds
> the conventions, current TODO and status, and must be updated when work lands.

The workflow is split into pages, one per step. Each page opens the same
workspace folder, reads what the previous step produced and writes the next
artifact:

| Step | Page | Input | Output | Status |
| ---- | ---- | ----- | ------ | ------ |
| 2 | **Align & Crop** (`/align`) | `scan/` | `cut/` | implemented |
| 3 | Clean (`/clean`) | `cut/` | `clean/` | out of scope — use a Photoshop batch |
| 4 | Translate (`/translate`) | `raw/` | `translate/*.json` | local layout + OCR models, LLM translation |
| 5b | **Embed v3** (`/embed3`) | `raw/` + `translate/` | `embed-v3/<page>.png` | selection cleanup (colour or local models), erase brush, cached multi-font text, PNG only |
| 6 | Organize (`/organize`) | `final/original/` | `final/transparency/`, `final/compressed/`, `final/censored/`, `final/merged/` | grayscale check, transparency, JPG/PNG compression and merge, censor split, upload batching |
| 7 | Upload (`/upload`) | any folder under `final/` | platform image URLs / draft, or a browser handoff | Bilibili (API), Xiaohongshu and E-Hentai (browser) |

`http://127.0.0.1:8030/` is an index page that links to each step; the tool pages
have no cross-links, so each one stands on its own. Every tool page has a
top-left back arrow to the index. The index also carries a workspace picker:
choose a folder there (native dialog or a pasted path) and every tool row reports
whether that phase already has usable inputs — scan pages, `raw/` images,
annotation sidecars, Embed v3 documents/exports and the `final/` folders — through
`GET /api/workspace/overview`. Routing is a small `pushState` helper
([router.ts](frontend/src/lib/router.ts)) — add a path per new tool and an entry
in [HomePage.tsx](frontend/src/pages/HomePage.tsx). The current image on each
tool page is stored in its `?page=<id>` URL, so reloading or bookmarking the page
restores that selection.

## Requirements

- Windows, Python 3.11+ (the install command creates the root `.venv` if needed)
- Node.js 20+ (only to build the frontend)
- Chrome or Edge for the Xiaohongshu and E-Hentai browser handoffs. Playwright uses
  the installed browser; run `..\.venv\Scripts\python.exe -m playwright install
  chromium` only if neither is installed.

## Run

```powershell
.\run.ps1 install                # backend + frontend + local AI dependencies (auto CUDA/CPU)
.\run.ps1 build                  # release frontend bundle in frontend\dist
.\run.ps1 run                    # serves the built UI on 127.0.0.1:8030
.\run.ps1 run --port 1234         # serves the built app on port 1234
.\run.ps1 buildrun               # rebuilds the bundle, then serves it
.\run.ps1 download_models        # prefetches all vision/OCR and five inpainting models
.\run.ps1 ps-plugin               # Photoshop patch API sidecar (ps-plugin\start-server.ps1)
.\run.ps1 ps-plugin --port 1234   # standalone sidecar on port 1234
```

`install` creates or reuses the repository's `.venv`, installs PyTorch, the core
backend and optional local AI requirements, then runs `npm ci --include=dev` in
the frontend. Python and npm must already be installed and available on `PATH`.
It selects CUDA 12.8 PyTorch wheels when `nvidia-smi` reports driver support for
CUDA 12.8 or newer; otherwise it uses CPU wheels (with a warning for an old,
unreadable or failing NVIDIA driver). An existing PyTorch build for a different
backend is reinstalled to match. The generative inpainting runtime remains
CUDA-only; CPU PyTorch supports the direct inpainting and vision models.
Model weights are not installed by this command: run `download_models`
separately. Neither install nor download_models accepts port options. `ps-plugin`
reuses a running main backend and otherwise starts the standalone sidecar, so it
never builds or serves the browser UI.

`build` produces the release frontend bundle (`npm run build`, i.e.
`tsc -b && vite build`) in `frontend\dist` and needs only Node.js; it runs
`npm ci` first when `node_modules` is missing. `run` never rebuilds an existing
bundle — it serves `frontend\dist` as-is (building it once only when no build
exists yet), so re-run `.\run.ps1 build` after changing the UI, or use
`buildrun`, which always rebuilds and then serves. `dev` always uses
Vite directly and never builds.

Development (auto-reload API + Vite HMR on http://127.0.0.1:5173):

```powershell
.\run.ps1 dev
.\run.ps1 dev --port 1234         # browser UI on 1234, API on server.port (default 8030)
.\run.ps1 dev --port 1234 --api-port 8002
```

Development `--port` controls Vite's browser UI; `--api-port` controls the
auto-reloading backend and its proxy target. The API uses `config.json`'s
`server.port` (default 8030), the same port as production and Photoshop.
The UI uses `server.devPort` (default 5173); the two ports must differ.
Both servers bind only to `127.0.0.1`; occupied ports fail
instead of silently choosing another port. Ctrl+C stops the development servers.
PowerShell-style `-Port` / `-ApiPort` also work. Running `.\run.ps1` without a
command still starts the built app.
Use `.\run.ps1 --help` for usage. Commands work from any current directory.
The run/dev commands require the root `.venv` and backend dependencies (set up
with `.\run.ps1 install`); they install frontend dependencies with `npm ci` only
when `node_modules` is missing. `build` needs only Node.js and no `.venv`.

Then open a workspace: choose the project folder. Step 2 reads `scan/` (or image
files directly in the folder); Step 4 reads images only from `raw/`. Pages are
listed in natural filename order. The last opened folder is remembered in
`.state/workspace.json` (gitignored) and reopened on launch, so reloading the
browser or restarting the server lands back in the same workspace.

The index page shows cache size and file count below each tool's existing input
summary. A total and **Clear cache** button sit beneath the workspace picker;
**Refresh** updates the statistics without generating previews. Cleanup is for
the current workspace only, and asks for confirmation before removing Align &
Crop previews, Translate proxies and raw AI response history, Embed v3 preview/
render/import caches, and Upload thumbnails. Organize has no disposable cache.
Saved crop settings, annotations, detection masks, raster masks/patches and
exports stay intact. Shared font caches, models, login state, unknown cache
folders and other workspaces are never cleared. Cache scans count regular files
and their logical byte sizes without following symbolic links or junctions.
Partial failures show the errors and remaining usage rather than reporting
complete success.

Clear caches after finishing work; raw AI response history is not recoverable,
and future use may regenerate previews or text renders. Cleanup refuses while
jobs or other API operations are active; if the button reports work in progress,
refresh after it finishes. Refresh/reopening the index does not warm previews.

To compare every model profile against a sample page, run the vision benchmark.
It uses the real detection prompt, each profile's configured image cap/quality,
and prints latency, token counts and region counts per profile:

```powershell
cd backend; ..\.venv\Scripts\python.exe -m app.bench_vision ..\page.png
```

Tune it with `--models profile-a,profile-b`, `--repeat N`, `--timeout SECONDS`
(default 180, one attempt), `--attempts N`, and `--json results.json`. A missing
sample image is an error; pass any page image path instead.

## Configuration

All operator-maintained application settings live in the repository-root
**`config.json`**, which is private and gitignored. Start with
[`config.example.json`](config.example.json); every section is optional and a
missing file uses built-in defaults (including an empty LLM profile collection).
Validate without printing private values:

```powershell
cd backend; ..\.venv\Scripts\python.exe -m app.config
```

| Section / field | Default | Meaning |
| --- | --- | --- |
| `version` | `1` | Configuration format version |
| `server.port` | `8030` | Main backend, development API and standalone Photoshop API |
| `server.devPort` | `5173` | Development browser UI |
| `localModels.directory` | `.models` | Shared local vision/OCR/inpainting weights and runtimes |
| `localModels.device` | `auto` | `auto`, `cuda` or `cpu`; CUDA preference retains CPU fallback when unavailable |
| `vision.detectionMaxSide` | `1600` | Local layout detector long edge, 512–4096 px |
| `llm.image.maxSide` | `1920` | Outgoing LLM image long edge, 256–8192 px |
| `llm.image.quality` | `80` | Outgoing LLM JPEG quality, 40–95 |
| `llm.defaultProfile` | First profile, or none | Explicit default LLM profile ID |
| `llm.profiles` | `{}` | Responses API profiles, keyed by selectable ID |
| `inpaint.sdCli` | `null` | Optional stable-diffusion.cpp executable; otherwise managed runtime, then PATH |

Relative paths resolve against `config.json`'s directory, not the working
directory; `~` is supported. Invalid JSON, unknown fields and invalid values are
errors, never silent defaults. Configuration errors omit input values so they
cannot echo API keys. CLI port flags override configured defaults. All Python
entry points use the same loader; direct `npm run dev` also reads public server
defaults through it, while frontend builds still need only Node.js.
Restart services after changing ports, model directories, executable paths or
device preferences. LLM profiles and image defaults are reread for new requests;
the AI panel's **Reload** refreshes its profile list.

The retired `.env` and `models.json` are no longer read; the obsolete ComfyUI
configuration, adapter and bundled workflow have been removed. To migrate another
checkout, move the entire model-profile object into `llm.profiles`, and map
`VISION_MAX_SIDE` / `VISION_JPEG_QUALITY` to `llm.image.maxSide` / `.quality`,
`VISION_MODEL_DIR` / `VISION_DEVICE` to `localModels.directory` / `.device`,
`VISION_DETECT_MAX_SIDE` to `vision.detectionMaxSide`, and `INPAINT_SD_CLI` to
`inpaint.sdCli`. Validate before removing the old files. These legacy environment
variables no longer override application settings.

Do not put workspace documents or automatically saved state in this file:
workspace data stays in its project folder, login cookies/browser profiles stay
under `.state/`, and theme, prompt overrides and last-used editor/plugin settings
remain UI preferences. Upload credential environment fallbacks are still supported.
Never commit `config.json`, serve it to the frontend, or copy it into the plugin.
Only non-secret server defaults are passed to launchers and the plugin installer.

Repository-local runtime data lives under `.state/`: `workspace.json` remembers
the last workspace, `upload/` and `browsers/` retain logins, and
`cache/embed-v3/` holds shared font metadata, ASCII face copies and font samples.
Only `.state/cache/` is disposable; do not clear all of `.state/` to clear caches.
On first font use, legacy repository `.cache/embed-v3/fonts/` and `samples/`
directories move into `.state/cache/embed-v3/`. Existing destination files cause
an explicit migration error before any files move; resolve those conflicts and
retry. Other workspace caches, including a workspace opened at the repo root,
stay in place. Model storage is unchanged.

### LLM profiles

Step 4 reads profiles from `config.json`'s `llm.profiles`.
Each entry is keyed by a selectable profile name and contains `model`, `endpoint`,
and `api_key` strings. The endpoint may be the API base URL or the full
`/responses` URL. The AI panel lists the profile name and model identifier; select
which profile to use for translation, the optional vision fallbacks, and
connection tests. For example, add this under `llm.profiles`:

```json
{
  "primary": {
    "model": "your-model",
    "endpoint": "https://provider.example/v1",
    "api_key": "YOUR_API_KEY"
  }
}
```

The API never returns endpoints or keys. No LLM profiles are required for
local-model and non-AI operations.

### Local bubble detection and OCR

Step 4 is three independent phases, each runnable for the current page or every
page:

1. **Bubble detection** — [Koharu Layout RF-DETR Seg 2XL
   (1152)](https://huggingface.co/mayocream/koharu-layout-rfdetr-seg-2xl-1152)
   finds text, onomatopoeia, bubbles and panels, then the app derives the
   inside/outside-bubble type from the bubble masks and builds reading order from
   the panel layout. A configured vision LLM stays selectable as an
   alternative detector.
2. **OCR** — reads each detected crop with a local model:
   [Baberu OCR](https://huggingface.co/genshiai-daichi/baberu-ocr) (115 M, ONNX,
   ~0.8 s/crop) or [Manga OCR](https://huggingface.co/mayocream/manga-ocr)
   (~0.1 s/crop). The vision-LLM reader is still available.
3. **Translation** — the Responses API profiles above.

The local models are optional: install them once with

```powershell
.\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cu128 torch torchvision
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-vision.txt
.\run.ps1 download_models
```

The download command fetches all three vision/OCR models plus LaMa Manga, AOT
Inpainting, RORem, FLUX.2 Klein and FLUX.3 Image Klein, including their VAE/text
encoders, FLUX.3's outpaint LoRA and the shared Windows CUDA stable-diffusion.cpp
runtime. FLUX.3's prompt upsampler is optional, disabled by default and excluded
from this prefetch; see the inpainting section below to download it explicitly.
No additional Python inference package is needed. FLUX.3's text encoder and VAE
require accepting the license on
`black-forest-labs/flux-3-image-klein-comfy` on Hugging Face; its transformer is
the ungated `leejet/flux-3-image-klein-GGUF` Q4_K conversion. This is a
multi-GB download; it does not load models into RAM/VRAM or install packages.
Re-running reuses downloaded files.
It uses the same `localModels.directory` and Hugging Face cache as inference.
If you skip it, weights still download on first use. Everything else keeps
working without local models.

A profile in `llm.profiles` may also include an optional `additional_parameters` object whose keys
are copied verbatim into every Responses API request for that profile, e.g.
`"additional_parameters": {"reasoning_effort": "low", "max_tokens": 4096}`.
`model` and `input` are set by the app and cannot be replaced; a `text` object is
merged so the structured-output `format` survives; `"stream": false` disables SSE
for that profile. Values are not interpreted or transformed.

The JPEG proxy sent to vision detection uses `llm.image` defaults (1920 px /
quality 80, never upscaled). A profile may override either setting with an optional
`"image": {"maxSide": ..., "quality": ...}` object.
Full-resolution scans are never uploaded — detection reads the bounded proxy from
`.cache/translate/preview/`.

### Web search for translation context

A profile may enable the provider's native web-search tool so the model can check
names, titles, idioms and cultural references before translating:

```json
"llm": {
  "profiles": {
    "kimi-k3": {
      "model": "kimi-k3",
      "endpoint": "https://api.moonshot.cn/v1/responses",
      "api_key": "...",
      "webSearch": {
        "enabled": true,
        "tool": { "type": "web_search" },
        "maxUses": 3
      }
    }
  }
}
```

`tool` is sent verbatim in `tools`, because providers spell the tool differently
(`web_search`, `web_search_preview`, …). `enabled` (default `true`) lets a profile
keep the setting while turning it off, `maxUses` is added only when set, and
`instruction` replaces the built-in search clause.

The prompt tells the model to search only for background facts — never for
existing translations — and never to copy links or web text into the output.
Source URLs the provider reports are collected separately (`LLMReply.citations`)
and never enter the translation.

Behaviour differs by provider, so verify with `python -m app.probe_search`:

| Provider | Result |
| -------- | ------ |
| Doubao, Qwen | performs searches and reports sources |
| Kimi | searches; when it emits the tool call as text, the request is retried without it |
| DeepSeek | accepts `tools` but never searches — the tool is dropped after the first reply |

The provider therefore tracks whether a search actually ran. A profile that
accepts the tool but never searches has it disabled for the rest of that provider
instance, so the extra prompt text is not paid on every page. `probe_search`
reports `searched` / `TOOL-IGNORED` per profile, and `/api/llm/status` marks
profiles with `webSearch: true` (shown as `· web search` in the model dropdown).

Search runs once per request, so it is slow and token-heavy when translating a
whole batch of pages; prefer it for an unfamiliar work rather than as a default.
Only the JPEG proxy of the page is sent — the title or text the model chooses to
search is the model's decision, and the search provider's retention policy
applies to it.

## Rename scan files

`rename_scan.py` (repository root) renumbers sequentially named scans
(`r0001.png`, `r0002.jpg`, ...) into reading order. Sorted by number, the first
file keeps the first position, the second file moves to the last position, and
every later file shifts up by one: `r0001` → `01`, `r0002` → *x* (the number of
pictures), `r0003` → `02`, `r0004` → `03`. It is standalone (standard library
only) and only prints the plan unless `--apply` is given:

```powershell
.\.venv\Scripts\python.exe rename_scan.py path\to\scan          # dry run
.\.venv\Scripts\python.exe rename_scan.py path\to\scan --apply  # rename
```

Output names are zero padded for the folder size (2 digits below 100 pictures,
3 digits below 1000) and each file keeps its own extension. Existing target
files, duplicate source numbers, an empty or missing folder, and images that do
not match `r<number>.<ext>` are reported without renaming anything (non-matching
images are listed as ignored).

## Workspace layout

```
<workspace>/
  scan/                 raw scans — never modified
  cut/                  step 2 output (+ _align.json manifest)
  raw/                  step 4 source images — read only
  translate/            per-page editable annotation JSON (created by step 4)
  translate/masks/      step 4 layout masks (1-bit PNG: text/onomatopoeia, bubble, panel)
  translate/_work-context.json
                        work summary and aggregate token usage
  embed-v3/<page>.json  step 5b fills, current selection and text layers
  embed-v3/<page>.png   step 5b flattened PNG export
  final/original/       step 6 finished translated pages (source)
  final/compressed/     step 6 JPEG outputs
  final/censored/       step 6 x/xc resolved copies
  final/merged/         step 6 upload-sized batches
  cut/project.json      Align & Crop settings and per-page transforms, autosaved
  .cache/preview/       downscaled JPEG proxies (regenerated as needed)
  .cache/translate/     step 4 image proxies
  .cache/embed-v3/      step 5b previews, selection overlays and rendered text
  .cache/llm/           raw Responses API results for inspection
  .cache/upload/        step 7 thumbnails for the selection grid
```

Platform credentials are **not** stored in the workspace. They live in the repo's
gitignored `.state/upload/` directory so a copied workspace never carries cookies.

`cut/project.json` is human-readable; deleting it resets Align & Crop settings
and every page to "unprocessed". This state stays under `cut/` even if the image
export directory is customized. An existing root-level `project.json` moves here
when the workspace opens and its state loads successfully. If both files exist,
the `cut/` copy takes precedence and the root copy is left untouched; remove that
legacy copy if you no longer want it as a fallback. Images stay plain PNG files,
so any step can be run standalone.

## Step 4: Translate (manual annotation and AI assistance)

Step 4 reads source images exclusively from `<workspace>/raw/`; it does not fall
back to `scan/` or `cut/`. If `raw/` is missing or contains no usable images, the
page reports that no source pages are available. Original images are never
modified. The canvas receives a cached proxy (up to 3200 px on the long edge),
while box coordinates are stored in the original image's pixel space.

On `/translate`, drag over the page to draw a text region, or choose **Add** to
create a centered region. Drag a region to move it and use its handles to resize.
Hover a region to see its type, **Original text**, and **Translated
text** beside it. Select a region to edit those fields; use the list controls to
change reading order or delete it. Work context holds a summary for the entire
work, while page context holds a separate summary for the current page. Both
autosave, with the work summary stored in `translate/_work-context.json` and page
annotations in `translate/<page>.json`. `Q` / `E` navigate pages, and `Delete`
removes the selected region. Space-drag or middle-mouse drag pans; the wheel zooms.
Region type is limited to **Inside Bubble** and **Outside Bubble**. Use **Refine
translation** in the right panel to show every region's translation in an
editable list (Ctrl+Enter/Ctrl+arrow keys walk that list). The selected region's
field carries an accent border plus ring and a tinted background, and the list
scrolls to it when the selection was made on the canvas. The **?** button in the
canvas corner, or `?` itself, opens the full mouse and keyboard reference. Older
sidecars using speech/thought/narration/SFX/sign/other types are migrated when
loaded.

The **AI assistance** panel can test the configured provider, detect regions and
summarize the current page or every page, translate the current page or every
page, and re-read the selected region with vision OCR. Choose a model profile
from the selector at the top of the panel. Detection sends the cached
high-resolution proxy (up to 3200 px); translation sends text only. Responses use
the Responses API structured-output format.

The OCR and translation instructions are editable. With **Vision LLM** selected
as the OCR model, the OCR section shows a one-line preview of its prompt and an
**Edit** button; the Translation section shows the same for the translation
prompt. The dialog saves with **OK**, discards with **Cancel** (or Escape), and
**Restore default** puts the built-in wording back in the field. Only that
instruction text is editable: the backend still appends the OCR crop image and
output schema, and the work/previous-page context, page name and target regions
for translation. An empty instruction falls back to the built-in default. The
override is remembered in this browser until you restore the default.

Detection boxes are instructed to tightly enclose the text glyphs, not the
balloon. Distinct text areas remain separate boxes even when neighboring balloon
shapes touch. The selected-region OCR action preserves visible line breaks.

Structured output does not rely on provider-side JSON-schema enforcement. Every
schema request also asks the model to put its JSON in a `<result>...</result>`
block (with a small example and the schema in the prompt), and the parser reads
that block while tolerating markdown fences, surrounding prose, concatenated
objects and common key aliases. Responses stream by default: the job strip under
the top bar shows an estimated output-token count and whether the `<result>` block
has appeared, and an endpoint that rejects `stream` automatically falls back to a
buffered request.

Re-detection replaces prior unedited AI regions but preserves human-created or
human-edited regions and a manually edited page summary. Editing a region's original text, type, direction, or box marks it as
human-edited.
**OCR this page** reads only boxes whose original text is empty (whitespace counts
as empty), including empty manually edited boxes. **Clear OCR text** asks for
confirmation, then clears all original text on this page, including manual edits;
boxes, translations and translation locks are kept. Per-region re-OCR remains
available when you deliberately want to replace one existing original text.
**Translate this page** only fills entries with nonempty original text and an
empty translation, regardless of lock state on an empty field. Existing
translations are kept even when unlocked. With no eligible entries, it completes
without calling the model. Changing a translation still locks it against the
other AI translation operations.

Batch actions never redo work silently. **Detect all** only visits pages with no
regions and no summary, and **Detect this page** asks before re-detecting a page
that already has annotations. **Translate all** only visits pages with no
translation at all (a page where some regions are translated is left unchanged),
while **Translate this page** fills only missing translations without rewriting
existing ones. **Clear detection** removes the AI regions and detection metadata
from the current page while keeping human/edited regions and an edited summary;
**Clear translations** empties and unlocks every translation on the current page.

For **Translate this page**, set the previous-page context count (0–50). Those
pages contribute their summaries and original/translated region text, whether
translated or not; only the selected page is modified. **Translate all** applies
that same context rule to each page that still needs translations. The work
summary is included in vision and translation prompts; each page has its own
optional summary too.

Batch jobs report progress, a live elapsed timer (frozen at the total duration
when the job ends), and page-level errors, can be cancelled between model calls,
and allow retrying failed pages. Per-page and work-wide input/output token
totals are saved with annotations; dollar cost is not estimated. The filmstrip
marks source-image and prompt-version changes so stale AI output can be reviewed
and regenerated. Raw provider responses are kept in `<workspace>/.cache/llm/`.

The **Export LabelPlus** button in the top bar writes `translate/labelplus.txt` and an
identical copy to `raw/labelplus.txt` (page discovery only looks at image files, so
the copy never becomes a page): one
`>>>>>>>>[page.png]<<<<<<<<` heading per page that has at least one translated
region, then one block per translated region with its per-page index, relative
top-center coordinates (fractions of the page: x is the box's horizontal center, y
its top edge), `1` for inside bubble or `2` for outside bubble, and the translated
text on the following lines. Regions still waiting for a translation are skipped
(their source text alone does not make a text entry), and a page with no translated
region gets no heading at all; the toast reports how many regions were skipped. The
result is written as UTF-8 with BOM and CRLF like the reference project file. An
existing file is only replaced after confirmation, and that confirmation also covers
an existing `raw/` copy.

Annotations remain editable JSON sidecars; Step 5b typesets them.

## Local text-removal models (mask filling)

The backend can reconstruct artwork under a mask with five local models:

| Model id | Kind | Weights | Notes |
| -------- | ---- | ------- | ----- |
| `lama` | direct | `mayocream/lama-manga` (204 MB) | default, fast, no prompt |
| `aot` | direct | `mayocream/aot-inpainting` (23 MB) | fast, no prompt |
| `rorem` | generative | RORem mixed SDXL Q4 (2 GB) + SDXL VAE/CLIP | manga-focused positive/negative prompts |
| `flux2` | generative | FLUX.2 Klein 4B Q4 (2.6 GB) + Qwen3-4B + VAE | prompt-driven reconstruction |
| `flux3` | generative | FLUX.3 Klein Q4_K GGUF + Qwen3-VL 4B INT8 ConvRot + FLUX.2 VAE + AusBoss Outpaint LoRA | AnyPaint-style reconstruction, LoRA 1.5, 16 steps; Hugging Face access/license applies to the VAE/text encoder |

Direct models run in Torch; the three generative models run through a pinned
[stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) runtime.
FLUX.2 and FLUX.3 use its **resident server** (`sd-server`): the model is loaded
once and stays in GPU memory, and each request only reloads it when a different
FLUX model is asked for. RORem keeps the one-shot CLI, and LaMa/AOT never touch
the server, so no small model can evict a resident FLUX model. Both paths share
selection-bounded compositing. Except for FLUX.3, connected mask regions are packed into 512 px
cores by default with a 128 px context ring, and only masked pixels are written back.
The Photoshop panel offers 256/512/768/1024 px cores (512 default, remembered);
Embed v3 keeps 512 px. A full 512 px core feeds up to 768 x 768 pixels to FLUX,
while a 1024 px core feeds up to 1280 x 1280. Small selections are not padded
to the maximum tile size. Larger tiles can reduce tile count but need more
memory and computation per tile. RORem still resizes each crop to its separate
512/1024 model-resolution setting. FLUX.3 uses one mask bounding-box crop with
160 px context, aspect-preserving scaling to about 1 MP, and no core tiling;
its tile-size control is disabled in Photoshop.

### Install and download

```powershell
# Torch models use the optional vision dependencies.
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-vision.txt
.\run.ps1 download_models   # all vision/OCR and inpainting models, including runtime

cd backend
..\.venv\Scripts\python.exe -m app.inpaint --status
..\.venv\Scripts\python.exe -m app.inpaint --model lama --download
..\.venv\Scripts\python.exe -m app.inpaint --all --download   # includes all three generative models
..\.venv\Scripts\python.exe -m app.inpaint --model flux3 --download --upsample-prompt  # optional extra models/runtime
```

Model files live under `.models/inpaint/` (`localModels.directory` retargets the
tree). FLUX.3 uses the
[`leejet/flux-3-image-klein-GGUF`](https://huggingface.co/leejet/flux-3-image-klein-GGUF)
conversion of the transformer (`flux3-image-klein-Q4_K.gguf`; the ComfyUI
`flux3-image-klein-int8-convrot.safetensors` single file is **not** readable by
stable-diffusion.cpp and fails with `get sd version from file failed`), the gated
[`black-forest-labs/flux-3-image-klein-comfy`](https://huggingface.co/black-forest-labs/flux-3-image-klein-comfy)
text encoder and VAE (`text_encoders/qwen3vl_4b_int8_convrot.safetensors`,
`vae/flux2-vae.safetensors`)
and [`ausboss/FLUX-3-Image-Klein-Outpaint-LoRA`](https://huggingface.co/ausboss/FLUX-3-Image-Klein-Outpaint-LoRA).
Accept the BFL repository's license and authenticate locally with Hugging Face
before downloading. The older GGUF files from the retired recipe and the unused
`diffusion_models/flux3-image-klein-int8-convrot.safetensors` can be removed
manually; existing saved raster patches remain valid.
The managed stable-diffusion.cpp runtime is a
Windows CUDA 12 build in a versioned subdirectory of `.models/inpaint/sd-cpp/`;
set `inpaint.sdCli` to a local `sd-cli` binary on other platforms.
`localModels.device: "cpu"` forces CPU for the Torch models.

Keep FLUX model swapping explicit: the resident server is shared, so switching to
the other FLUX model unloads the first one, and `POST /api/inpaint/unload` with
no `model` stops the server and frees its VRAM. The server indexes
`.models/inpaint/sd-server/`, a category tree (`diffusion_models/`, `vae/`,
`text_encoders/`, `loras/`) of hardlinks to the downloaded weights, so the
downloads cost no extra disk; links are refreshed automatically when a weight
file is replaced.

### API

| Method | Route | Purpose |
| ------ | ----- | ------- |
| `GET` | `/api/inpaint/status` | model availability, downloads, device, defaults, and the resident FLUX server state (`runtime`) |
| `POST` | `/api/inpaint/remove` | fill a mask, return a base64 PNG |
| `POST` | `/api/inpaint/unload` | release one model; with no `model`, also stop the resident FLUX server |

`POST /api/inpaint/remove` accepts a base64 PNG `image`, a base64 grayscale
`mask` (white = replace) and `model`, plus optional `prompt`, `negativePrompt`,
`steps`, `guidanceScale`, `strength`, `resolution` (RORem 512/1024), `seed`,
`tileSize`, `tileContext`, `flatFill`, `upsamplePrompt` (FLUX.3 only, default false)
and `timeout`. FLUX.3 requires full denoising and CFG 1; incompatible explicit
`strength`/`guidanceScale` values are rejected. Its crop resolution/context are
recipe-owned, not the generic tile settings. Image and mask must have the
same dimensions. `flatFill` (default true) replaces a mask component with its
surrounding median colour when that ring is flat, which keeps white balloons
clean and skips model inference for them. The CLI runs the same code path:

```powershell
..\.venv\Scripts\python.exe -m app.inpaint --model lama --image page.png --mask mask.png --output cleaned.png
```

### Direct model notes

LaMa and AOT load the published safetensors directly; their PyTorch module names
match the checkpoints, so no conversion step is needed. On CUDA they use bf16
(FFT boundaries stay fp32 for LaMa), and fall back to fp32 on CPU. The generative
RORem and FLUX.2 load from GGUF with the same split component layout koharu uses: RORem
needs the SDXL version marker, VAE, CLIP-L and CLIP-G; FLUX.2 Klein needs the
`flux2` VAE format and the Qwen3 text encoder. The resident server keeps those
weights on the GPU (`--offload-to-cpu` is used only on the one-shot CLI path).

FLUX.3 follows the
[LC Flux3 AnyPaint recipe](https://github.com/lonecatone23/ComfyUI_LC_MaskMaker_nodes/blob/1f32798b6be87f8d99fd4e1e89c13a191252ff61/lc_anypaint.py):
the reference crop has selected pixels replaced with `#808080`, the outpaint
instruction prefixes a description of the **finished scene**, and the LoRA is
applied at runtime at strength 1.5. Euler/simple sampling, flow shift 6.93, 16
steps and CFG 1 reconstruct the whole crop from noise with no per-step mask.
The backend corrects median colour drift using the surrounding ring and pastes
only selected pixels. Unlike AnyPaint's outward soft halo, context and holes in
the selection remain byte-for-byte unchanged; no inward blend reintroduces old
lettering. This is not a claim of pixel parity with ComfyUI.

The editor and import review offer a scene prompt, a seed, and **Expand scene
prompt locally**, off by default. Optional expansion uses BFL's specialized
[prompt upsampler](https://huggingface.co/black-forest-labs/flux-3-image-klein-pup)
in the [Q4_K_M GGUF conversion](https://huggingface.co/rekuen/flux-3-image-klein-pup-GGUF).
It sees the reference crop, uses the official editing system prompt with thinking
disabled and greedy decoding, and stops before diffusion loads so the models do
not occupy VRAM together. The pinned Windows Vulkan runtime uses GPU offloading
automatically; it is separate from the CUDA diffusion runtime. Its weights
(5.63 GB language model plus 0.92 GB projector), instructions and runtime download
only when explicitly prefetched or enabled on first use. This adds latency,
including model loading. Empty/truncated captions, runtime failures and
timeouts fail the operation explicitly; there is no silent raw-prompt fallback.
Uniform-area prefill still skips inference entirely. FLUX.2 and RORem prompt
handling is unchanged. Disable **Fast solid fill** when comparing real model
output. Import-cleanup cache keys cover the new recipe, weights, LoRA and optional
upsampling setting; upsampler asset/runtime changes matter only when enabled.
Real-model quality still needs tuning on real pages; the pipeline now runs
end-to-end on a 5070 Ti (about 28 s per 1 MP FLUX.3 crop at 16 steps), and
automated tests use synthetic inference.

## Local text removal (Photoshop plugin)

`ps-plugin/` is a small UXP panel (Photoshop 25+): select a region on any layer,
choose **LaMa (default)**, AOT, RORem, FLUX.2 or FLUX.3 Image Klein, and generate a new pixel layer
covering the selection. The model still works on the selection's bounding box (a
128 px context crop either way), but only pixels inside the selected shape are
written, so a circular or lasso selection leaves a matching patch instead of a
rectangle. The `Inpaint patch N` layer lands directly above the layer it was run
from and the rest of the layer stack keeps its visibility. The sidecar
(`.\ps-plugin\start-server.ps1`) uses `server.port` (default `127.0.0.1:8030`)
and reuses the main backend when it is already running. Otherwise it starts the
standalone Photoshop API, with the same `inpaint.remove_mask` pipeline as Embed v3.
The standalone service owns only the patch API: stop it before starting the full
app on the same port, or just start the full app first and use it for both tools.
It plans a source-resolution crop with at least 128 px
of context, masks only the selection box, and returns only its raw patch pixels.
Padding, feathering, composite/active-layer input, optional uniform-area prefill,
and generative prompt/seed controls are available.

The panel is now **Plugins → Local Text Removal**. Re-run
`.\ps-plugin\install.ps1`, restart Photoshop, and restart the sidecar (or main
backend). Old sidecars are rejected instead of silently using the old ComfyUI
workflow. Existing plugin identity, connection and pixel settings are retained;
old ComfyUI prompts are not migrated. The obsolete ComfyUI adapter, configuration
loader and bundled workflow have been removed. The installer copies only the
configured public server URL and adds its port to the installed UXP permissions;
reinstall after changing `server.port`. The previous default URL on port 8010
automatically follows the new default, while other saved connection URLs remain.
Setup and limits: [ps-plugin/README.md](ps-plugin/README.md).

## Step 5b: Embed v3 (selection cleanup and cached text)

`/embed3` is the lettering page. It reads `<workspace>/raw/` only, keeps the source
scan untouched, and writes flattened PNG pages to `embed-v3/`. There is no ComfyUI
step and no PSD export in this tool.

The layout is three columns: **layers on the left** (New text, Import, the layer
list and PNG export), the page canvas in the middle, and **tools on the right**
(selection controls plus the text settings). The text settings stay visible even
when no text layer is selected, and in that state they edit the default style for
`New text`; selecting a text layer edits that layer instead. Smart import uses
only the selected font, never the other current style settings.

- **Raster edits are selections.** The page has a background (the source scan) and
  one raster layer. Two selection tools build a selection on the full-resolution
  page: *Bubble* flood-fills the connected paper region around a click (with a
  tolerance and grow setting, `10` and `2 px` by default) and adds enclosed holes, so
  old lettering inside the region is covered; *Rectangle* adds a dragged box.
  Repeated selections union;
  hold Alt to subtract. **Fill** paints the current selection on the raster layer
  with either the sampled paper colour (default) or a chosen colour, or fills it
  with one of the five local text-removal models. The selection
  stays active after a fill until **Deselect**, exactly like a paint program.
  All fills are stored as a replayable op log in `embed-v3/<page>.json`, and the
  raster layer has its own opacity (select *Raster edits*, or click the percentage
  button on its row to cycle 100 % → 70 % → 0 %) that fades every fill back toward
  the untouched scan. New pages start at **70 %**, so the original lettering stays
  visible while you compare placement. The setting only affects the editor and
  previews: PNG export always bakes the raster layer at 100 %.
  The fill history under *Raster edits* lets you hide, restore or delete individual
  fills; these changes also support undo/redo.
- **Keyboard.** With no text field focused: `A` picks the select/move tool, `W` the
  bubble selection, `M` the rectangle selection, `T` places new text, `E`/`5` the
  erase brush, `1`–`5` stay
  as aliases for the tool buttons, `L` cycles the raster layer opacity
  (100 % → 70 % → 0 %) and `0` zooms to 100 % document size. `D` deselects the
  focused text layer first; with nothing focused it clears the active selection
  (same as **Deselect**). With a text layer
  selected: `Z` switches vertical/horizontal, `+`/`-` step the font size by 6 px and
  clamp it to multiples of 6 (blocks of held presses create one undo entry), the
  arrow keys nudge (Shift = 10 px), and `Delete` removes the layer. The **?**
  button in the canvas corner, or `?` itself, opens the full reference.
- **Fill with a model.** *Fill with* selects either `Colour` or LaMa, AOT, RORem,
  FLUX.2 or FLUX.3 Image Klein. A model fill runs as a background job: the selection becomes the mask
  (inference adds 128 px of context around its bounding box but only the selected
  pixels are written), and the result is stored as an immutable RGBA patch in
  `embed-v3/patches/` together with the exact selection that produced it. Replay,
  undo/redo and PNG export read that patch and never infer again. Availability
  comes from `/api/inpaint/status` (unavailable models are disabled with the
  reason); generative models take a seed. A model fill and smart-import cleanup
  share one accelerator slot, so only one inference runs at a time.
- **Erase brushes the raster layer.** The *Erase* tool shows a tint over every
  pixel the raster layer currently covers, so painted areas are obvious; dragging
  brushes them back to the source scan and the tint disappears there. Each stroke
  is a normal raster-history entry (`erase: true`) with an immutable mask under
  `embed-v3/masks/`, so it replays in order (a later fill paints over the erased
  area again) and can be hidden, deleted, undone or redone. The brush radius is
  set in document pixels (default 30) and follows the page zoom.
- **Text layers are separate from pixels.** Every text layer has a font from the
  repository's `.fonts/` folder, size, colour, vertical/horizontal orientation,
  rotation, OpenType ligature switch, opacity and any number of border rings (fixed
  document pixels, outermost ring first). The font button opens a dialog that
  previews every face at once with the same horizontal `样例文字` sample, grouped
  by the `.fonts/` subfolder it lives in, with search and per-category filters.
  Vertical text uses
  HarfBuzz vertical forms and FreeType rasterisation, so `、。「」` keep their
  vertical shapes. Rotation turns the block around its top-centre anchor, so the
  text does not drift.
- **Text renders automatically.** Any content or style change marks the layer
  *needs render* and it is rasterised on the server ~0.3 s later, caching the PNG
  under `.cache/embed-v3/text/`. The badge shows *needs render*, *rendering…* or the
  bitmap size. The cached bitmap is what the canvas draws, so dragging a block never
  re-renders it; while dragging the block is drawn at reduced opacity so the
  original lettering shows through. Export renders any remaining dirty layer first.
  If a render fails the layer stays *needs render*; the top bar's **Render pending**
  button retries every stale layer.
- **Smart import** proposes one text layer per translated entry on the current
  page. Only the operator-selected font and line height are inherited; leading is
  never measured from the source (the panel default is 1.2 em). For
  **inside-balloon** text, source-pixel analysis estimates direction, character
  size, small rotations and text colour. The character size is the source's em:
  glyph-ink bands are divided by the typical 0.88 ink/em ratio, so imported text
  comes out at the original size (the fit may only shrink it to stay inside the
  balloon, and then bisects back to the largest size that fits). The resulting
  font size, for both analyzed and basic box-fitted text, is rounded down to a
  multiple of 6 px — the same grid the `+`/`-` hotkeys step on — so snapping can
  never grow text past what was fitted.
  Chinese word segmentation (local `jieba`) and punctuation penalties guide line
  breaks; wrapping and font size are fitted together using the actual font's
  HarfBuzz/FreeType metrics. Explicit translation newlines remain unchanged; automatic
  wrapping changes only the imported layer, never the translation sidecar.
  Placement favours the original text centre and checks rendered ink against the
  inset balloon mask, or the annotation box when masks are unavailable.
  Review the page preview and warnings, then **Apply import** or **Cancel**. The
  preview dialog fills the viewport and its image pans and zooms on its own —
  wheel (anchored at the cursor), drag, double-click to fit, `+`/`-`/`0`, or the
  zoom/Fit controls — so small lettering can be checked before applying.
  Existing layers are untouched unless *re-layout previously imported layers* is
  checked; that option explicitly replaces their text, position and typography.
  Applying is undoable, and a proposal is rejected if the source, translations,
  chosen font or embedding document changed while it was being reviewed.
  The full-screen review workspace has a filterable region list, a zoomable page
  preview and settings for the selected entry. **Import text**, **Use analyzed
  typography**, cleanup mask and clearing method are independent. Inside text
  starts analyzed; outside text starts basic; clearing starts at **None**.
  Basic typography preserves typed line breaks, uses black unrotated text, and
  fits the chosen font to the annotation box. Outside entries can opt into
  analysis, but artwork/screentones make the estimates less reliable.
  The Preview menu offers the original scan or the cleaned result at 70 % (default)
  or 100 % opacity under the proposed text; tint and guides are never exported.
  Cleanup can be accepted without importing its text. Bulk controls affect all
  entries, including entries hidden by the Pending/Warnings filters.
- **Remove all text layers**, below New text / Smart import, confirms before
  removing every text layer on the current page. Raster edits, selections and
  translation data are preserved. The removal is autosaved and supports undo/redo.
- **Optional detected-text cleanup** is selected independently per entry in the import preview.
  New Koharu detections preserve per-instance text and balloon masks linked to the
  translation entry, rather than relying on its displayed index or class-wide
  mask unions. Safe, flat balloon interiors get a suggested solid-colour fill.
  The fill repaints the whole balloon interior rather than the detected text mask,
  which often stops short of the last glyphs: it is the balloon mask eroded by a
  quarter of the inferred font size, so the balloon outline is untouched. In a
  shared balloon the fill is clipped to the entry's own text box, so disjoint
  entries can share a balloon. Tone, shading or artwork inside the balloon, a
  missing or unsafe balloon mask, and overlap with another text entry all skip the
  suggested cleanup with specific reasons. Users can instead explicitly select a
  detected text mask, balloon mask (which may include its outline), or text box,
  with 0–64 document pixels of mask growth. This also enables outside-text cleanup.
  Other entries' annotation boxes are always protected; overlapping cleanup
  masks warn and paint in reading order. Older pages still import text using their boxes;
  re-detect them to enable associated-mask cleanup. Detection masks are coarse
  text areas, not glyph cutouts. A page that already has raster fills can still be
  imported with cleanup: **Remove old rasterized edits** deletes the existing fill
  history first, and leaving it unchecked appends the new fills so they paint over
  the old ones (both previews reflect the setting). Accepted cleanup masks are
  snapshotted as
  content-addressed 1-bit PNGs in `embed-v3/masks/`, so clearing/re-running detection
  cannot change an existing fill. Raster previews carry a persistent content stamp
  so reloading cannot show an older, pre-cleanup browser-cached image.
  Source scans are never modified.
- **Model-based import cleanup** offers LaMa, AOT, RORem, FLUX.2 and FLUX.3 Image Klein alongside
  detected-color fill and None. Inside-balloon entries start with the proposed
  colour cleanup checked; outside-balloon entries start at None. Mask and color
  previews update automatically;
  an uncached model result requires **Generate cleanup** or **Generate all
  pending**. Model availability comes from `/api/inpaint/status`; missing models
  are disabled with a reason. Uniform-area solid prefill is optional. Generative
  methods expose a prompt and recorded seed; **Regenerate** chooses a new seed.
  Jobs report progress and errors; cancellation takes effect after the current
  region's inference returns. All entries use the same frozen, full-opacity
  raster baseline (or the source when **Remove old rasterized edits** is checked),
  so generation order cannot change their inputs. Raster opacity is applied once,
  when compositing. Cached results cover exact input pixels, mask placement/growth,
  model/runtime stamps, seed and effective options. Switching A → B → A reuses A.
  Selected uncached results block Apply; Apply commits the previewed pixels and
  never starts a model. Accepted RGBA patches live in `embed-v3/patches/`, alongside
  immutable masks in `embed-v3/masks/`; replay, undo/redo and PNG export need no
  model or preview cache. The existing per-edit hide/delete controls work on model
  patches too. Review choices are session-local; resumable review routes and
  obsolete-asset garbage collection remain future work.
- **Import preview modes:** the dialog's Preview menu shows the untouched
  **Original scan**, the **cleaned result at 70 % opacity + proposed text**
  (default), or the **cleaned result at 100 % opacity + proposed text**. The
  preview is read-only, renders at most 1600 px, and never starts a model. A spinner
  next to the dialog title reports an in-flight preview update without changing the
  header height. The REST preview route still supports requesting the union-tinted
  mask view (`showCleaned: false`); the tint is preview-only and never enters a
  saved fill or PNG export.
- **Selection sources:** the layer list has **Selection · user**, plus child
  selections under each imported text for its text bounding box, detected text
  area(s), detected balloon(s) and suggested cleanup when available. They are
  selection sources, not composited image layers. Clicking one temporarily
  replaces the active selection without saving or changing the user's selection.
  Fill uses the active mask and records the exact operation on the raster layer;
  it does not overwrite the user selection. Drawing an additive/subtractive area
  copies the active mask to the user selection first. **Copy active mask to user
  selection** also does this explicitly, and clicking Selection · user restores
  the saved selection. Temporary masks are discarded on page reload/switch.
  Balloon selections can include outlines or artwork: inspect before filling.
  Deleting text removes its child references, not raster fills already applied.
- **Text has an accepted state.** Every text layer starts *unaccepted* (including
  layers in documents saved before this feature). Selecting a layer shows a round
  button at the top-right corner of its bounding box: it displays ✕ while the
  layer is unaccepted and ✓ once accepted. Clicking it toggles the state — the
  toggle is a normal document edit (autosave and undo/redo). Every text layer draws
  a box on the canvas: an orange dashed outline while unaccepted and a blue solid
  outline once accepted, 2 px thick and 4 px while the layer is selected. The layer
  list adds a ✕ badge for unaccepted layers and a green ✓ for accepted ones; the
  editor always draws both.
- **Export** writes `embed-v3/<page>.png` at full resolution, as grayscale when the
  scan has no colour (text and rings are desaturated to match). Only **accepted**
  visible text is rasterised; the background and raster fills are always included,
  and the raster layer is baked at **100 % opacity** regardless of the editor's
  layer-opacity setting. Unaccepted lettering survives only as LabelPlus data.
  Existing files are
  replaced only after confirmation; the export panel reports how many unaccepted
  layers will be left out. There is deliberately no PSD output here.
- **Export LabelPlus** writes `embed-v3/labelplus.txt` for every page that has at
  least one visible **unaccepted** text layer in one
  file, using the same header, `>>>>>>>>[page]<<<<<<<<` headings and
  `----------------[n]----------------[x,y,group]` blocks as Step 4 (UTF-8 BOM,
  CRLF, overwrite confirmation). It contains those layers in
  reading order (rows top to bottom, right to left), and pages with nothing left
  to typeset get no heading. The position is the
  layer's top-centre anchor as page fractions, so pasted text lands where the
  block sits; `group` is 1 when the layer came from a bubble (`bubbleId` set) and
  2 otherwise. Exported PNG + LabelPlus are the handoff for later PSD work.

Fonts are read recursively from the repo-root `.fonts/` directory; every
subfolder is a category in the font picker (one level of hierarchy, so a nested
file groups under its top-level folder) and files that sit directly in `.fonts/`
are listed last. Adding a folder needs no configuration. Within a family the
faces are ordered light→heavy using each face's own `OS/2` weight class, so
神龙新圆 lists L, R, M, DB, B, H, U; faces without weight metadata keep their
name order. This needs
`uharfbuzz` and `freetype-py` (both in `backend/requirements.txt`); `jieba` is also
required for smart wrapping. `freetype-py`
cannot open the Chinese font filenames on Windows, so faces are copied to an ASCII
name under the repo's `.state/cache/embed-v3/fonts/` before loading.

## Step 6: Organize (final output packaging)

`/organize` starts from `<workspace>/final/original/` and writes generated folders
next to it. Every step is independently runnable, and **Run all** chains them.
Compress, Split and Merge take an **Input** dropdown: Compress reads
`original/` or `transparency/`; Split reads `original/`, `transparency/` or
`compressed/`; Merge reads `original/`, `transparency/`, `compressed/` or
`censored/`. Only folders that actually contain images are listed, each with its
page count; the initial pick follows the priority order described below.

1. **Grayscale check** — samples RGB/RGBA pixels (all pixels, 1 in 3×3, or 1 in
   5×5) and flags pages where a configurable share (default 98%) of sampled pixels
   are within 10 of their RGB mean. It lists the candidates, then overwrites the
   confirmed files in place as true `L` images; the same ratio/sample settings are
   re-checked before conversion.
2. **Transparency** — reads `final/original/` and writes every page to
   `final/transparency/` as PNG. Pixels within the tolerance (default 10, measured
   as the largest per-channel distance) of the target colour — white or black —
   become alpha 0 and are painted that pure colour, so the page is transparent
   wherever the paper or line art was flat. JPG/BMP/WebP/TIFF inputs are converted;
   grayscale pages become `LA` and colour pages `RGBA`.
3. **Compress** — writes the selected input to `final/compressed/` as JPG or PNG.
   Choosing an output type resets the other options to that format's defaults:

   - **JPG** — quality 95, max size 3000 KB, pixel-area scale 1. The cap lowers
     quality in steps of 5 until the file fits; 0 disables it.
   - **PNG** — quality 100 (lossless), pixel-area scale 0.25. The max-size field is
     read-only and shows an estimate (largest input size × scale), because PNG is
     never re-encoded to hit a byte target: it is written once and shrinking comes
     from the pixel-area scale. Lower PNG qualities still quantise colour levels
     (100 → full colour, 95 → 201 levels ≈ 8.1M, 80 → 97 ≈ 913k, 60 → 37 ≈ 51k,
     20 → 5 = 125 colours), using a palette at ≤256 colours and a uniform colour
     grid above that; the encoder keeps the smallest of those and the untouched
     image, so a step never grows the file.

   The pixel-area scale applies to both formats (0.5 = half the pixels, each
   dimension × √0.5, aspect preserved). PNG preserves source transparency; the
   exact alpha channel survives with colour quantisation confined to the colour
   planes. Grayscale sources stay grayscale: `L` (and `P`/bilevel grayscale) yields
   a grayscale JPG or PNG, and `LA` stays `LA` in PNG while JPG output composites it
   onto white as `L`. A visually gray RGB page is left as RGB; run the grayscale
   check first if it should become `L`.
4. **Split** — reads the selected folder (`compressed/` when present, otherwise
   `original/`; any of `original/`, `transparency/` or `compressed/` is selectable).
   A pair such as `18.png` + `18c.png` (the extension may differ)
   writes the censored file as `18.png`/`18.jpg` and drops the uncensored one; all
   other images are copied unchanged to `final/censored/`. No pairs means no run.
5. **Merge** — reads the selected folder (`censored/` when valid, then
   `compressed/`, then `original/`). An API request that omits the source keeps the
   auto priority, including the rule that ignores a censored folder whose copies are
   stale or no longer match the current input.
   Page `01`/`01a` and every `x-y` spread (including `18-18`)
   are kept; the remaining consecutive runs are merged vertically into the target
   number of pages (default 18). Choose JPG (default) or PNG. PNG preserves alpha
   for kept pages and for a merged batch whenever any source page in that batch has
   alpha. The output type resets its own defaults the same way as compression:
   **JPG** = quality 95 with an optional 10240 KB cap (lowered in steps of 5 to
   fit), **PNG** = quality 100 with the cap disabled and its size field showing the
   estimate instead. Merged PNGs are encoded once and never degrade to meet a byte
   target, and a batch of transparent grayscale pages stays `LA` (only mixing in
   colour promotes it to `RGBA`), so merging does not inflate the files. Output is refused
   when the images already fit the target, or when the kept pages plus one batch
   per run cannot fit it. Overlapping numbered files are reported instead of guessed.

## Step 7: Upload (platform delivery)

`/upload` reads any folder under `<workspace>/final/` (original, transparency,
compressed, censored, merged), shows cached thumbnails, and uploads the selected
pages. The
**Exclude censored variants** checkbox hides names such as `32c.jpg` or `01ac.png`;
it uses the same `x`/`xc` rule as Step 6, so `02-04.jpg` is not treated as censored.
On `final/censored/` the censored file has already been renamed to the base name,
so the checkbox is only useful on `original/` and `compressed/`.

Bilibili is the first adapter:

- Credentials are the full `Cookie` header from a logged-in
  `member.bilibili.com` session. `SESSDATA` and `bili_jct` are required;
  `buvid3` is recommended. The value is stored in `.state/upload/bilibili.json`
  (gitignored), never in the workspace, and the status API returns cookie names
  only.
- Images are uploaded sequentially with a configurable pause (default 1.5 s) and
  retries on transient failures. Auth, CSRF and risk-control errors stop the batch.
- With **Create a draft column** enabled, the adapter creates a column draft with
  the uploaded images already inserted and returns an edit link; title, cover and
  publishing remain manual.

**Xiaohongshu** uses a browser handoff instead of the API. The creator note API
signs every request and creating a note means publishing it, so the utility drives
the real composer instead:

1. Opens Chrome (or Edge) with a persistent profile under
   `.state/browsers/xiaohongshu`.
2. Opens
   `https://creator.xiaohongshu.com/publish/publish?from=menu&target=image`.
3. Uploads up to 18 selected images into the page and waits for the upload to
   settle.
4. Leaves the window open: you fill the title/body/tags and click **发布**.

The first run needs a one-time QR login in that window; the profile is reused
afterwards. The utility never clicks Publish. `final/merged/` is exactly 18 files
in the sample workspace, so it is the natural source for a Xiaohongshu note;
selecting more than 18 is blocked. Playwright is a backend dependency and uses the
installed Chrome/Edge; if neither is installed, run
`..\.venv\Scripts\python.exe -m playwright install chromium`.

**E-Hentai** also uses a browser handoff because the upload site has no public
API. It creates an *unpublished* gallery and uploads every selected page into it:

1. Opens Chrome with a persistent profile under `.state/browsers/ehentai`; the
   manage page redirects to E-Hentai's login form on the first run. Log in once
   there; the profile is reused afterwards.
2. Opens `https://upld.e-hentai.org/managegallery?act=new`, fills the gallery
   title and category, accepts the TOS checkbox, and submits the first batch.
   That form creates the unpublished gallery (`ulgid`).
3. Appends the remaining batches (50 files or 200 MB per batch) from
   `managegallery?ulgid=...`, runs **Natural Sort**, and verifies the page list.
4. Leaves the manage page open: fill the Japanese title, tags, language and any
   other metadata, then click **Publish**. The utility never publishes.

The gallery title defaults to the workspace folder name and is editable in the
Upload page; the category defaults to Doujinshi. E-Hentai accepts JPG, PNG, GIF
and WebP with per-file limits of 20, 50, 10 and 20 MB and at most 2000 images per
gallery, so `final/compressed` is the safest source. The Chinese language tag is
preselected for scanlations; change it on the manage page if the upload is not a
Chinese translation.

If E-Hentai's login page blocks the handoff browser with a robot check, paste the
`Cookie` header from a logged-in `e-hentai.org` tab into the **Cookie fallback**
section on the Upload page. It is stored in `.state/upload/ehentai.json`
(gitignored) and injected into the handoff browser for `.e-hentai.org` before the
upload page opens, so the dedicated Playwright profile does not need to log in.

Probe the Bilibili API without the UI (it prints the login result and image URLs,
never the cookie):

```powershell
cd backend
..\.venv\Scripts\python.exe -m app.upload.probe --folder final/compressed --limit 1
```

Append `--endpoint cover` to test the article `upcover` endpoint instead of the
default `upload_bfs`, and `--draft-title "Title"` to create a draft.

## Step 2: Align & Crop

**Nothing is computed on load.** A page opens at angle `0` with the crop covering
the whole scan, exactly as scanned. You rotate/crop by hand, or ask for a proposal.

### Generating a proposal

**Generate this page** detects the paper sheet on the current page and applies one
of two size rules:

- `Any size` — keep the detected crop.
- `Fit to specified size` — Width/Height boxes plus **Use current page size**,
  which copies this page's crop size into them. Hand-crop one page, capture its
  size, then reuse it as the universal size for the rest.

- **Generate all pages** — detects every page, then unifies sizes according to:
  - `Individual size` — each page keeps its own detected crop.
  - `Pages 2 – n−1 same size` — interior pages share one size (the smallest of
    their detections); cover/back pages stay individual.
  - `All pages same size` — covers included.

Detection reads the sheet edges (robust line fit on a 1600 px proxy) and reports
warnings instead of guessing: page touching the scan border, irregular outline,
low confidence (e.g. a full-bleed cover). Those pages are meant to be finished by
hand — the filmstrip marks them with an amber dot.

### Manual control

- Rotation: numeric field (±0.001°), slider ±15°, ±0.1° nudges, ±90° turns.
  Changing the angle keeps the crop fixed on the same part of the page.
- Crop: drag anywhere **inside** the crop to move the box without changing its
  size; drag the corner/edge handles to resize, or type X/Y/Width/Height (arrow
  keys move it by 1 px). Guides show thirds; the area outside the crop is dimmed.
- Panning: **left-drag outside the crop** pans the viewport, and so do the middle
  mouse button and `Space`-drag.
- Reference line: **Shift + left-drag** draws a line along a printed edge or text
  baseline (the line is drawn in page coordinates, so the wheel still zooms while
  you drag). A toolbar shows how far the line is from horizontal/vertical;
  **Align** rotates the page by exactly that amount, choosing horizontal or
  vertical from the line's own orientation. `Esc` clears the line.
- Stretch: independent Scale X / Scale Y (aspect lock by default).
- Keyboard: `[` / `]` rotate by 0.01° (`Shift` = 0.001°), arrow keys nudge the crop
  by 1 px (`Shift` = 10 px), `Q` / `E` change page, `G` generate current page,
  `Ctrl+E` export all. Scroll to zoom; left-drag off the crop, middle- or
  `Space`-drag pans. The **?** button in the canvas corner (or `?`) lists every
  mouse and keyboard control.

### Export

Writes PNGs named after the sources into `cut/` (or whatever `outDir` is set to),
**keeping the scan's DPI** (these samples are 600 DPI). A `cut/_align.json`
manifest records angle, crop and scale per page for reproducibility.

If target files already exist, the UI asks for confirmation before overwriting —
nothing is overwritten silently.

## Architecture

```
frontend/  React 19 + TypeScript + Vite + Tailwind v4 + Konva (canvas editor)
backend/   FastAPI + OpenCV/Pillow, binds 127.0.0.1 only
```

- The browser never receives a full-resolution scan. Previews are cached JPEGs
  (320 / 1600 / 3200 px long edge) served from `<workspace>/.cache/preview`;
  full resolution is only decoded during export.
- Long work (50-page generate, export) runs in a job worker with progress polling,
  so the UI stays responsive. Measured on the 50-page sample: detection ≈ 0.4 s
  per page, export ≈ 0.5 s per page (~25 s for the set).
- The API refuses page ids it does not know and binds to loopback only; the
  workspace folder is the security boundary.

### API (step 2)

| Method | Path | Purpose |
| ------ | ---- | ------- |
| POST | `/api/dialog/pick-folder` | native Windows folder picker |
| POST | `/api/workspace/open` | open workspace, starts preview warming |
| GET | `/api/workspace` | current workspace + per-page transforms |
| GET | `/api/pages/{id}/preview?size=thumb\|mid\|hi` | cached proxy |
| PUT | `/api/pages` | persist transforms (autosave) |
| POST | `/api/align/generate` | `{scope, pageIds, sizePolicy, sizeMode, customSize}` |
| GET | `/api/output/status?pageIds=` | how many targets already exist |
| POST | `/api/align/export` | `{pageIds, overwrite}` |
| GET | `/api/translate/pages` | Step 4 page list and annotation status (requires `raw/`) |
| GET / PUT | `/api/translate/pages/{id}` | load or atomically save one page's annotations |
| GET | `/api/translate/pages/{id}/image?size=thumb\|mid\|hi` | cached `raw/` preview |
| GET | `/api/translate/export/status` | LabelPlus target paths (`translate/` and `raw/`) and whether either already exists |
| POST | `/api/translate/export/labelplus` | `{overwrite}` → writes `translate/labelplus.txt` plus an identical `raw/labelplus.txt` |
| GET | `/api/llm/status` | configured state, model name and `webSearch` capability (never the key) |
| POST | `/api/llm/test` | verify the Responses API connection |
| POST | `/api/translate/detect` | queue vision detection and page summaries |
| POST | `/api/translate/run` | queue text-only translation with previous-page context |
| POST | `/api/translate/pages/{id}/clear-ocr` | clear original text and OCR metadata; preserve boxes/translations |
| POST | `/api/translate/pages/{id}/ocr` | re-read one text region |
| GET | `/api/embed3/pages` | Step 5b page list and counts |
| GET / PUT | `/api/embed3/pages/{id}` | load or save fills, selection and text layers |
| GET | `/api/embed3/pages/{id}/source?size=` | cached source preview |
| GET | `/api/embed3/pages/{id}/preview?size=` | flattened raster preview with fills |
| POST | `/api/embed3/pages/{id}/selection` | `{selection}` → tinted overlay URL and coverage |
| GET | `/api/embed3/pages/{id}/selection/{hash}.png` | cached selection overlay |
| POST | `/api/embed3/pages/{id}/fill` | `{color, selection?}` → append a raster fill |
| POST | `/api/embed3/pages/{id}/fill-model` | `{model, selection?, seed?, prompt?, flatFill?, upsamplePrompt?}` → queue a local-model fill and store its patch |
| POST | `/api/embed3/pages/{id}/erase` | `{points, radius}` → append an erase stroke that restores the source pixels |
| GET | `/api/embed3/pages/{id}/raster-overlay?size=` | tinted PNG of the pixels the raster layer covers (erase tool) |
| GET | `/api/embed3/fonts` | fonts found under `.fonts/`, their subfolder category and features |
| GET | `/api/embed3/fonts/{id}/sample` | cached font sample PNG |
| POST | `/api/embed3/pages/{id}/texts/{layer}/render` | rasterise and cache one text layer |
| GET | `/api/embed3/pages/{id}/texts/{layer}.png` | cached text bitmap |
| POST | `/api/embed3/pages/{id}/import-texts` | `{fontId, lineHeight?, overwrite?, preview?}`; immutable smart-layout proposal, warnings and snapshot mask sources |
| POST | `/api/embed3/pages/{id}/import-texts/apply` | `{token, choices?, removeRaster?}`; atomically apply selected text and ready color/model cleanup (legacy `includeCleanup` supported) |
| POST | `/api/embed3/pages/{id}/import-texts/preview` | `{token, choices, showCleaned?, removeRaster?, selectedId?, original?, cleanupOpacity?}`; content-keyed preview plus per-entry cleanup states and proposed layers; never starts model inference |
| POST | `/api/embed3/pages/{id}/import-texts/generate` | `{token, choices, removeRaster?}`; queue cached model cleanup through the shared job progress/cancellation API |
| GET | `/api/embed3/import-preview/{key}.jpg` | content-keyed page preview, at most 1600 px long edge |
| GET | `/api/embed3/export/status` | which `embed-v3/` PNGs already exist, and how many unaccepted layers will be skipped |
| POST | `/api/embed3/export` | `{pageIds, overwrite}` → queue PNG export (accepted text only) |
| GET | `/api/embed3/labelplus/status` | LabelPlus target path and whether it already exists |
| POST | `/api/embed3/labelplus` | `{overwrite}` → write `embed-v3/labelplus.txt` with the unaccepted layers of every page that has them |
| GET | `/api/organize/info` | `final/` folder counts |
| GET | `/api/organize/grayscale` | scan `final/original/` for effective grayscale |
| POST | `/api/organize/grayscale/apply` | `{names}` → overwrite as grayscale |
| POST | `/api/organize/transparency` | `{tolerance, target: white\|black, overwrite}` → queue PNG output in `final/transparency/` |
| POST | `/api/organize/compress` | `{source, quality, maxKb, downscaleFactor, outputFormat, overwrite}` → queue JPG/PNG compression |
| GET / POST | `/api/organize/split` | inspect the `x`/`xc` plan (`?source=`) or run it |
| GET | `/api/organize/merge` | inspect the batch plan (`?target=&outputFormat=&source=`) |
| POST | `/api/organize/merge` | `{source, target, quality, maxKb, outputFormat, overwrite}` → queue merged JPG/PNG pages (maxKb 0 = uncapped) |
| POST | `/api/organize/run` | queue grayscale → transparency → compress → split → merge (per-phase sources, mergeQuality / mergeMaxKb / mergeOutputFormat) |
| GET | `/api/upload/platforms` | platform adapters and availability |
| GET / PUT / DELETE | `/api/upload/platforms/{id}/credentials` | status, save or clear cookies (values are never returned) |
| POST | `/api/upload/platforms/{id}/check` | verify the stored login (opens the browser for browser platforms) |
| GET | `/api/upload/platforms/{id}/browser` | browser-session status |
| POST | `/api/upload/platforms/{id}/browser/close` | close the handoff browser |
| GET | `/api/upload/folders` | `final/` folders with image counts and bytes |
| GET | `/api/upload/images?folder=&excludeCensored=` | image list with censored flags |
| GET | `/api/upload/image?path=&size=` | cached thumbnail |
| POST | `/api/upload/jobs` | queue an upload; poll with `/api/jobs/{id}` |
| GET / DELETE | `/api/jobs/{id}` | poll or cancel a job |
| GET | `/api/inpaint/status` | local text-removal model availability and defaults |
| POST | `/api/inpaint/remove` | fill a mask with `lama`, `aot`, `rorem`, `flux2` or `flux3` |
| POST | `/api/inpaint/unload` | release one or every inpainting model |

## Tests

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
```

Covers rotation-sign conventions (the detector must return the *correction*, not
the tilt), crop clamping, generate/export and overwrite behavior, plus Step 4
source discovery, sidecar round-trips, preview caching, annotation validation,
model-output validation, merge/edit preservation, prompt staleness, retries,
cancellation, token accounting and secret redaction. The Photoshop sidecar adds
source-resolution context planning, selection-only masks, all five local model
contracts, raw RGB/grayscale output, lazy availability, prompt defaults and error
mapping. Node tests use mocked Photoshop objects to check panel defaults/model
choices, settings migration, patch metadata/placement, and the pixel helpers;
they do not replace live UXP testing.
The local inpainting tests cover mask tiling/merging, core-only compositing,
the API contract, and the stable-diffusion.cpp command lines for RORem,
FLUX.2 Klein and FLUX.3 Image Klein.
Step 5b covers bubble flood fill with hole filling, selection union/subtraction,
replayable fills, local-model fills with stored patches, erase strokes that restore
the source, the erase-tool coverage tint, kind-aware import cleanup defaults,
preview-only cleanup opacity, the 70 % default raster layer, opaque raster export,
the 6 px import size
grid, source-centred smart
import with exact explicit line breaks, render-cache
invalidation, rotation around the top-centre anchor, border rings and flattened
PNG export. Step 6 covers grayscale detection/conversion, transparency with alpha
output, JPG/PNG compression and size caps, explicit input folders with counts,
`x`/`xc` pairing across extensions, split input priority, merge keep/run rules
(including `18-18` spreads), merge feasibility refusals, merge input priority, and
the full Run-all pipeline. Step 7 adds folder discovery, censored exclusion,
selection path safety, thumbnail caching, credential redaction, the Bilibili
adapter contract (auth, upload URL normalization, error mapping, draft creation),
and partial-result handling in the upload job. Xiaohongshu adds the browser-mode
registry metadata, the 18-image guard, the unsupported-format guard and the
browser-handoff result shape. E-Hentai adds the browser-mode registry metadata and
2000-image limit, category mapping, per-format size validation, batch splitting,
and title/category plumbing through the browser job.

## Known limitations

- Detection assumes the sheet is visible against a darker scanner background. A
  full-bleed cover (page 01 in the sample) is detected only roughly and is
  reported as low confidence.
- No perspective (corner) correction yet — the transform model is angle + crop +
  stretch. A 4-point warp can be added without breaking saved state.
- Undo/redo is not implemented; `Reset` restores the current page to the raw scan.
- Responses API compatibility depends on the configured service supporting the
  Responses API structured-output format and image input. No live provider calls
  are part of the automated test suite.
- Cancellation is cooperative between model calls; an in-flight HTTP request is
  allowed to finish. Pricing is not estimated from token counts.
- The Photoshop panel pastes through the selection's own pixel mask
  (`imaging.getSelection`), so freeform selections are honoured; the local models
  still regenerate the selection's whole bounding box and the result is clipped to
  the shape. A selection whose mask cannot be read falls back to a rectangular
  paste. Generative model runs can take several minutes; patch generation is a
  synchronous request with no mid-inference Cancel action. Live UXP verification
  of the migrated panel is left to the operator.
- Step 5b exports flattened PNG only: the text is rasterised and cannot be edited
  as type in Photoshop afterwards. Its cached previews/renders accumulate under
  `.cache/embed-v3/`; deleting that folder is always safe.
- Step 7's Bilibili adapter uses direct cookie requests. Bilibili risk control can
  reject them (`-352` / HTTP 412); refresh the cookie and retry, or use
  `python -m app.upload.probe` to isolate the failing call. Xiaohongshu runs through
  a headed browser and is limited to 18 images per note. E-Hentai also runs through
  a headed browser: it creates the unpublished gallery and uploads the pages, but
  metadata and publishing remain manual; per-file limits are JPG/WebP 20 MB, PNG
  50 MB, GIF 10 MB and at most 2000 images per gallery. If its login page blocks
  the handoff browser, use the cookie fallback.
