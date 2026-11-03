# Manga Translation Utilities

Local-only web app for the non-scanning half of a traditional manga translation
workflow. Runs in your browser (`127.0.0.1`) while a small Python service owns the
files, so **Save writes straight to disk** — no download prompts.

> Working on this repo with an agent? Read [AGENTS.md](AGENTS.md) first — it holds
> the conventions, current TODO and status, and must be updated when work lands.

The workflow is split into four pages, one per step. Each page opens the same
workspace folder, reads what the previous step produced and writes the next
artifact:

| Step | Page | Input | Output | Status |
| ---- | ---- | ----- | ------ | ------ |
| 2 | **Align & Crop** (`/align`) | `scan/` | `cut/` | implemented |
| 3 | Clean (`/clean`) | `cut/` | `clean/` | planned |
| 4 | Translate (`/translate`) | `clean/` | `translate/` | planned |
| 5 | Embed (`/embed`) | `translate/` | `embed/` | planned |

`http://127.0.0.1:8000/` is an index page that links to each step; the tool pages
have no cross-links, so each one stands on its own. Routing is a small
`pushState` helper ([router.ts](frontend/src/lib/router.ts)) — add a path per new
tool and an entry in [HomePage.tsx](frontend/src/pages/HomePage.tsx).

## Requirements

- Windows, Python 3.11+ (a `.venv` with the deps already exists in this repo)
- Node.js 20+ (only to build the frontend)

## Run

```powershell
.\run.ps1              # builds the UI if needed, serves http://127.0.0.1:8000
```

Development (auto-reload API + Vite HMR on http://127.0.0.1:5173):

```powershell
.\dev.ps1
```

Then open a workspace: choose the folder that contains `scan/` (or a folder of
images directly). Pages are listed in natural filename order.

## Workspace layout

```
<workspace>/
  scan/                 raw scans — never modified
  cut/                  step 2 output (+ _align.json manifest)
  project.json          per-page transforms, autosaved
  .cache/preview/       downscaled JPEG proxies (regenerated as needed)
```

`project.json` is human-readable; deleting it simply resets every page to
"unprocessed". Images stay plain PNG files, so any step can be run standalone.

## Step 2: Align & Crop

**Nothing is computed on load.** A page opens at angle `0` with the crop covering
the whole scan, exactly as scanned. You rotate/crop by hand, or ask for a proposal.

### Generating a proposal

**Generate this page** detects the paper sheet on the current page and applies one
of four size rules:

- `Any size` — keep the detected crop.
- `Fit to previous page` / `Fit to next page` — take that neighbour's crop size
  (its saved crop, or its own detection when it has not been processed yet) and
  centre the new crop on this page.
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
- Crop: drag the corner/edge handles, or type X/Y/Width/Height (arrow keys move it
  by 1 px). Guides show thirds; the area outside the crop is dimmed.
- Reference line: **left-drag anywhere on the canvas** to draw a line along a
  printed edge or text baseline (the line is drawn in page coordinates, so the
  wheel still zooms while you drag). A toolbar shows how far the line is from
  horizontal/vertical; **Align** rotates the page by exactly that amount, choosing
  horizontal or vertical from the line's own orientation. `Esc` clears the line.
- Stretch: independent Scale X / Scale Y (aspect lock by default).
- Keyboard: `[` / `]` rotate by 0.01° (`Shift` = 0.001°), arrow keys nudge the crop
  by 1 px (`Shift` = 10 px), `Q` / `E` change page, `G` generate current page,
  `Ctrl+E` export all. Scroll to zoom, hold `Space` or drag with the **middle
  mouse button** to pan the viewport.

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
| GET | `/api/jobs/{id}` | job progress |

## Tests

```powershell
cd backend
..\.venv\Scripts\python.exe -m pytest -q
```

Covers rotation-sign conventions (the detector must return the *correction*, not
the tilt), crop clamping, and the generate/export pipeline including the
overwrite guard.

## Known limitations

- Detection assumes the sheet is visible against a darker scanner background. A
  full-bleed cover (page 01 in the sample) is detected only roughly and is
  reported as low confidence.
- No perspective (corner) correction yet — the transform model is angle + crop +
  stretch. A 4-point warp can be added without breaking saved state.
- Undo/redo is not implemented; `Reset` restores the current page to the raw scan.
- Only step 2 exists; the rail shows steps 3–5 as placeholders.
