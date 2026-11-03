# AGENTS.md

Guidance for coding agents working in this repository. Human-facing docs live in
[README.md](README.md) — do not duplicate them here; this file carries what an
agent needs to act correctly and the project's living status.

**Keep this file current.** Whenever you finish (or start) meaningful work, update
[Status](#status): move items from TODO to Done, add new TODOs or ideas, and touch
the "Last updated" line. Before reporting a task as finished:

- [ ] `pytest -q` (backend) and `npm run build` (frontend) pass — or say why not
- [ ] Status reflects the change (Done / TODO), including anything deliberately deferred
- [ ] `Last updated` date refreshed

A task is not complete until this file matches reality.

Last updated: 2026-11-03

## What this is

Local-only manga translation tooling (Japanese → Chinese, scan → translated page).
A browser UI served from `http://127.0.0.1:8000` talks to a local Python service that
owns the pixel work and the filesystem, so saving writes straight to disk. The
workflow is split into four independent pages, one per pipeline step:

| Step | Route | Input → Output | State |
| ---- | ----- | -------------- | ----- |
| 2 Align & Crop | `/align` | `scan/` → `cut/` | implemented |
| 3 Clean | `/clean` | `cut/` → `clean/` | not started |
| 4 Translate | `/translate` | `clean/` → `translate/` | not started |
| 5 Embed | `/embed` | `translate/` → `embed/` | not started |

`/` is an index page linking to the steps. Tool pages never link to each other.

## Commands

```powershell
.\run.ps1                     # build UI if needed, serve 127.0.0.1:8000
.\dev.ps1                     # API --reload + Vite HMR on 5173 (proxies /api)

cd backend;  ..\.venv\Scripts\python.exe -m pytest -q     # tests (14 today)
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
  geometry.py  rotation/crop math — the single source of truth for frame sizes
  detect.py    sheet segmentation + edge-angle detection (returns a correction)
  imaging.py   decode / rotate+crop+scale / PNG encode
  workspace.py pages, project.json state, preview cache
  jobs.py      in-process ThreadPoolExecutor job runner (polled by the UI)
frontend/src/
  App.tsx      route switch (/ and /align), sets document.title
  pages/       HomePage (index), AlignPage (the tool)
  components/  CanvasEditor (Konva), Inspector (right panel), TopBar, Filmstrip…
  store.ts     zustand: workspace state, autosave, job polling, generate options
  api.ts       typed fetch wrappers — mirror changes here with models.py
```

Workspace on disk: `scan/` (never modified), `cut/` (step 2 output + `_align.json`),
`project.json` (per-page transforms, autosaved), `.cache/preview/` (JPEG proxies).

## Conventions that are easy to get wrong

- **Angle convention.** `PageTransform.angle` is the *correction* applied by
  `cv2.getRotationMatrix2D` — positive rotates content counter-clockwise. The
  detector returns the correction, not the observed tilt (a regression test guards
  this). The canvas draws the page with Konva `rotation={-angle}` because Konva's
  positive angle is clockwise.
- **Frame size.** After rotation the frame is the axis-aligned bounding box:
  `rotated_size(angle, w, h)` in Python, `rotatedSize()` in TS. They must agree;
  crop rects are expressed in that frame.
- **Never send full-resolution scans to the browser.** Serve `/api/pages/{id}/preview`
  (320 / 1600 / 3200 px long edge). Full resolution is only decoded during export.
- **No silent overwrites.** `POST /api/align/export` refuses when targets exist unless
  `overwrite: true`, and the UI must confirm first (`ConfirmOverwrite`).
- **Loopback only.** The backend holds filesystem access; keep it bound to
  127.0.0.1 and treat the opened workspace root as the security boundary.
- **One shared type surface.** Changing a request/response means editing both
  `backend/app/models.py` and `frontend/src/api.ts`.
- **Routing** is a ~40-line `pushState` helper (`lib/router.ts` + `components/Link.tsx`).
  Add a route in `App.tsx` and a card in `pages/HomePage.tsx`; the backend's SPA
  fallback already serves any path.
- **UI laws learned the hard way.** Konva transformer chrome is drawn in screen
  pixels — pass plain `1` for `borderStrokeWidth`; our own shapes use
  `{ strokeWidth: 1, strokeScaleEnabled: false }` so they stay 1 px at any zoom.
- `workspace_example/` is gitignored (copyrighted scans). Its `cut/` folder is
  **generated output**, not ground truth — it was overwritten during development.
  Do not treat it as a reference fixture.

## Status

### Done

- Workspace open (native folder picker + path box), natural page ordering, preview
  cache warming, `project.json` autosave with atomic rename.
- Step 2 page: Konva viewer (wheel zoom, Space or middle-drag pan, 1 px strokes),
  crop box with resize handles (moved by arrow keys or X/Y fields), independent
  X/Y stretch, ±15° slider.
- Reference-line tool: left-drag draws a line, toolbar reports the deviation and
  **Align** rotates to horizontal/vertical according to the line's orientation.
- Detection: tone + flood segmentation, robust edge fits, warnings for border
  contact / irregular outline / low confidence. ~0.4 s/page on 5100×7020 scans.
- Generation scopes: single page with `any` / `previous` / `next` / `custom` size;
  all pages with `individual` / `interior (2..n-1)` / `uniform` size policies.
- Export to `cut/` as PNG preserving source DPI + mode, `_align.json` manifest,
  overwrite confirmation, ~0.5 s/page.
- Index page at `/`, tool at `/align`, no cross-links between tools.
- 14 backend tests (geometry invariants, detection on synthetic pages, generate
  modes, export/overwrite guard).

### TODO

- **Step 3 `/clean`**: levels (percentile black/white point), background flattening,
  speck removal; before/after split view reusing the editor shell.
- **Step 4 `/translate`**: text/bubble detection, OCR (manga-oriented model),
  LLM translation with glossary context, editable per-bubble list.
- **Step 5 `/embed`**: bubble fill for bubble text, inpainting for text over art,
  font fit/typeset with per-region styles.
- **Perspective correction**: 4-point warp alongside angle+crop. `PageTransform` is
  versioned via `project.json`; add fields with defaults so saved state still loads.
- **Undo/redo** in the editor (currently only per-page Reset).
- **Downstream working scale**: export `cut/` at e.g. 300 DPI while `scan/` stays at
  600 DPI as the archive.
- **Review pass**: mark pages `reviewed`, filter the filmstrip by unprocessed /
  warned pages, keyboard-only page flipping.
- **Robustness**: cancel/debounce jobs, per-page error reporting in the job result,
  reject non-image inputs explicitly, cap concurrent previews per request.

### Ideas / direction

- Import/export bundles: folders now, later CBZ/PDF in and out; keep files plain so
  each step stays runnable standalone.
- Batch re-run after editing a shared setting (e.g. change the uniform size, rerun
  every page that used it) with a diff/preview before writing.
- Translation memory + character/terminology glossary shared across a series;
  the glossary feeds both the LLM prompt and the typesetting style.
- Cost/token tracking per chapter if cloud LLMs are used; keep provider selection
  behind one adapter so a local model can be swapped in.
- Optional desktop packaging (Tauri/Electron) once the browser UX settles — not
  needed while localhost is enough.
