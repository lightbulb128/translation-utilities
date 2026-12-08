# AGENTS.md

Guidance for coding agents working in this repository. Human-facing docs live in
[README.md](README.md)  Edo not duplicate them here; this file carries what an
agent needs to act correctly and the project's living status.

**Keep this file current.** Whenever you finish (or start) meaningful work, update
[Status](#status): move items from TODO to Done, add new TODOs or ideas, and touch
the "Last updated" line. Before reporting a task as finished:

- [ ] `pytest -q` (backend) and `npm run build` (frontend) pass  Eor say why not
- [ ] Status reflects the change (Done / TODO), including anything deliberately deferred
- [ ] `Last updated` date refreshed

A task is not complete until this file matches reality.

Last updated: 2026-12-08 (`run.ps1 ps-plugin` launches the Photoshop sidecar)

Previous update: 2026-12-06 (history cleaned for open-sourcing: no sample scan,
no model weights, no `.env`, single public author identity)

Previous update: 2026-11-23 (Step 4 LabelPlus export also mirrors to `raw/`)

Older: 2026-11-21 (Photoshop installer writes BOM-free UTF-8; a BOM'd manifest
made UXP drop the panel)

## What this is

Local-only manga translation tooling (Japanese ↁEChinese, scan ↁEtranslated page).
A browser UI served from `http://127.0.0.1:8030` talks to a local Python service that
owns the pixel work and the filesystem, so saving writes straight to disk. The
workflow is split into independent pages, one per pipeline step:

| Step | Route | Input ↁEOutput | State |
| ---- | ----- | -------------- | ----- |
| 2 Align & Crop | `/align` | `scan/` ↁE`cut/` | implemented |
| 3 Clean | `/clean` | `cut/` ↁE`clean/` | out of scope |
| 4 Translate | `/translate` | `raw/` ↁE`translate/*.json` | local layout + OCR models, LLM translation |
| 5b Embed v3 | `/embed3` | `raw/` + `translate/` ↁE`embed-v3/*.png` | selection cleanup, cached text, PNG only |
| 6 Organize | `/organize` | `final/original/` ↁE`final/transparency/`, `final/compressed/`, `final/censored/`, `final/merged/` | grayscale check, transparency, JPG/PNG compression and merge, censor split, upload batching |
| 7 Upload | `/upload` | any `final/*/` folder ↁEplatform URLs + optional draft | Bilibili API + Xiaohongshu/E-Hentai browser handoffs |

`/` is an index page listing the five implemented tools in pipeline order. UI
chrome carries no step numbers (the numbering above is documentation only).

## Commands

```powershell
.\run.ps1 install             # backend + frontend + local AI deps; auto CUDA 12.8/CPU
.\run.ps1 build               # release frontend bundle (tsc -b && vite build) into frontend/dist
.\run.ps1 run --port 8030      # serve the built UI; rebuilds only when dist is missing
.\run.ps1 buildrun --port 8030 # build, then serve (build + run in one command)
.\run.ps1 dev --port 5173      # Vite UI; --api-port overrides server.port for API + proxy
.\run.ps1 download_models     # prefetch all vision/OCR and five inpainting models
.\run.ps1 ps-plugin            # Photoshop patch API sidecar (ps-plugin\start-server.ps1)

cd backend;  ..\.venv\Scripts\python.exe -m pytest -q     # backend regression tests
..\.venv\Scripts\python.exe -m pip install -r backend\requirements-vision.txt   # optional local models
..\.venv\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cu128 torch torchvision
cd backend;  ..\.venv\Scripts\python.exe -m app.bench_vision ..\page.png
cd backend;  ..\.venv\Scripts\python.exe -m app.probe_search --model kimi-k3   # does the profile really search?
cd backend;  ..\.venv\Scripts\python.exe -m app.inpaint --status
cd backend;  ..\.venv\Scripts\python.exe -m app.inpaint --model lama --download
cd backend;  ..\.venv\Scripts\python.exe -m app.inpaint --model lama --image page.png --mask mask.png --output clean.png
cd backend;  ..\.venv\Scripts\python.exe -m app.upload.probe --folder final/compressed --limit 1
..\.venv\Scripts\python.exe -m playwright install chromium  # only if Chrome/Edge is absent
..\.venv\Scripts\python.exe rename_scan.py <folder> [--apply]  # reorder r0001.. scans (dry run by default)
.\ps-plugin\start-server.ps1                             # reuse backend or start patch API on server.port (8030)
cd backend; ..\.venv\Scripts\python.exe -m app.config     # validate private root config.json
cd ps-plugin; node --test "test/*.test.js"               # pixel helpers + mocked panel contract
cd frontend; npm run build                                # tsc -b && vite build
cd frontend; npx oxlint src                               # lint
```

Python lives in the repo-root `.venv` (3.13); deps in `backend/requirements*.txt`.
Node 22 / npm 10.

## Layout

```
backend/app/
  main.py      FastAPI routes + static SPA fallback (serves ../frontend/dist)
  models.py    pydantic request/response models (the API contract)
  config.py    validated private config.json, shared paths/device/server defaults
  llm.py       configured model profiles and Responses API provider
  translate.py vision detection, text translation, OCR and merge policies
  labelplus.py LabelPlus .txt export (relative coordinates, label groups)
  geometry.py  rotation/crop math  Ethe single source of truth for frame sizes
  detect.py    sheet segmentation + edge-angle detection (returns a correction)
  imaging.py   decode / rotate+crop+scale / PNG encode
  vision/      local Step 4 models: registry.py (options/status/lazy getters),
               layout.py (Koharu RF-DETR Seg 2XL), ocr.py (Baberu ONNX, manga-ocr),
               reading_order.py (panels + columns, dedupe), config.py (.models dir,
               device, detection long edge)
  inpaint/     local text removal shared by the API and the Photoshop handoff:
               registry.py (lama/aot/rorem/flux2/flux3 options and lazy loading),
               pipeline.py (512 px mask tiling + 128 px context, core-only
               compositing), torch_models.py (LaMa FFC and AOT ports),
               sd_cpp.py (RORem/FLUX.2/FLUX.3 through stable-diffusion.cpp),
               sd_server.py (resident FLUX.2/FLUX.3 server, shared per machine),
               flux3.py (AnyPaint gray-reference crop + selection-bounded composite),
               download.py (weights and the pinned sd-cli/sd-server runtime)
  inpaint_api.py  /api/inpaint status, remove and unload routes
  workspace.py pages, cut/project.json Align & Crop state, preview cache
  translate_store.py raw/ discovery, translate/*.json sidecars and image proxies
  organize.py  step 6 final/ grayscale, JPG/PNG compression and merge, censor split, batching
  overview.py  index-page input summary (read-only folder counts per phase)
  upload/      step 7 platform adapters: base, credentials, selection, bilibili,
               xiaohongshu, browser (Playwright handoff)
  upload_api.py   step 7 /api/upload routes (router mounted by main.py)
  embed3/       step 5b: fonts.py (inventory/faces), text.py (HarfBuzz layout),
               review.py (editable import resolution, mask/model cache and jobs),
               generate.py (shared accelerator lock + effective inpaint options),
               raster.py (selections/fills/erase replay), store.py (documents/caches),
               render.py (flatten + PNG export), smart.py (source analysis,
               segmented wrapping and font-metric fitting),
               labelplus.py (unaccepted-text export)
  embed3_api.py   step 5b /api/embed3 routes (router mounted by main.py)
  patch_api.py Photoshop sidecar: shared inpaint model status, crop plan + raw patch
  jobs.py      in-process ThreadPoolExecutor job runner (polled by the UI)
frontend/src/
  App.tsx      route switch (/ and tool pages), sets document.title
  pages/       HomePage (index, workspace picker, per-tool input summary), AlignPage, TranslatePage, Embed3Page, OrganizePage and UploadPage
  components/  CanvasEditor (Konva), Inspector (right panel), TopBar, Filmstrip…
               Embed3Canvas/Embed3Sidebar/Embed3TextInspector/Embed3FontPicker…
               JobBar (shared job strip under the top bar), ConfirmAction
               TranslateLeftPanel (Step 4 page info, AI actions, work/page
               context), TranslateControls (Step 4 AI actions), TranslateInspector
               (Step 4 region list + editor)
               OrganizeLanding (step 6 workspace opener), UploadLanding (step 7)
  store.ts     zustand: workspace state, autosave, job polling, generate options
  api.ts       typed fetch wrappers  Emirror changes here with models.py
```

```
ps-plugin/     Photoshop UXP panel for shared LaMa/AOT/RORem/FLUX.2/FLUX.3 removal (README there)
  manifest.json   UXP manifest v5: panel entrypoint + loopback network permission
  index.html      panel shell + the confirmation dialog
  main.js         selection -> /api/patch/plan -> /api/patch/remove -> new layer
  lib/pixels.js   base64, alpha feathering; unit-tested with node --test
  test/           node --test pixel helpers and mocked panel/API tests (not live UXP)
  start-server.ps1  reuses main backend or runs patch_api.py on config server.port
  install.ps1     copies the panel to %APPDATA%\Adobe\UXP\Plugins\External (no UDT)
  dist/           packaged .ccx output (gitignored)
```

Workspace on disk: `scan/` (never modified), `cut/` (step 2 output +
`_align.json`), `raw/` (Step 4 source; the only thing written there is the
exported `labelplus.txt` copy), `translate/*.json` (manual
annotation sidecars), `translate/_work-context.json` (work-wide summary),
`embed-v3/<page>.json` (step 5b fills, selection, text) +
`embed-v3/<page>.png` (step 5b export), `final/original/` (step 6 finished pages),
`final/compressed|censored|merged/` (step 6 generated output; also step 7 input),
`cut/project.json` (Step 2 settings/transforms), `.cache/` (JPEG proxies, rendered text and
step 7 thumbnails). Step 5b fonts come from the repo-root `.fonts/` tree and its
caches live in the repo's `.state/cache/embed-v3/`; workspace-specific page
caches remain under `<workspace>/.cache/`. Platform credentials live in the repo's
`.state/upload/`, never inside the workspace.

## Conventions that are easy to get wrong

- **Angle convention.** `PageTransform.angle` is the *correction* applied by
  `cv2.getRotationMatrix2D`  Epositive rotates content counter-clockwise. The
  detector returns the correction, not the observed tilt (a regression test guards
  this). The canvas draws the page with Konva `rotation={-angle}` because Konva's
  positive angle is clockwise.
- **Frame size.** After rotation the frame is the axis-aligned bounding box:
  `rotated_size(angle, w, h)` in Python, `rotatedSize()` in TS. They must agree;
  crop rects are expressed in that frame.
- **Align canvas gestures.** Left-drag inside the crop moves it (size unchanged,
  clamped to the frame); left-drag outside the crop, middle-drag and `Space`-drag
  pan; `Shift`+left-drag draws the reference line. Moving commits the crop on
  every mousemove so the dim masks and third guides follow the box. The pan and
  move handlers only start when the Konva target is the Stage itself, so
  transformer anchors keep resizing the crop; keep that guard when changing the
  tool.
- **Never send full-resolution scans to the browser.** Serve `/api/pages/{id}/preview`
  (320 / 1600 / 3200 px long edge). Full resolution is only decoded during export.
- Step 4 reads **only** `<workspace>/raw/`; it has no fallback to `scan/` or
  `cut/`. Source-empty returns a 409 with an empty detail. Its previews are
  separately cached under `.cache/translate/`; annotation boxes use original
  source-pixel coordinates and sidecars are atomically replaced.
- **Step 4 is three phases: detect, OCR, translate.** Each phase runs for the
  current page or every page (`/api/translate/detect`, `/api/translate/ocr`,
  `/api/translate/run`) and each has its own model choice. OCR and translation
  expose both **Rewrite all** and **Fill empty** for each scope; detection keeps a
  single action per scope. Detection default is the
  local Koharu RF-DETR layout model; OCR default is Baberu; translation uses
  `config.json`'s `llm.profiles`. The vision LLM stays selectable as `llm` for detection and OCR.
  Rewrite runs go through a confirm dialog that states how many pages/regions will
  be rewritten; fill-empty runs never prompt. Human-added or edited regions, text
  and locked translations are always preserved (`origin == "human"` / `edited`).
- **OCR and translation instruction text is operator-editable; the payload is
  not.** The built-in wording lives in `translate.DEFAULT_OCR_PROMPT` /
  `DEFAULT_TRANSLATE_PROMPT` and is served by `GET /api/translate/prompts` so the
  dialog can restore it. Requests carry an optional `prompt` (blank = default);
  the backend still appends the OCR crop image and output schema, and the work
  context, page name and target regions for translation. Keep the defaults in
  `translate.py`, not the frontend, and never let an override drop the appended
  data. The OCR prompt row is shown only when the OCR model is `llm`, because the
  local recognizers take no prompt. Overrides are remembered in `localStorage`
  (`translate.prompt.translation` / `.ocr`) and restored back to the backend
  default only through **Restore default** plus **OK** (or by editing the text to
  match the default), which clears the stored key.
- **The layout model gives boxes, not text.** Koharu returns `text`,
  `onomatopoeia`, `bubble` and `panel` boxes with masks. Kind comes from the bubble
  masks (`bubble` coverage ≥ 60 % of the box), reading order from
  `vision/reading_order.py` (panel rows top→bottom, panels right→left, columns
  inside a panel), text direction from the crop aspect ratio, and there is no page
  summary (work context is manual now). Never reintroduce a per-page summary field
  into the detection schema for the local path; `TranslatePageDoc.summary` stays a
  human-editable note.
- **Detection masks are persisted, at detection resolution.** Every detection run
  writes one union 1-bit PNG per class — `translate/masks/<page>.text.png` (text +
  onomatopoeia), `.bubble.png`, `.panel.png` — and records
  `TranslatePageDoc.masks[kind] = {file, width, height}`. They are the detector's
  working size (`vision.detectionMaxSide`, e.g. 1085×1600 for a 4092×6037 page), not
  source pixels: upscale + dilate before using them as an inpaint mask, and never
  treat them as a precise glyph cutout. `clear-detection` deletes the files and the
  record. Serve them through `/api/translate/pages/{id}/mask?kind=`, and remember
  the content-stamp rule: consumers must append `?v=<sourceVersion>` (see
  `api.translateMaskUrl`), because the route sets a one-year cache header.
  Koharu also preserves content-keyed per-instance masks in that directory:
  `TranslateBubble.detection` records the source stamp, original box, score,
  text-mask asset and containing balloon-mask asset. Identity survives reading
  order changes; multiple entries may share a balloon. Step 5b uses these instance
  associations, not union masks; moved boxes or stale sources must not reuse them.
  Clearing detection clears the associations and instance files, including on
  retained human-edited entries. Already accepted Embed v3 masks are independent.
  New detections also populate plural `textMasks`/`bubbleMasks`; consumers accept
  both legacy singular assets and multiple related instances. The entry's box is
  always available as a derived rectangle selection, not another stored PNG.
- **Local models are optional and lazily loaded.** `backend/app/vision/` must not
  import torch/onnxruntime at module import time — `registry.py` reports
  availability with `importlib.util.find_spec` and only `_ensure()` imports the
  heavy stack, so `pytest` and the base app work without them. Weights live in
  `.models/` (gitignored, `localModels.directory` overrides), download on first use, and
  detection runs at `vision.detectionMaxSide` (default 1600) so instance masks stay
  small. Baberu OCR is CPU-only on purpose: the CUDA onnxruntime provider needs
  cuDNN, and 0.8 s/crop on CPU is enough for a page.
- **One private configuration input.** `backend/app/config.py` validates the root
  `config.json` (example: `config.example.json`); missing sections/file use defaults,
  invalid values and unknown fields raise redacted `ConfigError`s. Never echo raw
  validation inputs, endpoints or keys. All entry points share this loader; there
  is no `.env`, `models.json` or ComfyUI configuration fallback. Relative paths
  resolve against the configuration directory. `localModels.directory` and
  `.device` are shared by vision/inpainting. `server.port` (8030) is shared by
  production, development API and Photoshop; `server.devPort` (5173) is the
  browser UI. CLI flags override defaults. `python -m app.config --server`
  prints only public server settings for PowerShell/Vite/the plugin installer.
  Never bundle the private file or copy it to the plugin. Keep UI preferences,
  upload credentials, browser profiles and workspace documents separate.
- Step 4 model settings come from `config.json`'s `llm.profiles`, keyed by profile
  id with `model`, `endpoint`, and `api_key` strings. Never log or expose
  endpoints or secret values; status responses may expose only profile ids and
  model names. Requests specify the selected profile id. The JPEG proxy sent to
  vision detection defaults to 1920 px / quality 80 from `llm.image`
  (`maxSide`, `quality`; reread for new requests), and an
  optional per-profile `image` block (`maxSide`, `quality`) overrides it. Original
  scans are never uploaded. An optional per-profile `additional_parameters` object
  is copied verbatim into every Responses request (`model`/`input` stay app-owned,
  `text` is merged so `format` survives, `stream: false` disables SSE).
- **Web search is per-profile and verified, never assumed.** A profile's
  `webSearch` block (`enabled`, free-form `tool`, optional `maxUses`,
  `instruction`) appends the tool to `tools` and a background-only clause to the
  prompt: search facts, never existing translations, and never put links or web
  text in the output.
Provider support diverges badly — Doubao/Qwen search and
  report sources, Kimi searches but may emit its tool call as
  `<|open|>tools…` text, and DeepSeek accepts `tools` then silently ignores it.
So the provider tracks `LLMReply.search_used` (a `web_search_call` in the output)
and latches `_search_ignored` for the instance once the tool is rejected (400/422)
*or* accepted without a call, then retries without it; this is why the prompt
  clause and `tools` must not be re-added per request from the status flags.
Citations are parsed out of `action.sources` and `output_text.annotations` into
`LLMReply.citations`; `_response_text` ignores non-message items so reasoning and
search commentary never leak into the parsed answer.
`python -m app.probe_search` is the
  only way to know a provider really searches; it reports `searched` /
  `TOOL-IGNORED` and exits non-zero when every profile fails.
`/api/llm/status`
  carries `webSearch` per profile (shown as `· web search` in the model dropdown),
  which is capability metadata, not proof of support.
Search is per request, so it
  costs latency and tokens on every page — not a default for batch translation.
- Step 4 LLM responses are archived under the workspace `.cache/llm/`; per-page
  and work-wide usage totals count returned token usage, including invalid output.
  Reload the page document after model calls before merging to preserve edits made
  while the request was in flight.
- **Structured output is prompt-enforced, not API-enforced.** `text.format` is
  advisory (DeepSeek/MiniMax ignore it), so every schema request appends a
  `<result>...</result>` instruction, a small example and the JSON schema to the
  prompt; the parser reads the last `<result>` block and tolerates fences, prose,
  concatenated objects and key aliases (`regions`/`boxes`, `bbox`, `location`).
  Responses stream by default (SSE) and update `job.stream` with estimated tokens
  and whether `<result>` has arrived; `stream: true` rejection (400/422) falls
  back to a buffered request.
- **No silent overwrites.** `POST /api/align/export` refuses when targets exist unless
  `overwrite: true`, and the UI must confirm first (`ConfirmOverwrite`).
- **Step 5b is selection-first, not tool-first.** `/embed3` keeps a background
  (source), one raster edit layer, and separate text layers. The layer list lives
  in the left panel; the right panel holds the selection tools and the text
  settings. The text settings never disappear: with no text layer selected they
  edit the default style used by `New text`; smart import uses only its font. Bubble and
  rectangle
  selections union (Alt subtracts) and `Fill` paints the *current* selection with
  the sampled/chosen colour or one of the five local models; the
  selection survives a fill until `Deselect`. A model fill is a job that writes an
  immutable RGBA patch (see the raster-layer bullet). The fifth tool, `Erase`,
  brushes the raster layer back to the source: while it is active the canvas tints
  the replayed coverage mask (`/api/embed3/pages/{id}/raster-overlay`), and each
  stroke is an `Embed3FillOp` with `erase: true` plus an immutable mask asset.
  Fills are stored as a replayable op
  log (`embed-v3/<page>.json`), so undo/redo and a reloaded page rebuild the same
  pixels without storing a full-page layer. Never write a selection directly into
  the source scan. The raster layer carries `rasterOpacity` (default 0.7 for new
  documents, existing documents keep their value), which
  blends the finished fill layer over the source when previewing. `render.export_page`
  forces `rasterOpacity` to 1 on a copy, so PNG export is always fully opaque no
  matter what the editor shows.
- **Step 5b hotkeys** (ignored while a text field has focus): `A` selects the
  select/move tool, `W`/`M`/`T` select the
  bubble/rectangle/text tools, `E`/`5` the eraser, `1`–`5` stay as tool aliases,
  `L` cycles raster opacity 100 → 70 → 0 (one history entry per burst), `D`
  deselects the focused text layer first and otherwise clears the mask selection,
  and `0`
  zooms the canvas to 100 % document pixels (`Embed3Canvas` zoomToken/zoomScale).
  With a text layer selected, `Z` toggles vertical/horizontal and `+`/`-` step the
  font size by 6 px snapped to multiples of 6 (`stepFontSize`, 800 ms history
  throttle); arrows nudge and Delete removes the layer.
- **Step 5b selection latency depends on three caches.** A click re-sends the whole
  accumulated selection, so without help every click re-flood-filled every bubble.
  `Embed3Store.composite_array` memoises the decoded page with its fills replayed
  (keyed by source stamp + fills signature, last 2 pages, ~77 MB each) and
  `Embed3Store.selection_mask` reuses the previous accumulated mask when the new
  operation list is that list plus one op (undo/another page/changed raster falls
  back to a full rebuild, last 2 pages, ~25 MB each). `raster.bubble_mask` also
  fills holes and grows only inside the selection's bounding box,
  `raster.fill_array` blends the layer opacity with `cv2.addWeighted`, and
  `raster.overlay_from_mask` writes the tint per plane instead of fancy-indexing
  (90 ms → 12 ms on a full page). Selection overlay PNGs are written next to a
  `.json` stats sidecar so a repeated request
  (page reload, undo) returns coverage without rasterising anything. Do not go back
  to replaying every fill or re-rasterising every bubble operation on each click.
- **Step 5b text is rasterised and cached.** Fonts are read recursively from the
  repo-root `.fonts/` tree and grouped by subfolder: `.fonts/<category>/<face>`
  becomes `FontInfo.category` (`""` for root files), the only hierarchy the
  picker supports. Faces are ordered by category, then family, then their own
  `OS/2.usWeightClass`, then name (`fonts._sort_key`) — so a family's variants
  read light→heavy (神龙新圆 L, R, M, DB, B, H, U; 神龙明宋 L, R, M, B, EB, H, EH,
  U). The weight class is only comparable inside one family (神龙明宋 B-S is 550
  but 神龙新圆 B-S is 700), and nothing is inferred from the style token in the
  name: faces without weight metadata keep their name order after the weighted
  ones. Never sort by rendered ink coverage — it contradicts the metadata (神龙新圆
  U-JJ is 900 but has less ink than H-S). `Embed3FontDialog` previews every face
  with the same fixed horizontal `样例文字` sample; the first open costs ~3 s
  while the server renders and caches 27 samples, later opens are instant. HarfBuzz shapes (vertical `vert`/`vrt2`, optional
  `liga`/`dlig`) and FreeType rasterises; `embed3/text.py` is the single layout
  source for the editor and the PNG export. A layer's cached bitmap key covers
  text, font file stamp, size, colour, orientation, rotation, features, spacing and
  border rings; any change marks it `needRender` and the editor re-renders it after
  a ~300 ms debounce (there is no manual Render button; *Render pending* in the top
  bar retries layers whose render failed). Dragging draws the cached bitmap
  at ~45 % opacity and never re-renders. Imported translations keep explicit typed
  line breaks. `smart.py` infers direction, scale, small rotation and
  colour from source pixels for inside-balloon text only, then uses local jieba
  segmentation, punctuation
  penalties and the actual font metrics to wrap and fit the translation. Leading is
  never inferred from the source: smart import inherits the operator's line-height
  setting from the text style panel (`Embed3ImportRequest.lineHeight`, default
  1.2 em). The source size comes from projection bands, which measure glyph *ink*,
  so it is divided by `INK_TO_EM` (0.88, the median across the installed CJK
  faces) to get the em; it is an upper bound the fit may only shrink, and after the
  first fit the size is bisected back up to the largest value whose ink stays
  inside the balloon. The reported size — analyzed or box-fitted — is finally
  snapped down to a multiple of 6 px (`smart.snap_font_size`, `SIZE_STEP = 6`),
  matching the editor's `+`/`-` grid and never growing text past the fit. Text
  uses a thinner inset (0.1 em) than the cleanup fill
  (0.25 em). Placement
  favours the original text centre while checking ink against the safe balloon
  interior (box fallback). Never inherit operator size, colour, orientation,
  rotation, spacing, ligatures or borders during import.
  Outside-balloon entries use plain text with existing newlines, black/no rotation
  and aspect-ratio orientation plus actual-font box fitting. No segmentation or
  source-pixel typography analysis is run for these entries by default. Review
  can explicitly enable cached, box-constrained analysis for outside text.
- **Step 5b smart import is preview/apply.** Import previews do not save proposed
  text or fills. They show at most 1600 px previews, per-entry import/analyzed-style/
  cleanup choices with All/None controls, and specific warnings. Apply validates
  complete nonduplicated choice IDs plus source, font, translation snapshot and embedding
  document before an atomic write; the UI blocks competing edits while reviewing
  and records the apply in undo history. Existing layers are skipped unless the
  operator explicitly requests re-layout, which replaces typography and position.
  Basic and inside-analyzed layers are rendered when preparing a proposal;
  outside analysis is opt-in and cached independently of cleanup. Preview/apply
  never runs a cleanup model. Suggested color cleanup repaints the *balloon interior*, not the detected text mask (which
  routinely stops short of the last glyphs): the fill is the balloon mask eroded
  by a quarter of the inferred font size, so the outline and its immediate margin
  survive, and inside a shared balloon it is clipped to the entry's own box. The
  interior must be explained by paper and lettering alone; tone, shading or
  artwork inside the balloon declines the cleanup. Cleanup also cannot overlap
  another entry's box. Missing/unsafe balloon masks disable the suggestion, but
  review permits explicit text/balloon/box masks with growth and a clearing mode.
  The background colour is the modal colour of the balloon interior, so a short
  text mask cannot skew it. Suggested cleanup is proposed even when the page
  already has raster fills: the dialog's **Remove old rasterized edits** switch
  (`removeRaster`) clears the page's fill history before applying, and without it
  the new fills are appended so they paint over the old ones. The preview always
  shows the result of the current switch.
  The dialog's Preview menu has exactly three modes: **Original scan**, **Cleaned
  result 70 % opaque + proposed text** (default) and **Cleaned result 100 % opaque +
  proposed text**; the client sends `showCleaned` plus `cleanupOpacity`
  (0.7/1.0), and `ImportReview.preview` applies it to the previewed document only.
  The in-flight indicator is a spinner beside the dialog title, never text inside
  the header paragraph, so the header height cannot change. The API still supports
  the union-tinted mask view (`showCleaned: false`); tint never changes persisted
  fills or exports. The
  preview dialog fills the viewport and its image pans and zooms independently of
  the editor (wheel, drag, double-click, `+`/`-`/`0`), so small lettering can be
  inspected before applying.
  `embed3/review.py` resolves immutable proposals plus editable choices. Inside-
  balloon entries default to the proposed colour cleanup, outside entries to None;
  modes are color/lama/aot/rorem/flux2/flux3 for inside and outside
  entries. Only the explicit `/import-texts/generate` job runs `inpaint.remove_mask`.
  Results are keyed by exact input pixels, snapshot mask/placement, model/runtime
  stamps and effective options, including resolved seed. All jobs use the same
  pre-import raster layer at opacity 1; `removeRaster` drops old edits first.
  Apply rejects pending results and rechecks source/font/translation/detection
  mask stamps/document before writing. Cancellation is cooperative between
  regions and immediately after inference, before publishing a result.
  Review choices are session-local; no resumable route is implemented.
- **Step 5b cleanup stays on one raster layer.** Mask selections reference immutable
  SHA-256 assets under `embed-v3/masks/`, not disposable caches or live translation
  masks. Fill replay, preview, export and prefix-cached selections all use the same
  asset loader. Each fill can be hidden or deleted from the history list.
  `raster.replay` returns the composited pixels plus the coverage mask; erase fills
  restore source pixels under their selection and clear that coverage, in order.
  Model fills (editor `fill-model` jobs and import cleanup) carry an immutable RGBA
  patch under `embed-v3/patches/` and
  its placement/model/seed. Replay validates assets, writes only alpha-selected
  pixels, and applies raster opacity once after all edits. Never store accepted
  pixels only in `.cache/` or run inference during replay, undo/redo or export.
  `embed3/generate.py` owns the single accelerator lock and the effective model
  options; editor fills and import cleanup must not run inference concurrently.
  The erase-tool coverage overlay is cached in `.cache/embed-v3/raster/` and
  `Embed3PageDoc.rasterVersion` is derived from source and fills/opacity, never
  trusted from the client or persisted. Raster-preview URLs include it so a reload
  cannot reuse pre-cleanup pixels when the local preview counter resets.
- **Step 5b selection sources are not raster layers.** `Embed3TextLayer.selections`
  snapshots bbox/text/balloon/cleanup sources under each imported text. The bbox is
  a rectangle; mask sources reference independent immutable assets. The layer list
  has one global user selection and child mask entries. Browsing a source changes
  only temporary UI state; no autosave or undo entry. Fill passes `preserveSelection`
  so the global selection survives. The first add/subtract copies the active mask
  into the global selection, or the explicit Copy action does so. Undo/redo/page
  switching clears temporary selection state; deleting a parent never deletes fills.
- **Step 5b rotation is around the top-centre.** `_rotate_about_top_centre` returns
  the anchor offset inside the rotated bitmap; both the editor and the exporter
  place the bitmap with `anchorX - anchorOffsetX`, `y - anchorOffsetY`. Do not use
  Pillow's plain `rotate(expand=True)` for text: it pivots around the centre and
  makes rotated blocks drift away from their anchor.
- **Step 5b border rings are fixed document pixels**, outermost first. They are
  drawn with a distance transform so multiple rings stay crisp; they are not
  em-relative.
- **Step 5b exports flattened PNG only**, to `embed-v3/<page>.png`; there is no
  PSD path in this tool. Grayscale scans stay `L` and text/ring colours are
  desaturated. `.cache/embed-v3/` is disposable (previews, selection overlays,
  text renders, font copies).
- **Step 5b text must be accepted to be exported.** `Embed3TextLayer.accepted`
  defaults to `false` (migrated documents included): the canvas draws every layer's
  box — orange dashed while unaccepted, blue solid once accepted (2 px, 4 px for
  the selected layer) — and the layer list shows ✕, while the
  selected layer carries a round 40 px toggle at its top-right corner that shows
  ✕ unaccepted and ✓ accepted. PNG export
  (`render.flatten(..., accepted_only=True)`) bakes background + raster fills +
  accepted visible text only; editor and smart-import previews composite
  everything. `embed-v3/labelplus.txt` carries every visible unaccepted layer of
  every page that has at least one, in reading order (rows top→bottom, then
  right→left), with the top-centre anchor as page fractions and group 1 when
  `bubbleId` is set (else 2).
  PNG + LabelPlus are the handoff for a later PSD pass. Toggling is a normal
  document edit (autosave + undo); `export_status.unaccepted` drives the warning.
- **Step 6 starts from `final/original/`.** Its generated folders are
  `final/transparency/`, `final/compressed/`, `final/censored/` and
  `final/merged/`; every generated folder is replaced only after UI confirmation.
  Transparency reads `original/` and writes PNGs, clearing alpha to 0 and painting
  the pure target colour for pixels within `tolerance` (per-channel maximum) of
  white or black; grayscale pages become `LA`, other inputs `RGBA`. Compress reads
  `original/`/`transparency/`, Split reads `original/`/`transparency/`/`compressed/`
  and Merge reads those plus `censored/`. The UI lists only folders that contain
  images (with counts) and always sends an explicit source; an API request that
  omits it keeps the legacy priority.
  Compression and merge can output JPG or PNG. Compression uses a configurable
  pixel-area scale (default 1; 0.5 means each dimension is scaled by √0.5), with PNG
  retaining source alpha. Switching the output type resets that step's options:
  JPG → quality 95 / 3000 KB cap / scale 1, PNG → quality 100 / scale 0.25. Only
  JPG applies a size cap (quality steps of 5); **PNG is encoded once and never
  degraded to hit a byte target** — shrinking comes from the scale, and the UI's
  size field is a read-only estimate (`largestBytes × scale`). PNG quality still
  picks colour levels per channel (`png_levels`: 100 = full colour, else
  round(2^(1+7q/100)) levels, so 95 → 201 ≈ 8.1M colours rather than a
  256-colour cliff; `png_colours` = levels³) but only the explicit setting uses it.
  `_png_candidates` offers a uniform colour grid, a palette PNG when ≤256 colours,
  and (near the top) the untouched image; the saver keeps the smallest, which
  avoids the palette-with-exact-alpha encoding exploding on noisy transparent
  pages. Transparency keeps an exact alpha channel while only colour planes are
  quantised, so it never leaks or degrades. Compression preserves grayscale
  (`_is_grayscale`): `L`, `1`, 16-bit and grayscale-palette sources produce `L`
  JPG/PNG, `LA` stays `LA` for PNG and composites onto white as `L` for JPG, and
  merged batches use an `LA` canvas when every source page is grayscale and any has
  alpha (`L` when none does, `RGBA`/`RGB` once colour appears). Never widen an `LA`
  page to `RGBA` — that doubles the channels and made a transparent grayscale merge
  roughly twice its source. Never infer grayscale from RGB pixels — the grayscale
  phase owns that decision. Merged PNG pages preserve alpha if any input for that result has alpha.
  Grayscale scanning samples pixels
  (all, 1 in 3×3, or 1 in 5×5) with a frontend-configurable ratio (default 98%,
  per-channel tolerance 10) and conversion overwrites the original file in place
  only after re-checking with the same settings. Split prefers
  `compressed/` over `original/` and pairs an `x` file with `xc` regardless of
  extension. Merge prefers `censored/` → `compressed/` → `original/` but ignores
  a censored folder that no longer matches the current split input or whose
  copies are older than their sources; it keeps `01`/`01a` and every `x-y` spread
  (including `18-18`), merges consecutive runs
  into exactly the target count, and refuses when the images already fit or the
  kept pages plus one batch per run cannot fit. Uneven batches absorb their
  extra page at the end of the run, so later pages carry the heavier merges
  (`02-03`, `04-06`, `07-09`, not `02-04`, `05-07`, `08-09`). Merged outputs use their own
  quality setting and an optional size cap (10 MB by default, toggleable off);
  the cap lowers quality in steps of 5 like compression. Overlapping numbered
  files are reported as conflicts instead of guessed.
- **Step 7 reads `final/` only.** The uploader lists any subfolder under
  `<workspace>/final/`; it never reads `scan/`, `cut/` or `raw/`. Censored
  exclusion reuses `organize._split_stem`, so `32c.jpg` / `01ac.png` are hidden
  while `02-04.jpg` stays. Thumbnails are cached under `.cache/upload/`; never
  serve the full-resolution pages to the browser.
- **Platform credentials live outside the workspace.** They are stored in
  `.state/upload/<platform>.json` (gitignored), never in the workspace, never
  logged and never returned by an API (status returns cookie names only).
  Bilibili needs `SESSDATA` + `bili_jct` (CSRF) and benefits from `buvid3`; the
  adapter sends member Origin/Referer headers, uploads sequentially with a delay,
  and treats `-101` (login), `-111` (CSRF) and `-352`/HTTP 412 (risk control) as
  fatal. The default image endpoint is `x/dynamic/feed/draw/upload_bfs`; the
  article `upcover` endpoint is available through
  `python -m app.upload.probe --endpoint cover`. Draft creation posts the uploaded
  `<img>` HTML to `x/article/creative/draft/addupdate`; publishing stays manual.
- **Xiaohongshu is a browser handoff, not an API adapter.** Playwright launches the
  installed Chrome/Edge with a persistent profile in
  `.state/browsers/xiaohongshu` (one-time QR login, reused afterwards), opens
  `/publish/publish?from=menu&target=image`, sets the image file input, waits for
  the title field and for `上传中` to clear, and leaves the window open. The utility
  never clicks 发布. Max 18 images per note; the API blocks more. `playwright` is a
  backend dependency but no browser download is needed when Chrome/Edge exists.
- **E-Hentai is also a browser handoff, and it creates the gallery.** There is no
  public upload API; `upld.e-hentai.org/managegallery?act=new` creates the
  unpublished gallery with the first batch (`#uploadfiles`, `#uploadbutton`,
  `#gname_en`, `#category`, `#tos`), later batches append from
  `managegallery?ulgid=<id>`, and `#reorder_select=natural` fixes the page order.
  The `ulgid` is parsed from the post-upload URL or `#uploadform` action. Login is
  detected by the presence of `a[href*="managegallery?act=new"]` on `/manage`;
  the profile lives in `.state/browsers/ehentai`. The adapter uploads at most 2000
  images, accepts JPG/PNG/GIF/WebP (20/50/10/20 MB per file), batches by 50 files
  or 200 MB, and leaves the manage page open for metadata and Publish. It never
  clicks publish. The Chinese `#langtag`/`#langtype_1` defaults are for
  scanlations and can be changed on the manage page. If E-Hentai's robot check
  blocks the dedicated Playwright profile, the user can paste a Cookie header from
  their logged-in Chrome; it is stored in `.state/upload/ehentai.json` and injected
  into the handoff context for `.e-hentai.org` before navigation (Set-Cookie
  attributes are filtered out).
- **Local inpainting is mask-first and shared.** `backend/app/inpaint/` owns all
  five models (`lama`, `aot`, `rorem`, `flux2`, `flux3`); `/api/inpaint`, smart-import
  jobs and the Photoshop sidecar call its shared `remove_mask`. Do not duplicate its mask-filling
  implementation in the Photoshop sidecar or Embed v3.
  Except for FLUX.3, `pipeline.inpaint_tiled` packs connected mask components into ≤512 px cores
  with a 128 px context ring and writes back only masked pixels in the core.
  Flat components whose surrounding ring is uniform are filled with its median
  colour first (`flatFill`, default on), which keeps white balloons clean and
  avoids model seams.
  LaMa/AOT are direct Torch ports whose state-dict names match
  `mayocream/lama-manga` and `mayocream/aot-inpainting`; RORem runs the pinned
  stable-diffusion.cpp CLI (`inpaint.sdCli` overrides the managed copy).
  **FLUX.2/FLUX.3 run on a resident `sd-server` instead** (`sd_server.py`): the
  model is loaded once and stays in GPU memory, and `models/load` is a no-op
  while that exact selection is active, so only a real model change reloads. The
  server is shared by every Python process (app and Photoshop sidecar) through
  `.models/inpaint/sd-cpp/server.json`; the process that started it stops it on
  exit and a parent watchdog covers crashes. Never route LaMa/AOT/RORem through
  it — loading another model would evict the resident FLUX weights, and small
  models must never do that. Its `/sdcpp/v1/models/load` takes file ids from a
  category tree (`.models/inpaint/sd-server/{diffusion_models,vae,text_encoders,loras}`,
  hardlinks to the downloads), so new links only appear after
  `/sdcpp/v1/models/refresh`; the API also rejects `<lora:...>` in prompts, which
  is why the outpaint LoRA travels as a structured `lora` entry.
  On interactive terminals, `inpaint_tiled`/`inpaint_region` show a `tqdm` bar
  for the active model and advance it as inference tiles finish. The resident
  FLUX server's job `progress` is forwarded through `pipeline.report_progress`,
  which adds a second bar for counted stages (`sampling`, `encoding`) and stage
  text for the rest (`conditioning`, `vae_decode`, `loading <model>`, prompt
  expansion); the server is polled every 0.2 s, so steps appear as they run.
  This is terminal-only — job snapshots, the browser and the Photoshop sidecar
  still report tiles/stages only. Redirected output stays empty because `tqdm`
  disables itself off a tty. The CLI fallback (`sd-cli`, used by RORem and when
  `sd-server.exe` is absent) stays tile-level: `sd-cli` writes its own step bar
  to stdout, which `subprocess.run` only exposes after exit.
  Keep heavy imports lazy (`registry.py` reports availability with
  `importlib.util.find_spec`), and never load a model just to build
  `/api/inpaint/status`. Weights live in `.models/inpaint/`; the mask is a
  grayscale PNG where white means replace.
- **Image URLs must be content-addressed.** Page ids and file paths restart in every
  workspace, and the image routes send `Cache-Control: public, max-age=31536000`, so
  a URL without a content stamp shows the previous workspace's pixels for a year —
  even after a reload (`/api/pages/01/preview` was exactly that bug). Every page
  carries `sourceVersion` (`mtime_ns-size`) and every builder in `api.ts` takes it:
  align previews, embed page/layer images, embed3 source/preview (plus its counter),
  translate images and upload thumbnails (`UploadImage.version`). Use the stamp, not
  a counter, and add it to any new image route; only truly global assets (font
  samples) and content-keyed URLs (embed3 text `renderedKey`, selection digests) are
  exempt.
- **Loopback only.** The backend holds filesystem access; keep it bound to
  127.0.0.1 and treat the opened workspace root as the security boundary.
- **One shared type surface.** Changing a request/response means editing both
  `backend/app/models.py` and `frontend/src/api.ts`.
- **The Photoshop plugin reuses the black box.** `ps-plugin/` must not re-implement
  model execution or crop planning: it asks `backend/app/patch_api.py` for the
  padded crop rect, sends raw pixels (base64, no PNG codec in the UXP sandbox) and
  gets raw patch pixels back. The sidecar calls the shared `inpaint.remove_mask`,
  defaults to LaMa, and supports all five models; there is no ComfyUI fallback or
  `embed.json` dependency. `/health` is lazy and carries `engine: local-inpaint`,
  protocol 4 and model availability; incompatible servers require a restart.
  Planning uses the shared 128 px context margin (or larger requested padding)
  at source resolution.   The sidecar returns the selection bounding box, but FLUX.3 also receives the
  readable selection shape as raw 8-bit bytes (`mask`, inner-box dimensions).
  Other models keep the rectangular inference mask. The panel reads the
  selection's pixel mask with `imaging.getSelection` and pastes through it as an
  alpha channel (`lib/pixels.js` normalises 8/16/32-bit masks and feathers the
  shape inward), so only the selected shape lands on the new layer. FLUX.3 uses
  the readable unfeathered shape during inference as well; the other models keep
  rectangular inference. A rectangle (or an unreadable mask) still pastes opaque.
  Generative models expose prompt/seed; uniform-area prefill is toggleable.
  Keep the manifest ID, panel entrypoint and historical trace filename stable
  for existing installs. New layers are `Inpaint patch N` (counting old
  `Comfy patch N` layers, including ones inside groups), moved directly above the
  layer the panel started from with `ElementPlacement.PLACEBEFORE` rather than
  trusting the DOM's default insertion point. Creating a layer through the DOM can
  hide the other layers on Photoshop 26, so `placePatch` snapshots every layer's
  visibility first and restores it inside the same modal — never leave the
  operator's layer stack changed. The new settings key preserves connection/pixel
  options but discards old ComfyUI prompts.
  Change one side of `/api/patch/*` and you must change
  the other. It needs Photoshop 25+ (UXP); PS CC 2019 cannot host it. Install/refresh
  with `ps-plugin\install.ps1` — it copies the panel to
  `%APPDATA%\Adobe\UXP\Plugins\External\<id>`, which Photoshop's own log calls the
  "user fallback plugins folder", and keeps
  `%APPDATA%\Adobe\UXP\PluginsInfo\v1\PS.json` as a *directory*: as soon as that
  cache file is readable Photoshop stops scanning the fallback folder (its log says
  `Zero plugins found in user's PluginsInfo file`) and the panel disappears on the
  next boot. Every file the installer generates must be BOM-free UTF-8, because
  UXP rejects a manifest that starts with a byte-order mark (`Manifest has invalid
  JSON`, then `Number of plugins added from user's fallback: 0` while the folder is
  otherwise installed perfectly): Windows PowerShell 5.1's `Set-Content -Encoding
  UTF8` adds one, so `install.ps1` writes through `Write-Utf8NoBom` and fails loudly
  when the manifest's first byte is not `{`. Unsigned plugins cannot go anywhere
  signature-checked, and a `.ccx`
  only installs through Creative Cloud, which does not see a Photoshop installed
  outside its own folders.
- **UXP host rules (each one cost a Photoshop crash on 26.8.1).** No
  `<dialog>.showModal()` — clicks inside it never reach JS; use the in-panel
  overlay. Never poll host DOM getters from a timer. Never do file I/O inside
  `executeAsModal` (only `console.log` there). Icons must exist as `@1x`/`@2x`
  siblings of the manifest path, and the network permission list needs bare
  `localhost` / `127.0.0.1` entries. `ps-plugin/README.md` has the detail.
- **Routing** is a ~40-line `pushState` helper (`lib/router.ts` + `components/Link.tsx`).
  Add a route in `App.tsx` and a card in `pages/HomePage.tsx`; the backend's SPA
  fallback already serves any path. Tool top bars put the back link first; pass
  `ariaLabel` for icon-only links. Unknown `/api/*` GETs must be a JSON 404, never
  the SPA shell, and the shared fetch wrapper in `api.ts` rejects a non-JSON
  success body with a clear "restart the backend" hint.
- **Index page inputs.** `HomePage` owns the workspace picker (native dialog or a
  pasted path) and renders `GET /api/workspace/overview`; `overview.py` counts
  folder contents only — `scan/` pages from the open workspace, `raw/`,
  `translate/*.json`, `embed-v3/*.json|*.png` and every `final/*/` folder. Keep
  it read-only and cheap (no image decoding or metadata parsing) and keep its
  phase keys (`align`, `translate`, `embed3`, `organize`, `upload`) in sync with
  `HomePage`'s `ENTRIES`.
- **Themes.** Dark is the default; `ThemeToggle` sets `<html data-theme="light">`
  and stores the choice in `localStorage` (`lib/theme.ts`). The light theme
  overrides the `--color-ink-*` scale so `ink-950` is the page background and
  `ink-0` the strongest text — write chrome with those utilities instead of
  `text-white`, and use `text-on-accent` for text on accent fills. Konva colors
  live in `--canvas-*` and are read through `useCanvasPalette()`; add `light:`
  variants for fixed status colors (amber/red/rose/emerald) tuned for dark.
- **UI laws learned the hard way.** Konva transformer chrome is drawn in screen
  pixels  Epass plain `1` for `borderStrokeWidth`; our own shapes use
  `{ strokeWidth: 1, strokeScaleEnabled: false }` so they stay 1 px at any zoom.
- **Never clamp a numeric field on every keystroke.** A controlled input whose
  value is clamped while typing rewrites the text the operator is still entering
  (typing `12` into a min-4 size becomes `4` then `42`). Step 5b uses
  `Embed3NumberInput`: keep a local draft with **no** live apply and commit once on
  Enter or blur (Escape reverts), reading the raw DOM value so a missing change
  event cannot swallow the commit; clamp only at commit. The older tools still have
  this pattern (`OrganizePage`'s clamped `NumberField`, `TranslateControls`' context
  pages). Never disable those inputs on background work either — a re-render mid
  entry steals focus (step 5b passes `textBusy`, not `busy`, to text style fields).
- `workspace_example/` is gitignored (copyrighted scans). Its `cut/` folder is
  **generated output**, not ground truth  Eit was overwritten during development.
  Do not treat it as a reference fixture.

## Status

### Done

- `run.ps1 ps-plugin [--port N]` runs `ps-plugin\start-server.ps1` (reuse a
  running main backend, else start the standalone patch API on `server.port`).
  It accepts only `--port`/`-Port` and never builds or serves the browser UI.
  Validation: launcher tests pass (2 new port-override cases that cover both
  reuse and standalone start, plus help and `--api-port` rejection).

- Repository history is safe to publish. Git history was rewritten with
  `git-filter-repo`: the copyrighted `sample-image.png` and the stale
  `psd_templates/txt2_template.bin` are gone, every commit identity is
  `lightbulb128 <lightbulb128@users.noreply.github.com>` (the work email is
  rewritten), and `bench_vision` now defaults to `page.png` (its docstring,
  `README.md` and this file follow). All 181 `refs/agents/*` checkpoints were
  deleted; they were the only refs holding the 700 MB of `.models/` weights and a
  `.env` with a live DeepSeek key, so local `.git` shrank from 746 MB to <1 MB
  and no ref reaches that content any more. `.gitignore` now also blocks stray
  `*.safetensors`/`*.onnx`/`*.gguf`/`*.ckpt`/`*.pth`/`*.pt` and `page.png`.
  `origin/main` was force-pushed to the rewritten history and the never-published
  `embed2` branch was deleted locally and on the remote. GitHub still serves the
  pre-rewrite commits by SHA until the repository is recreated or GitHub Support
  runs `git gc`; deleting and recreating the repo (or a support request) completes
  the remote purge. The DeepSeek key that appeared in the deleted `.env` should
  still be rotated, and the pre-rewrite backup bundle
  (`..\translation-utilities.before-cleanup.bundle`) still contains the removed
  scans and must not be published.

- Step 4 LLM profiles can enable the provider's native web-search tool
  (`llm.profiles.<id>.webSearch`: `enabled`, free-form `tool`, optional `maxUses`
  and `instruction`), so translations can be grounded in real background facts
  about a work instead of the model's memory.
The tool object is sent verbatim in
  `tools`, a background-only clause is appended to the prompt (search facts, never
  existing translations, never put links or web text in the output), and provider
  URLs land in `LLMReply.citations` instead of the translation.
Verified against this
  machine's real profiles: Doubao and Qwen search and report sources, Kimi
  searches, and DeepSeek accepts `tools` but never searches.
Because acceptance
  proves nothing, `search_used` comes from an actual `web_search_call` in the
  response; a profile that is rejected (400/422) or accepted-but-unused latches
  `_search_ignored` for that provider instance and later requests drop the tool and
  its prompt text.
Kimi's habit of emitting its tool call as `<|open|>tools…`
  text is detected and the request is retried without the tool so the real answer
  is returned.
`python -m app.probe_search` is the verification CLI and reports
  `searched` versus `TOOL-IGNORED`; `/api/llm/status` exposes `webSearch` per
  profile and the model dropdown marks those profiles with `· web search`.
Validation: 510 backend tests pass (6 new: payload/prompt injection and disable,
rejection fallback, citation parsing with `action.sources` + annotations,
`search_used`/latch behaviour, control-token retry, config validation, status
flags, and 3 probe cases); `npx tsc -b`, `npx oxlint src` (pre-existing warnings
only) and `npm run build` pass (existing bundle-size warning).
Live probes on the
  four configured providers match the table in `README.md`; no workspace data or
  `config.json` was modified.
- Photoshop's panel install now survives UXP's manifest parser. `install.ps1` wrote
  `manifest.json` (and `lib\connection.js`) with `Set-Content -Encoding UTF8`,
  which adds a UTF-8 BOM under Windows PowerShell 5.1; UXP reads the manifest as
  raw UTF-8, so Photoshop logged `Manifest has invalid JSON` /
  `Failed to parse the manifest.json file.` and then
  `Number of plugins added from user's fallback: 0` even though the panel folder,
  `PS.json`-as-directory cache trick and icons were all correct — nothing appeared
  under **Plugins**. Both files are now written through a `Write-Utf8NoBom` helper,
  the installer re-reads the manifest and throws unless its first byte is `{`, and
  the same applies to `PS.json` when `-Uninstall` restores it and to the
  `PluginsInfo` README. The installer test now asserts the installed manifest and
  `connection.js` carry no BOM (it read them with `utf-8-sig` before, which hid the
  bug). Verified by running the installer and launching Photoshop 26 on this
  machine: the fresh UXP log reports `Number of plugins added from user's fallback: 1`
  with the plugin's icons resolved and no plugin error. 46 launcher tests pass.

- Step 4's LabelPlus export now writes `raw/labelplus.txt` as well: the same
  UTF-8 BOM + CRLF bytes as `translate/labelplus.txt`, so the typesetting file
  sits next to the page images the annotations were made from. Page discovery
  (Step 4 and Embed v3) only reads image extensions, so the copy is never a page.
  `GET /api/translate/export/status` reports `copy`/`copyExists`, the frontend
  confirmation lists every existing target, and `export()` refuses (409) when
  either file exists unless `overwrite` is set — a lone stale `raw/` copy cannot
  be replaced silently either. Validation: 6 LabelPlus tests pass (2 new cases:
  byte-identical copy, raw-only overwrite refusal); `npx tsc -b`,
  `npx oxlint` and `npm run build` pass (existing bundle-size warning only).

- Inpaint terminal progress now shows the model's own steps, not just finished
  tiles. `pipeline._TerminalProgress` uses `tqdm` (new base dependency) for a
  tile bar with rate/ETA and a second bar for counted server stages; uncounted
  stages and `loading flux3`/`expanding prompt` appear as tile-bar text. The
  resident server's per-step `progress` (sampling/encoding) is forwarded from the
  existing 0.2 s job poll in `sd_server._run_job`; nothing is added to job
  snapshots, the browser or the Photoshop sidecar. Verified live on FLUX.3
  (`sampling: 38% |###7 | 3/8 [00:05<00:15, 2.6s/step]`, then `vae_decode`) and
  on a two-tile FLUX.2 page (tile bar 50% → 100% with the step bar resetting per
  tile); redirected output stays empty. The `sd-cli` fallback (RORem, or FLUX
  without `sd-server.exe`) remains tile-level. Validation: 498 backend tests pass
  (one full run hit the documented Windows temp-file-lock flake in
  `test_real_local_http_process_is_ready_authenticated_and_reaped`, which passed
  on rerun); frontend build passes with the existing bundle-size warning; no
  frontend or plugin code changed.

- `run.ps1 buildrun [--port N]` builds the release frontend bundle and then serves
  it, i.e. `build` followed by `run`: it always rebuilds (unlike `run`, which only
  builds when no bundle exists), stops before serving when the build fails, and
  takes the same port options and defaults as `run`. The launcher's configured-port
  test harness now passes its argument list by explicit enumeration, because
  `@(ConvertFrom-Json ...)` nested the array on Windows PowerShell 5.1 and made
  `run --port 9013` arrive as one command string; that also fixes the two launcher
  tests previously listed under TODO. Validation: all 46 launcher tests pass
  (2 new buildrun cases).

- Organize compression selects JPG or PNG and applies a fixed pixel-area scale
  before encoding (default 1; 0.5 means each dimension is scaled by √0.5). PNG
  keeps alpha from transparent sources. Both direct compression and Run all carry
  the settings.

- Organize merge selects JPG or PNG in both its plan and execution. PNG keeps alpha
  for fixed pages and uses an alpha canvas for a merged batch when any source page
  has alpha; Run all carries an independent merge format.

- Compression now preserves grayscale. Previously `_flatten` turned every `L`
  source into an RGB JPG, and PNG only kept an exact `L` mode (`LA` became RGBA;
  palette/bilevel gray became RGB). `_load_for_compression` now keeps grayscale
  modes, `LA` retains its alpha in PNG and flattens to `L` on white for JPG, and
  `_quantise_levels`/`_palette_frame` handle `LA` without touching alpha. Merge
  batches use an `L` canvas when all inputs are grayscale. RGB pages that merely
  look gray are deliberately left alone.

- Grayscale check now defaults to a **98%** ratio (was 95%) in the page, the API
  defaults and the shared `GRAY_RATIO`, so pages must be more uniformly gray to be
  converted.

- Organize gained a **Transparency** phase between grayscale and compress: it writes
  `final/transparency/<stem>.png` from `final/original/`, setting alpha 0 and the
  chosen pure colour (white or black) for pixels within the tolerance (default 10,
  largest per-channel distance). Grayscale inputs become `LA`, everything else
  `RGBA`, so JPG/BMP/WebP/TIFF pages gain a real alpha channel. Compress, Split and
  Merge take an input dropdown (Compress: original/transparency; Split: those plus
  compressed; Merge: those plus censored) that lists only folders containing images,
  with counts; the API keeps the legacy priority when the source is omitted. Run all
  gained a "Transparency first" switch and carries the per-phase sources. Organize
  fields share one fixed-height control, rows use `items-start`, and only
  non-obvious hints remain (e.g. "0 = no size cap", "0.5 = half the pixels",
  PNG colour count), so parameter rows stay on one line. Validation: 480 backend tests pass (5 new transparency/
  source cases); the three known Windows PowerShell/temp-file-lock failures remain.
  Frontend build passes; oxlint reports only existing warnings.

- Merge keeps transparent grayscale pages in `LA`. The batch canvas was always
  `RGBA` whenever any input had alpha, so a 2930 KB `LA` page came out as a 5516 KB
  `RGBA` page (and a merged batch grew similarly); a single-page batch hit the same
  path. `_merge_batch` now picks `LA` when every input is `L`/`LA` and one has
  alpha, and `RGBA` only once colour is involved. On the real 24-page workspace the
  merged total went from ~2× per grayscale page to 101.8% of the inputs. Validation:
  44 organize tests (transparent grayscale stays `LA`, colour still widens to
  `RGBA`).

- PNG output no longer chases a size cap. Compress and Merge reset their options on
  an output-type switch (JPG: 95 / 3000 KB / scale 1; PNG: 100 / scale 0.25) and
  `_save_png` encodes once, so quality is never stepped down to fit bytes. The PNG
  size field is read-only and shows `largestBytes × scale` from the new
  `OrganizeFolderInfo.largestBytes`; the merge size field moved from MB to KB so
  both steps show the same estimate. Validation: 42 organize tests (PNG cap ignored
  for compress and merge, PNG 100 stays lossless); full suite below.

- The quality slider applies to PNG in Compress and Merge. PNG is lossless, so
  quality selects colour levels per channel with a smooth exponential ramp
  (`png_levels`: 100 = full colour, else `round(2^(1+7q/100))`; 95 → 201 levels,
  80 → 97, 60 → 37, 40 → 14, 20 → 5, so the old 100→95 cliff to 256 colours is
  gone). Targets of 256 colours or fewer become palette PNGs; larger targets use a
  uniform colour grid. `_png_candidates` also keeps the untouched image near the
  top and compares palette vs grid, encoding only the smallest: on a noisy
  transparent page the palette-with-exact-alpha path was 1.6 MB versus 366 KB for a
  5-level grid, and near-lossless steps could grow the file by ~0.2%. The size cap
  halves the level count until the file fits. Transparent pages keep an exact alpha
  channel and quantise only colour planes, because a palette entry carries one alpha
  value and joint RGBA quantisation leaked transparency into opaque pixels. The UI
  shows the resulting colour count (e.g. "8.1M colours", "lossless"). Validation:
  37 organize tests pass (including a strictly monotone level ramp); full suite
  results below.

- Merged `origin/flux3-rebuild` (unified `config.json` settings, workspace cache
  cleanup) into the resident-`sd-server` work. Only `AGENTS.md`, `README.md` and
  `backend/tests/conftest.py` actually conflicted: the suite now guards the real
  `sd-server` *and* points `config.CONFIG_PATH` at a temp file from one conftest,
  and the docs keep the resident-server/leejet Q4_K facts while using the new
  `localModels.directory` / `inpaint.sdCli` keys (the incoming branch's superseded
  ConvRot FLUX.3 entry was dropped). Everything else auto-merged consistently:
  `inpaint/config.py` resolves through `app.config`, `download.ensure_sd_server()`
  sits next to the config-aware `sd_cli_path()`, and no module still references
  the removed `comfy.py` / `embed_config.py` / workflow JSON. Validation: 466–467
  backend tests pass; frontend build and oxlint pass (pre-existing warnings) and
  all 43 Photoshop plugin tests pass. The only failures are the two launcher
  cases listed under TODO and the documented Windows temp-file-lock flake in
  `test_real_local_http_process_is_ready_authenticated_and_reaped`; all three
  also fail on the unmodified parent commits (checked in throwaway worktrees).

- Step 4's Region editor scrolls as one panel until a region is selected. With
  nothing selected the **Text regions** list renders every entry (no five-row
  window) and the inspector itself scrolls; selecting a region collapses the list
  back to its five-row window, scrolls that window to the selected entry and then
  scrolls the inspector just enough to show the row under its sticky header (both
  done by hand — `scrollIntoView` drags the outer panel too far). `Esc` clears the
  selection (open dialogs keep their own `Esc`), which expands the list again.
  Verified in the browser on the real 19-region page: 642 px list with no inner
  scroll and a scrolling panel while unselected; selecting row 18 from the top
  scrolls only the list; selecting row 12 while the panel sat on the editor brings
  the row directly under the header with the editor below it; `Esc` restores the
  full list and closes only the translation-prompt dialog when it is open.
  Validation: `npx tsc -b`, `npx oxlint src` (pre-existing warnings only) and
  `npm run build` pass.

- FLUX.2 and FLUX.3 now run on a **resident `sd-server`** instead of a fresh
  `sd-cli` process per request. `models/load` is a no-op while that selection is
  resident, so the model is reloaded only when the other FLUX model is requested;
  LaMa/AOT never touch the server and RORem keeps the one-shot CLI, so nothing
  small can evict FLUX. One server is shared by every Python process (app and
  Photoshop sidecar) through `.models/inpaint/sd-cpp/server.json` with a startup
  lock, a parent watchdog and an atexit stop; `POST /api/inpaint/unload` without
  a model stops it. Weights are exposed through a hardlinked category tree under
  `.models/inpaint/sd-server/` (no extra disk) and published with a catalog
  refresh; the outpaint LoRA moved from the `<lora:...>` prompt tag to the
  structured `lora` field because the server API rejects prompt tags.
  Measured here: FLUX.3 1 MP/16 steps 28.1 s → 23.9 s warm (27.1 s cold start),
  FLUX.2 448² tile 3.8 s → 0.9 s, model switch 3.6 s, ≈3.8 GB VRAM held while
  resident, LaMa between two FLUX calls left the resident model untouched.
  A second process adopted the running server (same port, no respawn) and its
  generation succeeded; stopping the owner reaped the server. `tests/conftest.py`
  now keeps the whole suite off the real runtime unless a test opts in.
  Validation: 407 backend tests pass; the only failures are the pre-existing
  missing-`dev.ps1` launcher test and the Windows temp-file-lock flake in
  `test_real_local_http_process_is_ready_authenticated_and_reaped` (also failing
  on unmodified HEAD). 18 new tests cover selection/relinking, both payloads,
  resident reuse, adoption, refresh, retry, failure/timeout, unload semantics and
  the CLI fallback. Live Photoshop and real-page quality tuning remain open.

- Photoshop's confirmation dialog now constrains flex items and form controls to
  the panel width, hides accidental horizontal overflow, and wraps action buttons
  when the panel is narrow. FLUX.3's selector label reflects its supported Q4_K
  transformer. Verified at 475 px (the shared screenshot width), 320 px and
  240 px: both dialog actions remain inside the viewport with no document-level
  horizontal overflow. All 41 Photoshop plugin tests pass; live UXP rendering
  remains unverified.

- FLUX.3 loads the sd.cpp author's **Q4_K GGUF transformer**
  (`leejet/flux-3-image-klein-GGUF`) because the pinned stable-diffusion.cpp build
  cannot read the ComfyUI INT8 ConvRot single file: that file stores fused `qkv`
  tensors with `comfy_quant` blobs, so `get_sd_version()` fails with
  `get sd version from file failed` before any weights load. The INT8 Qwen3-VL text
  encoder, FLUX.2 VAE and AusBoss outpaint LoRA from the ComfyUI repository are
  kept and load correctly. Uses one gray-reference crop with 160 px
  context at about 1 MP, Euler/simple, full denoise and CFG 1, without a sampling
  mask. Colour correction uses the surrounding ring; compositing stays strictly
  inside the selection (no outward halo or inward source-lettering blend).
  Optional `upsamplePrompt` defaults false across editor, import review, API,
  CLI and Photoshop. Default prefetch excludes upsampler assets/runtime; explicit
  `--model flux3 --download --upsample-prompt` includes them. Recipe/LoRA and
  optional-upsample-aware stamps invalidate cleanup results, not accepted patches.
  Photoshop protocol 4 sends FLUX.3's readable unfeathered shape to inference
  and disables its irrelevant tile-size control; other models stay unchanged.
  Validation: 101 focused backend tests pass; frontend build and
  oxlint pass (pre-existing warnings); all 41 plugin tests and startup-script
  syntax pass. Synthetic browser checks confirm the scene prompt, upsampling
  off/on payloads, flat-prefill switch and FLUX.3-only control visibility in the
  light theme; no user workspace was changed. Real inference is now verified on
  the 5070 Ti: `sd-cli` reports `Version: Flux.3 Image Klein`, applies 516/516
  LoRA tensors, `remove_mask` removes all 1840 synthetic lettering pixels inside
  the selection in 28 s, and the Photoshop `/api/patch/plan` →
  `/api/patch/remove` handoff returns a patch with no lettering left. Real-page
  quality tuning and live Photoshop operation remain open.

- Home-page cache controls: per-tool bytes/file counts sit beneath the existing
  input summaries, with a total, refresh and confirmed **Clear cache** beneath
  the workspace picker. Only explicitly owned workspace cache locations are
  scanned/deleted; saved documents/assets, shared fonts, models and logins stay
  untouched. Raw LLM archives and import previews are included and disclosed.
  Active API/file-response work and queued/running jobs block cleanup; partial
  failures remain explicit. No controls were added to individual tool pages.
  Validation: all 451 backend tests (17 new cache cases), frontend production
  build and scoped oxlint pass; the existing bundle-size warning remains.
  Tests cover exact counts/bytes, protected data, Windows junctions, partial
  failures, workspace changes, job/request exclusion and identical text exports
  after cache regeneration. Synthetic-workspace browser checks cover dark/light
  layout, cancel, busy/partial-error states, actual 4-file/7.5-KiB deletion and
  zero cache after reloading the index; crop state and source images survived.

- Align & Crop now saves settings/transforms to `<workspace>/cut/project.json`,
  including with a custom image export directory. Opening a workspace migrates
  successfully loaded root-level state without changing its bytes or exported
  images; an existing `cut/project.json` takes precedence and leaves any legacy
  copy untouched. New workspaces create `cut/` only on save. Validation: all 434
  backend tests (6 new persistence/migration cases) and the frontend production
  build pass (existing bundle-size warning). Tests cover custom export paths,
  exact-byte migration, precedence, invalid legacy JSON and export preservation.

- Consolidated repository-global font caches and samples into
  `.state/cache/embed-v3/`, alongside existing state without changing workspace
  caches or model storage. First font use migrates only the legacy global
  `fonts/` and `samples/` directories, preserving unrelated workspace data and
  rejecting destination conflicts before moving files. Validation: all 428
  backend tests (6 new migration/path tests) and the frontend production build
  pass (existing bundle-size warning). Local migration removed the old root
  `.cache/`, retained workspace restoration state, and the font/sample APIs
  returned the installed faces and a valid PNG from the new cache.

- Removed the obsolete `dev.ps1` help-test case; `run.ps1 dev` replaces the
  deleted compatibility launcher. The supported launcher's cross-directory help
  test and all development-command coverage remain. Validation: all 422 backend
  tests and the frontend production build pass (existing bundle-size warning).

- Unified operator settings in private root `config.json`, documented by
  `config.example.json`: typed/strict/redacted validation, shared local-model
  paths/device, local detection and LLM image settings, reloadable LLM profiles
  with an explicit optional default, runtime path and server defaults. The old
  environment/model-profile files are retired, and the ComfyUI adapter,
  configuration loader, bundled workflow and obsolete test are removed.
  Main backend and standalone Photoshop API share `server.port` (8030);
  the sidecar launcher reuses an existing compatible main backend. The plugin
  installer writes only the public configured URL and custom-port permissions,
  while old default connections follow the new default and custom URLs survive.
  Vite reads public defaults via the shared loader only in development; builds
  still require no Python. Local private settings migrated without exposing keys;
  originals backed up outside the checkout. Validation: 422 backend tests pass
  after removing the obsolete `dev.ps1` test case. Frontend
  build, direct Vite development-config resolution, scoped lint, PowerShell
  syntax, whitespace and all 43 plugin tests pass (existing frontend warnings
  only). Tests cover strict/redacted validation, defaults/paths/reload, identical
  patch API routes, configured/CLI ports, sidecar reuse and isolated plugin
  installation without copying secrets. Live Photoshop verification remains
  deferred.

- Earlier prompt-upsampling infrastructure (now optional for FLUX.3) uses BFL's
  image-conditioned Qwen3.5-9B Q4_K_M GGUF + F16 projector. Its temporary loopback
  server is authenticated and stopped before diffusion starts; empty/truncated
  captions, timeouts and runtime errors fail explicitly without raw-prompt fallback.
  Photoshop has a remembered 256/512/768/1024 px **Tile core size** dropdown,
  default 512, for models other than the new FLUX.3 recipe. Context remains
  128 px per side for tiled models. The migration above supersedes its original
  mandatory-upsample behavior and protocol 3.
  Validation: full backend run has 365 passing tests and only the pre-existing
  missing-`dev.ps1` failure; all 39 plugin tests and frontend build pass
  (existing bundle-size warning). Exact 512/1024-core inference dimensions,
  failure cleanup, real local HTTP process readiness/authentication/reaping,
  download failures and cleanup-cache invalidation are covered. Pinned Windows
  runtime download/checksum/CLI flags and the actual editing-instruction
  download/schema were verified. Real-model inference/5070 Ti performance
  and live Photoshop verification remain unverified on this environment's
  2 GB Quadro P620.

- Translate **Refine translation** marks the selected region's field. The textarea
  takes an accent-500 border, a 2 px accent ring and the `accent-500/10` tint
  (previously the chosen colour competed with the base `border-ink-700` and the
  focus border, so selection was hard to see), the row index turns bold accent, and
  the list scrolls the field into view when the selection comes from the canvas.
  Verified in the browser on page 2 of a 54-page workspace in dark and light
  themes: clicking the number button or focusing the field highlights it, and
  clicking a canvas box scrolled region 15 into view with the highlight.
  Validation: `npx tsc -b`, `npx oxlint src` (pre-existing warnings only) and
  `npm run build` pass.

- Align & Crop, Translate and Embed v3 canvases carry a round **?** button in
  their top-right overlay (next to the zoom readout where one exists). It opens a
  modal grouped into Mouse and Keyboard sections that lists that page's controls
  (`CanvasHelp`, `components/CanvasHelp.tsx`, one content table keyed by page).
  `?` reopens/toggles it and `Esc` or a backdrop click closes it; focus returns to
  the button. The dialog stops every key natively, because each page binds its
  tool/phase hotkeys on `window` and would otherwise react behind the overlay.
  Verified in the browser on the real workspace: the button and dialog render on
  all three pages in dark and light themes, `e` (next page) inside the dialog left
  the page at `1 / 18`, and `?` reopened it after Escape.
  Validation: `npx tsc -b`, `npx oxlint src` (pre-existing warnings only) and
  `npm run build` pass.

- The index page now has a workspace picker (native folder dialog or a pasted
  path) and reports each tool's available inputs: scan pages/processed count,
  `raw/` images and annotated pages, Embed v3 documents/exports, and the
  `final/` folder counts. `GET /api/workspace/overview` backs it through the new
  read-only `overview.py` (folder listings only). Align & Crop now moves the
  crop with a left-drag inside it (size unchanged, clamped), pans with a
  left-drag outside the crop, the middle button or `Space`, draws the reference
  line with **Shift+left-drag**, and the rotation nudges read `+0.1 | −0.1` and
  `+90° | 0° | −90°`.
  Validation: 3 new overview tests pass; `npx tsc -b`, scoped `npx oxlint` and
  `npm run build` pass. Browser checks on a synthetic workspace confirmed the
  picker, the per-tool summaries, crop moves (400×600 stayed 400×600 from
  (0,0)→(155,93)), left-drag-outside and middle-drag panning without touching the
  crop, Shift-drag + **Align** (0 → −18.435°), anchor resizing
  (400×600→338×554), and the new button order.

- Step 4 OCR (Vision LLM) and translation prompts are editable from the AI
  panel. The OCR section shows a one-line prompt preview plus an **Edit** button
  only while `llm` is the OCR model; the Translation section always shows one.
  The new `PromptDialog` offers **OK**, **Cancel** (Escape also closes) and
  **Restore default**. Built-in wording stays in `translate.py` and is served by
  `GET /api/translate/prompts`; the three translate routes accept an optional
  `prompt` (blank = default) and the backend appends the OCR image/schema or the
  work context, page name and target regions itself. Custom prompts are
  remembered per browser in `localStorage`; **Restore default** plus **OK**
  clears the stored override. Align & Crop's per-page
  **Generate** now lists only `Any size` and `Fit to specified size`; the
  all-pages policies are unchanged and the backend still accepts the legacy
  `previous`/`next` size modes.
  Validation: 68 focused backend tests pass (4 new prompt tests, including API
  forwarding for run/region-OCR/batch-OCR); `npx tsc -b`, `npx oxlint src`
  (pre-existing warnings only) and `npm run build` pass. A browser check on a
  synthetic 2-page workspace confirmed the preview line ending in `...`, dialog
  edit/save, Restore default, Escape cancel, reload persistence of a custom
  prompt (and that Restore default + OK clears the stored key), and the
  two-option Generate list.

- Repo-root `rename_scan.py` reorders sequentially numbered scans. Sorted by
  number, the first file becomes `01`, the second becomes the last number and
  each later file shifts up by one (`r0001 → 01`, `r0002 → x`, `r0003 → 02`,
  `r0004 → 03`). Names are zero padded for the folder size (2 digits below 100
  pictures, 3 digits below 1000) and keep each file's own extension. It is a
  standalone stdlib script: dry run by default, `--apply` renames, and existing
  targets, duplicate source numbers, an empty/missing folder or non-`r<number>`
  images stop it without touching files (unmatched images are listed as
  ignored). Validation: synthetic folders of 1, 3, 5, 5-with-gaps and 100 files
  (a mixed-in `.jpg` and an uppercase `.PNG` included) produced the expected
  mapping in dry run and after `--apply`; conflict, duplicate-number,
  empty-folder and missing-folder runs exit non-zero unchanged.

- Local model generation now shows an animated, model-labelled terminal progress
  bar while inference runs, with tile counts advancing on completion. It is shared
  by backend model calls and Photoshop sidecar requests; non-interactive output is
  unchanged. Validation: focused inpainting tests (16) and Photoshop panel tests
  (33) pass; frontend build passes. Full backend: 330 passed, with the existing
  missing-`dev.ps1` launcher test failure.

- Step 5b font selection moved from a dropdown to a full-screen chooser dialog
  (`Embed3FontDialog`) that previews every face at once, grouped by the
  `.fonts/` subfolder it lives in. Subfolders are categories (one level only: a
  nested file keeps its top-level folder), exposed as
  `FontInfo.category`/`Embed3Font.category` and cached with a bumped
  `CACHE_VERSION`; the dialog also has a search box (name, family, PostScript),
  category chips with counts, the selected face badge, `Escape` to close with
  focus restored and `Enter` in search to take the first match. The dialog
  swallows every keydown except Escape/Enter/Tab on its panel, because the editor
  binds tool hotkeys (including `Delete`) on window and a focused face card would
  otherwise trigger them. The trigger keeps the old name + `fancy`/`regulars`
  badge and the cached sample of the current font. Faces are secondary-sorted by
  their `OS/2.usWeightClass` inside each family (see *Conventions*), so variants
  read L, R, M, DB, B, H, U; the family sequence and `default_font()` are
  unchanged. Verified in the browser on a synthetic page: grouping 6 fancy + 21
  regulars with 神龙新圆 L→U, 神龙新黑 EL→H and 神龙明宋 L→U through EB/EH in the
  rendered dialog, card click, chip filter, search narrowing to 1, no-match
  state, Enter pick, Escape focus restore, `e`/`d`/
  `Delete` on a focused card leaving the tool and history untouched, dark and
  light themes. Validation: 328 backend tests pass (4 new sort tests; the known
  missing-`dev.ps1` launcher failure remains), frontend build and oxlint clean
  apart from pre-existing warnings.

- FLUX.3 Image Klein is available as `flux3` in local mask cleanup, Embed v3
  editor/import cleanup, and the Photoshop panel. It uses the supported
  stable-diffusion.cpp FLUX.3 edit path, Q4_K transformer, Qwen3-VL encoder and
  FLUX.3 autoencoder. The managed runtime is pinned to a FLUX.3-capable release
  and records its version so an older installation is upgraded before use.
  Validation: focused backend tests (116 passed), frontend build, lint and
  Photoshop panel tests (33 passed) pass. Full backend run: 322 passed, with
  the known missing-`dev.ps1` launcher-test failure. Real-model inference remains
  unverified.

- LabelPlus exports in Step 4 and Step 5b now omit pages that have nothing to
  typeset: Step 4 skips regions whose translation is blank (a region with source
  text but no translation counts as empty) and drops the page heading when no
  region remains, while Step 5b drops headings for pages with no visible
  unaccepted text layer. Label indexes restart at 1 on each emitted page, the
  exported `pages` count reports emitted sections, and the Step 4 toast says how
  many regions were skipped. Validation: focused LabelPlus tests pass (6),
  including new cases for a page with only untranslated bubbles and for a page
  whose last pending layer becomes accepted.

- Step 4 OCR and translation each offer four run actions — **This page** /
  **All pages** × **Rewrite all** / **Fill empty** — as a shared 2×2
  `PhaseRunMatrix` in the AI panel. The frontend speaks one `fillEmpty` flag and
  `TranslatePage` maps it to `skipExisting` (OCR) and `missingOnly` (translation),
  so fill-empty only touches regions with no original text / no translation.
  Rewrite-all keeps the existing confirmations (now for the current page too);
  fill-empty runs without one. Retrying failed pages preserves the last
  translation mode and still fills only empty OCR regions.
  Validation: `npx tsc -b`, `npx oxlint src` (pre-existing warnings only) and
  `npm run build` pass; the browser sent the expected flags for all eight buttons
  (`skipExisting` / `missingOnly` false then true per scope).

- Step 4 **Re-read original text** now reads only the selected region. The
  per-region OCR confirmation used to drop the bubble id and re-read every region
  on the page; it now asks a region-specific question ("Read this region again?")
  and passes the bubble id through to `POST /api/translate/pages/{id}/ocr`
  (`ocr_bubble`), so no other region is touched.
  Validation: frontend build and `npx oxlint src` pass (pre-existing warnings
  only); the backend per-region OCR path already had tests.

- Job progress bars now float below the 52 px tool header instead of taking up
  layout space, so canvases and other page content keep their size while jobs
  start or finish.

- Rotate/Crop grayscale previews now use the shared Unicode-safe OpenCV decoder
  instead of `cv2.imread`, which cannot open cached previews beneath Windows
  workspace paths containing Japanese characters. A regression test covers a
  non-ASCII workspace path.

- Step 6 merge batches now absorb the extra page at the end of a run instead of
  the start, so later pages carry the heavier merges: 8 mergeable pages into 3
  batches produce `02-03`, `04-06`, `07-09` rather than `02-04`, `05-07`, `08-09`.
  Run/slot allocation is unchanged. Validation: focused merge tests pass (12
  passed), including a new plan test for the tail-weighted split.

- Photoshop panel now places the patch layer above the layer it was run from and
  never changes other layers' visibility. `placePatch` resolves the reference
  layer by id (recursively through groups), creates the layer, then moves it with
  `ElementPlacement.PLACEBEFORE`; `nextPatchName` counts patch layers inside
  groups too. Because creating a layer through the DOM hides the remaining layers
  on Photoshop 26, the panel snapshots every layer's `visible` flag before the
  native calls and restores the ones that changed before the modal commits,
  reporting the count in the log. Validation: 32 `node --test` cases pass
  (placement above a nested reference, visibility restore for visible/hidden
  layers and groups, unchanged visibility on a normal run).

- Photoshop panel pastes through the selection's shape instead of its bounding
  box. The panel reads the selection with `imaging.getSelection` in the same modal
  as the crop pixels, normalises 8/16/32-bit masks to one alpha byte per pixel,
  aligns them to the box and feathers the outline inward (`softenAlpha`, a
  two-pass chamfer clamped to the feather width). The sidecar contract is
  unchanged: the model still regenerates the selection's bounding box and returns
  that rectangle, so the panel only clips what it writes. `selection.solid`
  rectangles skip the mask read entirely, unreadable masks and documents without
  `getSelection` keep the old opaque paste, and the self-test now writes a shaped
  solid patch.
  Validation: 29 `node --test` cases pass (shape alpha, 16-bit masks, feather
  ramps, rectangle/solid fallback, self-test) and the backend patch tests are
  untouched.

- Embed v3 keyboard shortcuts and preview ergonomics: `A` selects the select/move
  tool and `W`/`M`/`T` the
  bubble/rectangle/text tools, `D` deselects the focused text layer first and then
  the mask selection, `L` cycles raster opacity, `0` zooms to 100 %
  document size, and a selected text layer takes `Z` (vertical/horizontal) and
  `+`/`-` (6 px steps snapped to multiples of 6, throttled history). Smart-import
  analyzed and box-fitted font sizes are snapped down to the same 6 px grid
  (`smart.snap_font_size`, re-placed so the fitted ink stays centred). New documents
  default to a 70 % opaque raster layer. The smart-import dialog reports preview
  updates with a spinner beside its title (the header height no longer changes) and
  its Preview menu offers Original scan, Cleaned 70 % + proposed text (default) and
  Cleaned 100 % + proposed text via the preview-only `cleanupOpacity` request field.
  Every text layer now always draws its box: orange dashed while unaccepted, blue
  solid once accepted, 2 px wide and 4 px for the selected layer.
  Verified in the browser with synthetic workspaces (keys A/D/W/M/T/0/L, size stepping
  64→66→72→66, opacity cycle 70→0→100→70, three distinct content-keyed preview
  images, constant header height while busy, import sizes 30 px / 42 px). PNG
  export now always bakes the raster layer at 100 % opacity while the editor keeps
  the operator's layer opacity (backend test covers 50 % → fully black export).
  Validation: 315 backend tests pass
  (316 collected, known `dev.ps1` launcher failure only); frontend build and oxlint
  pass.

- Embed v3 fills can now use the four local inpainting models from the editor.
  *Fill with* offers Colour, LaMa, AOT, RORem and FLUX.2 (availability from
  `/api/inpaint/status`), runs the model as an `embed3-fill` job through the shared
  accelerator lock, and stores an immutable RGBA patch plus the exact selection;
  replay, undo/redo and export never infer again. Generative models take a seed.
  The new **Erase** brush tints the replayed coverage mask while active and writes
  ordered `erase: true` fill ops with immutable masks, so brushed pixels return to
  the source scan and the tint disappears there; hide/delete/undo/redo work like any
  other raster entry. Smart-import cleanup now defaults to the proposed colour for
  inside-balloon entries and None for outside text, in both the dialog and the
  backend default. Verified live on a synthetic 900×1200 page: bubble fill, erase
  drag (tint removed, `raster_edits` shrank), LaMa patch fill from a rectangle
  selection, reload persistence, undo/redo, and the raster overlay endpoint; the
  remembered workspace was restored afterwards. Validation: 312 backend tests pass
  (313 collected, known `dev.ps1` launcher failure only) and the frontend build
  and oxlint pass.

- `run.ps1 build` produces the release frontend bundle (`tsc -b && vite build`) in
  `frontend/dist`, installing frontend dependencies with `npm ci` only when
  `node_modules` is missing, and needs no `.venv`. `run` no longer rebuilds an
  existing bundle: it serves `frontend/dist` as-is and builds only when no build
  exists yet, so UI changes need an explicit `.\run.ps1 build`. Port options are
  rejected for `build`. Launcher tests cover help text, argument rejection,
  dependency reuse/install and build failures.
  Validation: `.\run.ps1 build` produced `dist/index.html` + assets locally; the
  launcher tests pass apart from the pre-existing missing `dev.ps1` case.

- Photoshop plugin and sidecar now use shared local inpainting: LaMa by default,
  AOT/RORem/FLUX.2 selectable with availability reasons, generative prompt/seed
  and optional flat prefill, source-resolution context planning, selection-only
  masks, raw RGB/grayscale patch output, and explicit runtime/model errors.
  Panel branding/install hints updated to Local Text Removal, with stable
  installation IDs and settings/layer-number migration. Old ComfyUI sidecars
  are rejected by both the panel and startup script. Automated sidecar and
  mocked-panel checks are in place; live UXP/Photoshop testing is deliberately
  left to the user.
  Validation: 44 focused sidecar/inpainting tests and all 19 Node tests pass;
  frontend build and both PowerShell script syntax checks pass. Full backend:
  300 passed, with the same pre-existing missing `dev.ps1` launcher failure.

- Editable full-screen smart-import review: region navigation/filtering, independent
  basic/analyzed typography (outside analysis opt-in), selectable snapshot masks
  and growth, color/none/four-model cleanup, explicit generation jobs with progress,
  cooperative cancellation and errors, A/B/A result reuse, generative seeds/prompts,
  and source/mask/document stale checks. Immutable RGBA patches replay through
  the existing raster layer, visibility/history, undo/redo and PNG export without
  inference or disposable caches. Source scans and translation data stay unchanged.
  Validation: 277 backend tests pass; the existing launcher test for missing
  `dev.ps1` still fails (278 collected). Frontend build and scoped lint pass.
  Isolated synthetic browser checks cover defaults, outside cleanup/analysis,
  explicit generation, A/B/A reuse, numeric commits, apply, undo/redo,
  hide/show, reload persistence, light theme and keeping review open on stale
  apply errors. Model inference in these integration checks is simulated;
  real-model quality/performance tuning remains deferred.

- `run.ps1 install` creates or reuses the root `.venv`, installs PyTorch plus
  core/vision backend requirements, and runs frontend `npm ci --include=dev`.
  Driver CUDA support reported by `nvidia-smi` selects CUDA 12.8 wheels when
  supported, otherwise CPU wheels; old/unreadable/failing driver detection warns.
  Existing mismatched PyTorch builds are replaced. Model downloads remain a
  separate command, all installation errors stop the launcher, and port options
  are rejected. Installer tests use isolated launcher copies and mocked commands
  to avoid changing the real environment or downloading packages.
  Validation: 258 backend tests pass, with the existing missing `dev.ps1`
  launcher-test failure unchanged; frontend production build passes. Actual
  dependency installation was not run against the shared environment.
- Quickstart model prefetch now downloads LaMa Manga, AOT Inpainting, RORem and
  FLUX.2 Klein through the existing inpainting downloader, including all VAE/text
  encoder assets and the shared stable-diffusion.cpp runtime. It retains the
  vision/OCR downloads, `.env` / `VISION_MODEL_DIR` handling and cache reuse;
  success is reported only after every download completes. Regression tests
  cover the complete asset list, runtime dispatch, cache reuse, model-directory
  overrides and weight/runtime failures without downloading real weights.
  Validation: 240 backend tests pass; the existing missing `dev.ps1` launcher
  test fails. Frontend production build passes. Live weight downloads were not
  run.
- Local text-removal backend: `/api/inpaint/status`, `/api/inpaint/remove` and
  `/api/inpaint/unload`, plus `python -m app.inpaint` for status, downloads and
  one-off page runs. Four models are selectable: LaMa Manga and AOT Inpainting
  as direct Torch ports matching the published safetensors, and RORem mixed /
  FLUX.2 Klein 4B as GGUF models through a pinned stable-diffusion.cpp CLI. All
  share the 512 px core / 128 px context mask tiling from koharu, plus a
  flat-colour prefill for uniform balloon rings. All four models were verified
  end-to-end on synthetic and real manga crops (LaMa/AOT direct, RORem on a full
  page crop, FLUX.2 on single bubbles); the generative models run through the
  downloaded stable-diffusion.cpp CUDA runtime.
- Removed the old Step 5 `/embed` page and its utilities: `embed_store.py`,
  `embed_render.py`, `embed_text.py`, `psd.py`, `font_info.py`,
  `psd_templates/`, the `/api/embed/*` routes, the v1 `Embed*` models, the PSD
  round-trip tests (`psd-tools` left `requirements-dev.txt`) and the six frontend
  files. The temporary legacy ComfyUI utilities were subsequently removed by
  the unified-configuration change above.
- Step 5b text layers carry an **accepted** flag (default false, migrated
  documents included). The selected layer shows a round toggle at its
  bounding-box top-right (✕ while unaccepted, ✓ once accepted); every layer keeps a
  visible box (orange dashed unaccepted, blue solid accepted, 2 px; 4 px when
  selected) and the layer list shows a ✕/✓
  badge. PNG export bakes only accepted visible text (background and raster
  fills always), the export panel warns about skipped layers, and
  `embed-v3/labelplus.txt` exports every unaccepted layer of every page that has
  one, in reading order with the top-centre anchor and bubble-derived group.
  Verified live on a
  synthetic page: accepting one of two layers left the other out of the PNG (its
  balloon showed only the scan), labelplus.txt held exactly that layer at
  `[0.686,0.279,1]`, un-accepting restored it, and the overwrite confirmation
  appeared on a second export. Full backend run: 247 passed + the known launcher
  failure; frontend build and oxlint clean apart from pre-existing warnings.

- Step 5b smart import cleanup now repaints the **balloon interior** instead of
  dilating the detected text mask, because those masks routinely stop short of the
  last glyphs. The fill is the balloon mask eroded by a quarter of the inferred
  font size (outline and margin preserved), clipped to the entry's own box inside a
  shared balloon. Background/foreground sampling moved to the balloon interior and
  uses its modal colour; the cleanup is declined when the interior contains
  anything but paper and lettering. Validation: synthetic 600×900 page with a short
  text mask fills the whole balloon and leaves the outline intact; 3 new tests.
- Step 5b smart import inherits the operator's **font and line height** from the
  text style panel (`Embed3ImportRequest.lineHeight`, default 1.2 em, range
  0.2–2.5) instead of the pitch measured from the source, so wrapping, fitting and
  rendering share one ratio. The panel now labels this ("Import uses font + line
  height") and its stored/default style starts at 1.2.
- The smart import preview dialog fills the viewport and its image has independent
  pan/zoom (wheel with cursor anchoring, drag, double-click fit, `+`/`-`/`0`,
  zoom controls with a percentage and Fit), so operators can inspect lettering
  without leaving the review. Choice changes keep the current view.
- Smart import cleanup is no longer skipped when a page already has raster fills.
  The dialog's **Remove old rasterized edits** switch clears the fill history
  before the new cleanup fills are written (`removeRaster`); unchecked, the new
  fills are appended and paint over the old ones. The tinted and cleaned previews
  both reflect the switch, and the apply is still one undo step.
- Smart import font sizes now match the source lettering. Three losses were fixed:
  the projection band measures glyph ink (~0.88 em across the 27 installed faces),
  so `typography()` divides by `INK_TO_EM = 0.88` instead of reporting the band;
  the text inset is 0.1 em while the cleanup fill keeps 0.25 em; and the fit
  bisects back up after its first success instead of stopping on a 0.85 step.
  Measured on a synthetic 48 px source with a 1.2-em target leading: roomy balloon
  1.01 em (was 0.88), normal balloon 0.96–1.01 (was 0.81–0.86), and a balloon that
  barely clears the source 0.82–0.85 (was 0.69–0.73, the rest is geometry).
  3 new tests pin the calibration, the fitted size and the two insets.

- Step 5b revised smart import: per-entry text/style/cleanup choices, basic
  outside-balloon layout, exact-mask tint/cleaned-result preview, conservative
  shared-balloon cleanup with robust background sampling, multiple related
  instance masks, and immutable child selection sources with copy-on-edit and
  fills that preserve the global user selection. Read-only sample analysis now
  accepts the eight inside-balloon regions instead of rejecting all of them.

- Step 5b **Remove all text layers** sits below New text / Smart import, confirms
  the current page and layer count, and removes only text layers through the
  existing autosave/undo history. Raster edits, selections and translation data
  are preserved; the action is disabled when empty or busy.

- Unified root launcher: `run.ps1 run|dev|download_models`, GNU-style `--port`
  and PowerShell `-Port`, separate development `--api-port` wired to the Vite
  proxy, loopback-only servers, startup/error checks and development process-tree
  cleanup. Bare `run.ps1` and `dev.ps1` remain compatible. Model prefetch reuses
  inference download helpers/cache paths, honours `.env` / `VISION_MODEL_DIR`,
  and does not load inference models or install optional dependencies.
  Validation: 17 new launcher/download tests pass; custom-port run/dev and API
  proxy smoke tests pass, including API-tree cleanup after an occupied UI port.
  Frontend build passes. Full backend run: 196 passed, 7 skipped, 1 existing
  availability-test failure because this environment lacks optional `torch`,
  `transformers`, `onnxruntime` and `huggingface_hub`; live weight downloads were
  not run.
- Workspace open (native folder picker + path box), natural page ordering, preview
  cache warming, `cut/project.json` autosave with atomic rename.
- Workspace restore: the last opened root is written to `.state/workspace.json`
  (gitignored, atomic replace) and dropped when the workspace is closed; the app
  lifespan reopens it at startup, so a page reload or a server restart lands in the
  same workspace. A missing, unreadable or vanished path just starts with nothing
  open instead of failing startup, and the file is read as `utf-8-sig` so a
  hand-edited file with a BOM still restores.
- Step 2 page: Konva viewer (wheel zoom, Space or middle-drag pan, 1 px strokes),
  crop box with resize handles (moved by arrow keys or X/Y fields), independent
  X/Y stretch, ±15° slider.
- Both canvases (`/align`, `/translate`) disable image smoothing once the preview
  is magnified past 1:1, so zoomed pixels render as hard squares; downscaled views
  stay smoothly interpolated.
- Reference-line tool: left-drag draws a line, toolbar reports the deviation and
  **Align** rotates to horizontal/vertical according to the line's orientation.
- Detection: tone + flood segmentation, robust edge fits, warnings for border
  contact / irregular outline / low confidence. ~0.4 s/page on 5100ÁE020 scans.
- Generation scopes: single page with `any` / `previous` / `next` / `custom` size;
  all pages with `individual` / `interior (2..n-1)` / `uniform` size policies.
- Export to `cut/` as PNG preserving source DPI + mode, `_align.json` manifest,
  overwrite confirmation, ~0.5 s/page.
- Index page at `/`, tool at `/align`, no cross-links between tools. The index
  lists Align & Crop, Translate, Embed, Organize and Upload as a vertical list; no
  page shows a "Step N" label, and the out-of-scope Clean page is gone from the
  index. Every implemented tool page has a top-left back arrow to the index;
  icon-only links pass `ariaLabel` to the shared `Link` component.
- Theme: dark (default) and light, toggled from every top bar and landing page,
  remembered per browser; Konva canvas chrome follows the theme via `--canvas-*`.
- Step 4 `/translate`: editable text-region boxes, source/translated text, type,
  reading order, and manual page/work context; local layout detection with a vision
  LLM fallback, context-aware translation, per-region OCR (local models or LLM),
  model/source staleness, token accounting, partial retries and cooperative
  cancellation. Human-edited regions, text, translations and summaries are
  protected when AI operations merge results.
- Step 4 export: `translate/labelplus.txt` with one heading per page that has at
  least one translated region and one label block per translated region (index,
  relative top-center, 1 = inside / 2 = outside bubble, translated text). Regions
  with no translated text are skipped, so pages without any translated region get
  no section at all. The same bytes are mirrored to `raw/labelplus.txt` (page
  discovery only reads image extensions, so the copy is never a page). UTF-8 BOM +
  CRLF; overwrite needs confirmation and an existing `raw/` copy also triggers it.
- Job bar elapsed timer: job snapshots carry `created` / `finished` timestamps, and
  `JobBar` ticks live while a job runs and keeps the total duration visible after
  it finishes (Step 2 keeps the finished bar briefly; Step 4 until dismissed).
- Step 4 batch safety: every phase warns before rewriting existing work. Detection
  asks first when the page already has regions; OCR and translation **Rewrite all**
  confirm when the current page or the batch already has text/translations.
  **Fill empty** is non-destructive and never prompts: OCR reads only regions with
  no original text and translation fills only regions with original text and no
  translation (including on retry). Human-added or edited regions, typed text and
  locked translations are always kept; "Clear detection" (keeps human/edited
  regions) and "Clear translations" reset the current page.
- Step 4 **Clear OCR text** confirms before emptying all original text, including
  manual edits, and resets OCR metadata. Boxes, edit flags, translations and their
  locks remain unchanged; empty edited boxes are eligible for the fill-missing
  OCR action. Per-region re-OCR is still an explicit replacement operation.
  `/api/translate/run` uses `missingOnly` for per-entry fill-missing behavior,
  separate from the existing whole-page `skipTranslated` option.
- Step 4 three-phase pipeline: bubble detection, OCR and translation are
  independently runnable for the current page or every page, each with its own
  model selector. Detection uses the local Koharu Layout RF-DETR Seg 2XL model
  (text/onomatopoeia/bubble/panel boxes + masks), OCR uses Baberu (ONNX, CPU) or
  manga-ocr, translation keeps the configured LLM profiles; the vision LLM stays
  available as a selectable detector and OCR model. `/api/vision/status` reports
  each local model's availability, weight download state and device, and the panel
  disables a model whose packages are missing. Verified on a colour cover and
  interior pages: ~2 s/page detection on a 5070 Ti, ~0.8 s/crop Baberu,
  ~0.1 s/crop manga-ocr.
- Step 4 layout masks are kept for embedding work: detection writes one union
  1-bit PNG per class (`translate/masks/<page>.text|bubble|panel.png`, 3–7 KB each)
  and records their size in the page sidecar; `/api/translate/pages/{id}/mask?kind=`
  serves them, and clearing detection deletes them. They sit at the detector's
  working resolution (e.g. 1085×1600), not glyph-perfect cutouts. Per-instance masks
  and containing-balloon associations are also persisted on translation entries;
  Step 5b uses these for source-guided layout and conservative solid-fill cleanup.
- Step 4 benchmarking: `python -m app.bench_vision <image>` runs the production
  detection request against every configured LLM profile and reports latency,
  tokens, regions and proxy size; `--models/--repeat/--timeout/--json` tune it.
- Step 4 profile tuning: `llm.profiles` entries may add `additional_parameters`
  (e.g. `reasoning_effort`, `max_tokens`) that are merged verbatim into every
  Responses request; `model`/`input` stay app-owned, `text` is merged with the
  structured-output format, and `stream: false` forces the buffered path. The AI
  panel's Reload button re-fetches `/api/llm/status`, which re-reads
  `config.json` on every call (no restart needed).
- Step 4 detection input: vision requests send a cached JPEG proxy capped at 1920 px
  long edge and quality 80 by default, configurable in `llm.image`
  (`maxSide` / `quality`) with a per-profile
  `image` override; originals are never uploaded, and the proxy cache key includes
  both settings.
- Step 4 layout: the left panel holds page info, AI actions and work/page context,
  the right panel holds the region list and editor, and LabelPlus export is a
  top-bar action that reports through toasts. Job progress uses the shared
  `JobBar` strip directly under the top bar (same place as Step 2); Step 4 keeps
  the strip after completion for its message, errors and retry action, and lets
  the user dismiss it.
- Step 4 right panel: speaker annotations are removed; the **Refine translation**
  switch replaces the region list/editor with every region's editable translation.
- Refine translation text boxes support Ctrl+Enter/Ctrl+Down to focus the next
  translation (wrapping to the first), Ctrl+Up to focus the previous translation,
  Ctrl+Left/Right to navigate pages without wrapping, and Shift+Delete to remove
  the focused region. Deletion focuses the following region (or the previous one
  when deleting the last), and page navigation focuses the new page's first
  translation. The refine-mode list has no per-region card border, and translation
  fields grow to fit their loaded and edited content.
- Step 4 region indices are display positions in reading order, not stored order
  values, and deleting a region compacts the remaining order values.
- All three page filmstrips scroll horizontally with mouse-wheel input while
  hovered, without changing canvas wheel-zoom behavior.
- Align, Translate and Embed keep the current page ID in the `?page=` URL query
  and restore it on load when it exists in the opened workspace.
- Selected translation boxes keep their Inside/Outside type color, with a thicker
  border and matching translucent fill; pressing Z toggles the selected box
  between types when focus is not in an editable field. Middle-click remains
  reserved for panning.
- Step 5b `/embed3`: keep the source scan as the background, build a union/subtract
  selection with a tolerance/grow bubble flood fill (enclosed holes included) and
  rectangle drags, then fill it with a sampled or chosen colour on one raster layer.
  Selection defaults are tolerance `10` and grow `2 px`, both adjustable in the
  right panel. Layers live in a left panel, tool and text settings in the right
  panel, and the default text style stays editable with nothing selected. The
  raster row carries a percentage button that cycles its opacity 100 % → 70 % → 0 %
  (the right panel keeps a continuous slider).
  Fills are a replayable op log; undo/redo covers fills, selection changes and text
  edits; autosave, page switching and unload flush dirty pages.
- Step 5b text: 27 fonts from `.fonts/` with cached samples, per-layer size/colour,
  vertical/horizontal shaping, top-centre-anchored rotation, `liga`/`dlig` toggle,
  multiple pixel-width border rings, layer ordering/visibility/opacity, automatic
  render on every change (with a retry action for stale layers), and translation
  smart import that keeps explicit line breaks and inherits only the chosen font.
  Raster and text
  layers both have their own
  opacity. Export flattens to `embed-v3/<page>.png` as grayscale or RGB and
  auto-renders dirty layers first.
- Step 5b smart import: source-derived typography and colour, Chinese segmented
  wrapping with punctuation penalties, actual-font fitting against balloon masks,
  non-destructive preview/apply with stale-proposal rejection and undo, optional
  safe solid fills stored as independent immutable masks, and per-fill hide/delete
  history. Older documents use box fitting until re-detected; model-based cleanup
  is available in review, while real-page accuracy tuning remains deferred.
- Step 5b performance: on a real 4262×6052 page a bubble click answers in ~0.1–0.15 s
  (a click that grabs the whole paper background selects ~21 M pixels and takes
  ~0.3–0.5 s), a rectangle click in ~0.07 s, and a repeated selection (page reload,
  undo) in ~0.02 s; the first click after opening a page takes 0.6–1.2 s while the
  scan is decoded and its fills replayed. A 25-glyph block renders in ~4–52 ms at
  24–96 px. Getting there needed the caches described under *Conventions*: the
  composited page, the accumulated selection mask, bounding-box mask work, per-plane
  overlay pixels and a stats sidecar next to each overlay PNG.
- Step 5b numeric fields (`Embed3NumberInput`, used by size, line height, spacing,
  rotation, border widths and text position) keep the typed text, apply nothing
  while typing, and commit once on Enter or blur — Escape reverts — so entering
  `12` into a min-4 field no longer becomes `42`. Text style fields stay enabled
  while autosave and auto-render run, so a background re-render cannot steal focus
  mid-entry.
- Workspace switching never shows the previous workspace's pixels: every page-scoped
  image URL carries a content stamp (`sourceVersion`, `UploadImage.version`), the
  embed layer images use their patch/mask file name, and JSON requests are sent with
  `cache: 'no-store'`. Before the fix `/api/pages/01/preview` had no version at all,
  so a new folder's page 01 was served from the browser cache for a year — verified
  with two workspaces whose page `01` produced a 3 KB and a 900 KB preview.
- Photoshop plugin (`ps-plugin/`, UXP panel, PS 25+): select a region, choose
  LaMa/AOT/RORem/FLUX.2 and padding/feather settings in a dialog; a local-model
  patch lands on a new `Inpaint patch N` layer over the selection box. It talks to
  `backend/app/patch_api.py` (`python -m app.patch_api`, shared server.port, also mounted
  in the main app) which owns crop planning and shared local-model execution, so the
  panel and the sidecar cannot drift. Pixels travel as base64 raw bytes both ways.
  A *Self-test pixels* button exercises the native path without model inference, and
  every step is traced to the UXP log and to `/api/patch/mark`
  (`%TEMP%\comfy-patch-trace.log`) so a native crash still says where it died.
- Step 6 `/organize`: sampled grayscale scan with a configurable ratio + confirmed
  in-place conversion, JPG/PNG compression with a quality/size cap, merged-JPG/PNG
  quality with an optional 10 MB default size cap (toggleable), `x`/`xc` censor
  split with compressed →
  original input priority, and upload batching that keeps title/spread pages and
  reports infeasible targets instead of guessing. Jobs can be run individually or
  chained with **Run all**; plans are shown before execution and generated folders
  are replaced only after confirmation.
- Step 6 merge quality/size: merged JPGs have their own quality plus an optional
  size cap (10 MB by default, toggleable in the UI); kept pages and merged batches
  both honour it, quality drops in steps of 5 to fit, and misses surface as
  warnings. **Run all** carries the same settings.
- Step 7 `/upload`: platform selector (Bilibili API, Xiaohongshu and E-Hentai
  browser handoffs), cookie storage with login probe, `final/`
  folder picker, cached thumbnail grid with select all/none, censored-variant
  exclusion, sequential Bilibili upload with progress/cancel, per-file URLs,
  copyable HTML/Markdown, optional Bilibili column-draft creation, and the
  Xiaohongshu Playwright handoff (one-time QR login, persistent profile, 18-image
  guard, images uploaded into the real composer, user finishes and publishes).
  E-Hentai creates an unpublished gallery from the first batch, appends the rest,
  natural-sorts, verifies the page list, and leaves the manage page open for
  title/category/tags and Publish; it takes a gallery title and category, limits
  to 2000 pages, validates per-format file sizes, and offers a cookie fallback
  when the login robot check blocks the dedicated handoff profile. The live Bilibili probe CLI is
  `python -m app.upload.probe`; a dummy-cookie check against the real `nav`
  endpoint returns `-101` and confirms the network/header path.
- 408 collected backend tests (406 pass; the known missing `dev.ps1` launcher
  test and a Windows temp-file-lock flake fail): launcher arguments/help, frontend build reuse/install/failure, model prefetch/cache/environment/
  failure handling, geometry, detection, generate/export, translation storage,
  LLM output validation, edit preservation, staleness, retries, cancellation,
  LabelPlus rendering and secret redaction, local vision registry/status,
  panel-based reading order and duplicate merging, layout detection into bubbles,
  OCR skip/overwrite/failure handling, legacy workflow prompt extraction,
  the plugin sidecar's local-model plan/remove/mark contract, lazy health,
  grayscale output, mask/context boundaries and model errors,
  step 5b bubble/hole selection, union/subtract, bounding-box
  mask parity with a full-page computation, prefix-cached selection masks,
  replayable fills, source-centred smart import, instance identity through
  deduplication/reading order, segmented wrapping and explicit breaks, ignored
  operator styles, inferred orientation/rotation/colour, ink containment,
  missing-glyph errors, optional cleanup snapshots and replay, balloon-interior
  cleanup with a short text mask, the style line height carried through import,
  ink-to-em size calibration with a fitted size that follows the source
  lettering, separate text and fill insets, replacing or merging existing raster
  fills, accepted-only PNG export with the unaccepted layers carried in
  `embed-v3/labelplus.txt`, preview cancellation and stale-proposal rejection,
  render-cache invalidation, rotation anchoring, border rings and PNG export,
  step 6 grayscale/compression/split/merge/run-all, step 7
  selection/censored exclusion, credential redaction, the Bilibili adapter
  contract, partial upload results, the Xiaohongshu browser registry/limit/
  handoff shape, E-Hentai registry, category, size/format/count, title,
  batch-splitting, fake-page gallery create/append/login-guard flows, and cookie
  parsing/injection, and local inpainting mask tiling, flat-colour prefill, the
  `/api/inpaint` contract and the RORem/FLUX.2 stable-diffusion.cpp command line.
  Frontend TypeScript build passes. 32 `node --test` cases cover pixel helpers
  (base64, alpha, mask normalisation/feathering, shaped buffers) and mocked panel
  model selection, availability, settings migration, seed validation, metadata
  validation, shaped/rectangular placement, layer placement/visibility and the
  self-test path. These are not live UXP tests.
  Latest full backend run: 316 passed, one pre-existing failure in
  `test_launcher_help_from_another_directory[dev.ps1]` because `dev.ps1` is absent
  from HEAD. The 87 embed/smart-import/inpainting tests pass; frontend build passes with the
  existing bundle-size warning.
  Synthetic-page browser checks cover preview/cancel/apply, font-only import,
  per-entry typography/cleanup choices, exact blue-tinted and cleaned-result
  preview pixels, temporary child selections, fill preserving the user selection,
  explicit copying and copy-on-edit subtraction without duplicate operations,
  parent removal/undo preserving fills, fill visibility/deletion, and persistence
  after reload. The loaded sample workspace was inspected read-only, not modified.

### TODO

- **Step 3 `/clean`**: deliberately out of scope  Ea Photoshop batch action does
  levels, background flattening and speck removal better than a hand-rolled page.
  The index page no longer lists it.
- **Step 4 OCR models still to wire** (the registry and the `ocr.py` seam are ready):
  [PaddleOCR-VL 1.6](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6) (0.9 B
  document VLM; needs its `trust_remote_code` modelling code and tag sanitising) and
  [Hayai OCR v2](https://huggingface.co/JustANormalTinkerer/hayai-ocr-v2)
  (`trust_remote_code`, extra SigLIP2-NaFlex processor download; its card now points
  at Hayai Nova). Watch for a `transformers` version clash when both are installed —
  isolate the offender behind a worker process if needed.
- **Step 4 follow-ups**: a manual "apply reading order" action after moving boxes
  (the detector order is geometric, ellipsis-only bubbles are not detected at the
  recommended thresholds), an "unload local models" action to free VRAM, and OCR
  for a hand-drawn selection without re-detecting the page.
- **Step 4 web-search follow-ups**: a cached, work-level research brief written into
  `translate/_work-context.json` (one search per work instead of per page) with a
  manual refresh in the AI panel; keeping a glossary/terminology file alongside it;
  surfacing collected `LLMReply.citations` in the job bar or page metadata so the
  operator can audit them; and a provider-agnostic fallback (Tavily/SearXNG) for
  endpoints with no native tool, which DeepSeek currently behaves as.
- **Step 5b follow-ups**: resumable import-review sessions/routes, finer glyph-mask
  refinement, furigana filtering, shared-balloon joint fitting,
  a real-page pass to tune source analysis and wrapping on colour covers and dense
  dialogue, cache/obsolete-instance/proposal garbage collection, and an optional
  "keep stale bitmap visible" editing mode. Editor model fills currently use the
  model's default prompt (no prompt field) and re-run inference for the same
  selection; result caching and an editable prompt are deferred. The erase brush
  only restores the source scan (it cannot partially restore a single fill) and has
  no freeform fill-brush counterpart. The "complete rasters are flattened" limitation is
  deliberate: exporting editable PSD text would be a new tool, not a tweak.
- **Step 6 follow-ups**: per-platform presets (quality / max KB / target), output
  thumbnails for each generated folder, and a dry-run report that lists the merge
  batches before writing them.
- **Step 7 follow-ups**: real-cookie probe for `upcover` vs `upload_bfs`, cover
  image upload (`banner_url`), manual drag-reorder before uploading, retry only the
  failed files, and per-platform presets. E-Hentai has a real-account pass for
  login, gallery creation, a one-batch upload, natural sort
  and verification; it still needs a real multi-batch append check and a follow-up
  option to append to an existing gallery or edit metadata from the utility. Its
  language/tag defaults currently assume a Chinese scanlation. Xiaohongshu needs a
  real-account pass (QR login, 1–18 images, draft leftovers on the composer) and a
  CDP option if the user prefers their everyday Chrome profile. If direct
  Bilibili cookies hit risk control, add a browser-CDP mode behind the same
  `PlatformAdapter.open()` seam.
- **Photoshop plugin follow-ups**: live verification of the local-model migration
  and the shaped paste, batch mode (run over
  every selection in a layer / all selected layers), and an inline
  before/after preview before inserting. It installs with `ps-plugin\install.ps1`
  (user fallback plugin folder, no UDT); publishing to the Marketplace would need
  a registered plugin id plus UDT → Package → `.ccx` (`ps-plugin/dist/`,
  gitignored), which only installs through Creative Cloud on CC-managed
  Photoshop builds. Verify the imaging calls on a CMYK page — only grayscale and
  RGB documents have been exercised.
- **Inpainting follow-ups**: RORem still starts a fresh CLI per 512 px tile, so
  the resident server could cover it if it is ever worth evicting FLUX (today it
  deliberately does not); flat-region pre-fill for uniform
  balloons (koharu's text-mask + polygon path) is partly done, and one server job
  per whole mask when it fits is still open, as is a UI/model selector in the
  browser. An idle timeout for the resident server was declined on purpose — it
  runs until `POST /api/inpaint/unload` or the owning process exits. Tune FLUX.3
  Q4_K output on real pages (the residual smear over removed lettering) and verify
  the optional Q4_K_M upsampler and higher quants, plus the tile-size dropdown in
  live Photoshop. Keep FLUX.3 on the `leejet` GGUF: sd.cpp cannot load the ComfyUI
  int8-convrot single file.
- **Perspective correction**: 4-point warp alongside angle+crop. `PageTransform` is
  versioned via `cut/project.json`; add fields with defaults so saved state still loads.
- **Undo/redo** in the editor (currently only per-page Reset).
- **Downstream working scale**: export `cut/` at e.g. 300 DPI while `scan/` stays at
  600 DPI as the archive.
- **Review pass**: mark pages `reviewed`, filter the filmstrip by unprocessed /
  warned pages, keyboard-only page flipping.
- **Robustness**: reject non-image inputs explicitly, cap concurrent previews per
  request, and add safer workspace job lifecycle handling.

### Ideas / direction

- Import/export bundles: folders now, later CBZ/PDF in and out; keep files plain so
  each step stays runnable standalone.
- Batch re-run after editing a shared setting (e.g. change the uniform size, rerun
  every page that used it) with a diff/preview before writing.
- Translation memory + terminology glossary shared across a series; feed it to
  translation prompts and later typesetting.
- Optional price estimates alongside the existing token totals; keep provider
  selection behind one adapter so a local model can be swapped in.
- Optional desktop packaging (Tauri/Electron) once the browser UX settles  Enot
  needed while localhost is enough.
