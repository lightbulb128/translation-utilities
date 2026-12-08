# Local Text Removal — Photoshop (UXP) plugin

Select a region on any layer, run the panel, confirm the settings, and the
local inpainting model returns **a new pixel layer covering the selection**. The
model returns the selection's bounding box, but for non-rectangular
selections only the pixels inside the selected shape are pasted: a circular
lasso leaves a circular patch, and the pixels around it stay untouched. LaMa is
selected by default; AOT, RORem, FLUX.2 and FLUX.3 Image Klein are also
available. ComfyUI is no longer used.

```
Photoshop (UXP panel)                Python sidecar                 Shared inpainting
─────────────────────                ──────────────                 ─────────────────
selection bounds  ──── POST /api/patch/plan ───►  context crop (no resizing/buckets)
crop pixels       ──── POST /api/patch/remove ─►  selection mask ───► remove_mask()
selection mask    ──────────────────────────────  crop back to box ◄── LaMa/AOT/RORem/FLUX.2/FLUX.3
new pixel layer   ◄─── raw patch bytes ────────
     ▲ shape alpha from imaging.getSelection
```

The plugin never duplicates crop geometry or model execution: those stay in
`backend/app/patch_api.py` and the same `backend/app/inpaint/` pipeline used by
Embed v3.

## Requirements

| | |
| --- | --- |
| Photoshop | 25.0 or newer (developed against Photoshop 2025 / 26.8). **Not** PS CC 2019 — that host predates UXP. |
| Local models | the repo's Python environment with `backend/requirements-vision.txt`; LaMa/AOT support CPU or CUDA, RORem/FLUX models need the stable-diffusion.cpp CUDA runtime |
| UXP Developer Tool | optional alternative to `install.ps1`; enable **Developer Mode** before loading the unpacked panel |
| Python backend | Main app, or `ps-plugin/start-server.ps1`; both serve the same patch API on `config.json`'s `server.port` (default `127.0.0.1:8030`) |

## Setup

1. Install the local-model dependencies if needed; `.\run.ps1 download_models`
   prefetches all five model bundles and the generative runtime (not the optional
   prompt upsampler). FLUX.3 downloads its transformer from the ungated
   `leejet/flux-3-image-klein-GGUF` repository and needs the gated
   `black-forest-labs/flux-3-image-klein-comfy` license for its VAE and text
   encoder. See the root
   [README](../README.md#local-text-removal-models-mask-filling) for model details.
2. Start the backend — keep the window open while you work:
   ```powershell
   .\run.ps1 ps-plugin                   # http://127.0.0.1:8030 by default
   .\ps-plugin\start-server.ps1          # the same, called directly
   ```
   Both accept `--port` (`.\run.ps1 ps-plugin --port 1234`) or PowerShell's
   `-Port`.
   If the main app is already running, this reuses it instead of starting another
   server. Otherwise it starts the standalone patch API. Both use the same
   `server.port`; `-Port` can explicitly override the standalone launch.
   The standalone service does not serve the browser tools; stop it before
   starting the full app on that port, or start the full app first for both.
3. Run `.\ps-plugin\install.ps1` and restart Photoshop. Alternatively, open
   **UXP Developer Tool** → enable Developer Mode → **Add Plugin** →
   pick `ps-plugin/manifest.json` → **Load**.
4. In Photoshop: **Plugins → Local Text Removal**.

Re-running *Unload* + *Load* in the UDT after an edit picks up the new code; the
permanent copy installed with `install.ps1` instead needs that script re-run and
Photoshop restarted.

### Configuration and upgrades

Machine settings come from the repository-root `config.json`; see the root
[configuration reference](../README.md#configuration). There is no separate
Photoshop port setting. The installer reads only public server defaults, writes
the default URL into the installed plugin and adds that port to its manifest.
It never copies API keys or the private configuration. Reinstall after changing
`server.port`. An unpacked UDT install defaults to 8030; set Connection manually
and add manifest permissions if you use a custom port without the installer.

Saved default connections on port 8010 move to the new configured default.
Other saved custom URLs remain unchanged.

The manifest/plugin ID and panel entrypoint stay unchanged, so installing replaces
the existing panel. The menu label changes to **Local Text Removal**.
Restart the sidecar (or the main backend) too: the new panel requires
`engine: "local-inpaint"` / protocol 4 and refuses older sidecars, which cannot
honor the FLUX.3 mask/upsampling options. Restart the sidecar after updating.
The startup script detects old servers on its port and asks you to stop them.
Connection/source/padding/feather settings migrate; model selection starts at LaMa
and the old ComfyUI prompt is discarded. The obsolete ComfyUI configuration,
adapter and workflow have been removed.

## Using it

1. Select the text you want gone (any selection: rectangle, lasso, ellipse…).
   Everything inside the selection is replaced; the model works on its bounding
   box, but the paste is clipped to the selected shape.
2. Open the panel. The confirmation dialog pops up on its own when a selection
   exists — otherwise press *Remove text in selection…*.
3. Adjust, if you want:

   | Option | Meaning |
   | --- | --- |
   | Inpainting model | LaMa Manga (default), AOT, RORem mixed, FLUX.2 Klein 4B or FLUX.3 Image Klein; unavailable choices are disabled with a reason |
   | Tile core size | 256, 512 (default), 768 or 1024 px with up to 128 px context per side; disabled for FLUX.3, which uses one crop at about 1 MP with 160 px context |
   | Source pixels | `Document composite` (what you see, the usual choice) or `Active layer only` |
   | Context padding % | margin is the larger of 128 px (160 for FLUX.3) and this percentage of the selection's longest edge; defaults to `0`; clipped at page edges |
   | Feather px | fades the pasted edge inward by this many pixels (along the selection outline, or the patch border for a full rectangle); 0 = hard edge |
   | Prompt / seed | RORem and both FLUX models; empty prompt uses that model's default, seed 0 by default; change the seed for another variation |
   | Expand scene prompt locally | FLUX.3 only, off by default; downloads/uses the optional prompt upsampler |
   | Fast solid fill for uniform areas | shared flat-color prefill, enabled by default; disable to force model processing of flat areas |

   FLUX.3 uses a Q4_K GGUF transformer, the INT8 ConvRot Qwen3-VL text encoder,
   the FLUX.2 VAE and the AusBoss outpaint LoRA at 1.5. Describe the **finished
   scene**, not an edit command. Selected pixels are gray in the reference; the
   model reconstructs the crop, then only selected pixels are pasted back with
   colour correction.
   Its local Q4_K_M prompt upsampler is optional and unloads before diffusion
   starts. Enabling it downloads an extra 5.63 GB language model, 0.92 GB vision
   projector, instructions and Windows Vulkan llama.cpp runtime on first use.
   Failures stop generation instead of silently using an unexpanded prompt.
   FLUX.2/RORem prompts are unchanged.

4. **Generate patch**. The dialog shows each step (availability → plan → read pixels
   → generate → place). First use may download weights; generative models can
   take several minutes. FLUX.2/FLUX.3 then stay loaded in GPU memory, so later
   patches with the same model skip the reload; switching between the two FLUX
   models reloads once, and LaMa/AOT never unload them. Controls are disabled
   while the request runs; Cancel closes the settings before generation, not an
   in-flight model run. To free that VRAM, stop the sidecar (or call
   `POST /api/inpaint/unload` with an empty body).
5. A layer named `Inpaint patch N` appears **directly above the layer you started
   from** (even inside a group), holding only the regenerated pixels inside the
   selection. Every other layer keeps the visibility it had. `Ctrl+Z` removes the
   patch.

Settings (server URL, model, padding, feather, source, prompt, seed and prefill)
are remembered per user. Numbering recognizes existing `Comfy patch N` layers.

## Notes and limits

- **Loopback only.** `manifest.json` lists the permitted hosts
  (`localhost` / `127.0.0.1`, bare and with explicit ports) because UXP
  matches domain entries by host and silently denies a URL that has no matching
  entry ("Permission denied … Manifest entry not found"). Pointing the panel at
  another port needs a manifest change — UXP permissions are static. The installer
  adds `server.port` automatically; explicit Connection overrides may need a
  manual manifest update.
- The patch is placed at the selection's document position, so it lines up no
  matter the zoom, canvas rotation or layer offset. Layers with effects or
  non-normal blend modes are still read as their raw pixels.
- **Layer placement and visibility.** The new layer is moved directly above the
  layer the panel was opened on (`ElementPlacement.PLACEBEFORE`), including when
  that layer sits inside a group; `Inpaint patch N` numbering also counts patch
  layers inside groups. Photoshop can hide the other layers while a layer is
  created through the DOM, so the panel snapshots every layer's visibility first
  and restores it before the change commits — a layer you had hidden stays
  hidden, and the log reports how many were restored.
- **Shaped paste.** The panel reads the selection with `imaging.getSelection` and
  writes an alpha channel from it (8/16/32-bit masks supported), so the new layer
  only contains the selected pixels. A `selection.solid` rectangle is opaque by
  definition and skips the mask read; a mask Photoshop refuses to return (or a
  document without `getSelection`) falls back to the plain rectangle. FLUX.3
  receives the readable shape as its inference mask too, preserving holes in its
  gray reference. Other models still use the selection's bounding box, so the generated pixels under the
  shape were produced without seeing the box's interior; on busy artwork the shape
  edge can therefore show a slight seam. Grow the selection a little beyond the
  text and use a couple of feather pixels to blend.
- Crop payloads above 8192 px per side or 24 MP are refused before inference.
  Except for FLUX.3's single 1 MP crop, model processing uses the chosen core size with 128 px context; only the
  selected box is returned and no context pixels are pasted.
  Larger cores need more memory/computation per tile but may use fewer tiles;
  small selections are not enlarged to the chosen maximum. RORem separately
  resizes crops to its model resolution (512 px by default).
- Keep other GPU-heavy jobs idle while generating. The plugin allows one run at
  a time, but the sidecar does not provide a separate job queue or cancellation.
- RGB and grayscale pixel transport is preserved. CMYK host behavior and the
  migrated panel's live UXP behavior still need manual Photoshop verification.

## Installing it permanently (no UXP Developer Tool)

Photoshop side-loads *unpacked* UXP plugins from a per-user folder — its own startup
log names it (`upic::Loading plugins from user fallback plugins folder`):

```
%APPDATA%\Adobe\UXP\Plugins\External\<plugin-id>\
```

So installing is a copy:

```powershell
.\ps-plugin\install.ps1              # copies the panel into that folder
.\ps-plugin\install.ps1 -Uninstall   # removes it again
```

Restart Photoshop once and **Plugins → Local Text Removal** is there on every
launch, with no developer tool in sight. Re-run the script after editing the plugin
(Photoshop reads the folder at startup, so a restart picks up changes).

### Why the installer also touches `PluginsInfo\PS.json`

Copying the folder is not enough — Photoshop keeps a plugin cache next to it:

```
%APPDATA%\Adobe\UXP\PluginsInfo\v1\PS.json        {"plugins":[]}
```

Adobe's Universal Plugin Installer writes that file and records only
Creative-Cloud-installed plugins. Once it exists, Photoshop trusts it — the log
says `Zero plugins found in user's PluginsInfo file` and it **never scans
`Plugins\External` again**, so the panel vanishes on the next start (exactly what
happened after the first reboot). When the file is unreadable instead, Photoshop
logs `Failed to read plugin info file: …PS.json`, rebuilds its list from the
fallback folders and reports `Number of plugins added from user's fallback: 1`.

Since Creative Cloud cannot manage a Photoshop installed outside its own folders,
that cache will always be empty here. `install.ps1` therefore keeps `PS.json` as a
**directory** (containing a `README.txt` explaining why) — a directory can never be
read or rewritten as the cache, so the folder scan stays on across reboots.
`install.ps1 -Uninstall` removes the directory and restores an empty cache file.

To confirm it worked, check the newest
`%APPDATA%\Adobe\Adobe Photoshop 2025\Logs\UXPLogs_*.log` for:

```
upic::Loading plugins from user fallback plugins folder: …\Adobe\UXP\Plugins\External
upic::Number of plugins added from user's fallback: 1
```

### Why the installer writes UTF-8 without a BOM

UXP reads `manifest.json` as raw UTF-8 and refuses one that starts with a
byte-order mark. The plugin folder is in the right place, yet the log shows
`Manifest has invalid JSON` / `Failed to parse the manifest.json file.` and the
next line counts `Number of plugins added from user's fallback: 0`, so nothing
appears under **Plugins**. Windows PowerShell's `Set-Content -Encoding UTF8`
writes that BOM (PowerShell 7 does not), which is why `install.ps1` writes the
manifest and `lib\connection.js` through `Write-Utf8NoBom` and re-reads the
manifest to confirm its first byte is `{`. The files in this folder are BOM-free,
so the plain copy of everything else is fine.

Two other paths exist but do not work for an unsigned plugin:
- `<Photoshop>\Required\UXP\<id>\` is scanned (its manifest is parsed) but the plugin
  is never listed, because that folder is for Adobe's signed built-ins.
- A packaged `.ccx` (UDT **⋯ → Package**) installs through Creative Cloud, which only
  handles apps inside its own install locations — it does not see a Photoshop
  installed elsewhere (e.g. `C:\Softwares\Adobe\…`). Packaging is still the route to
  publish: that needs a plugin id from the Developer Distribution portal.

The sidecar is separate from the plugin and still has to run:
`.\ps-plugin\start-server.ps1`. To have it ready after login, drop a shortcut to
that script into `shell:startup`. If it is not running, the panel simply shows a red
dot and "Sidecar unreachable" instead of failing silently.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "Plugin Load Failed" in UDT | enable Developer Mode in the UDT; check the `@1x`/`@2x` icon files exist and that every manifest `path` resolves |
| Red dot, "Sidecar unreachable" | run `.\ps-plugin\start-server.ps1`; check Connection matches `config.json`'s `server.port` (default 8030) |
| "Permission denied … Manifest entry not found" | UXP matches domain entries by host — the bare `localhost` / `127.0.0.1` entries in `manifest.json` are the ones that work; reload after editing |
| Model unavailable / disabled | install the optional model dependencies and run `.\run.ps1 download_models`; check the selected model's reason |
| Old or incompatible sidecar | stop the old sidecar/backend, restart it, and reload the installed panel |
| Model runtime / out-of-memory error | close other GPU jobs, try LaMa/AOT or a smaller selection; details appear in the dialog |
| "the layer has no pixels under the selection" | the layer is empty there — switch *Source pixels* to the composite |
| Photoshop dies instantly | the last `[inpaint-patch]` line in the UXP log (below) names the step; see *UXP pitfalls* |
| Panel loaded once, gone after a reboot | Photoshop's plugin cache came back — re-run `.\ps-plugin\install.ps1`; the log should say `Number of plugins added from user's fallback: 1` |
| Folder installed but no **Plugins → Local Text Removal** | the log says `Manifest has invalid JSON` — a UTF-8 BOM slipped into `manifest.json`; re-run `.\ps-plugin\install.ps1` (it now writes BOM-free and verifies the first byte) and restart Photoshop |

Two logs make a hard crash diagnosable, because Photoshop can die in native code
with no JavaScript error:

- `%APPDATA%\Adobe\Adobe Photoshop 2025\Logs\UXPLogs_*.log` — every step is logged
  with the `[inpaint-patch]` prefix (UDT's console shows the same lines live).
- `%TEMP%\comfy-patch-trace.log` — the same steps posted to the sidecar, so the
  file survives even when the Photoshop log buffer does not. The historical file
  name is retained for compatibility; no ComfyUI process is involved.

**Self-test pixels** (under *Connection*) runs only the native half — read
selection pixels and the selection mask → build image data → create layer →
write a solid magenta patch shaped like the selection — in about a
second and without model inference, which separates "Photoshop/UXP problem" from "model
problem".

## UXP pitfalls this panel already works around

Learned the hard way on Photoshop 26.8.1 / UXP 8.3.0 — keep them in mind when
editing `main.js`:

- **No native `<dialog>.showModal()`.** A click on a button inside a modal dialog
  never reaches JavaScript and takes Photoshop down (`dynamic-torqnative.dll`,
  `0xc000041d`). The confirmation sheet is a plain `<div>` overlay.
- **Never poll host DOM getters from a timer.** A 2 s `setInterval` reading
  `app.activeDocument` / `activeLayers` crashed Photoshop after ~30–60 s idle.
  Refresh on panel events instead.
- **No file I/O inside `executeAsModal`.** Writing the trace file while holding
  the modal state crashed the host; inside a modal only `console.log` is used.
- **Icons are resolved as `@1x`/`@2x` siblings** of the manifest path; a missing
  variant rejects the whole manifest ("invalid object").
- **Network domains:** bare hostnames are what UXP matches; a list of
  `http://127.0.0.1:8010`-style entries alone is refused.
- **Native form controls need explicit heights.** UXP's `<select>`/`<input>`/
  `<textarea>` collapse to their content and clip the text otherwise — hence the
  `min-height` blocks in `styles.css`.

## HTTP contract

`GET /api/patch/health`
→ `{ engine:"local-inpaint", protocolVersion:4, ok, models, defaultModel:"lama",
message, padding:0, context:128, prompts:{rorem,flux2,flux3}, timeout, maxSide }`

`models` carries the shared registry's availability/download state and reason.
Checking health never loads a model or downloads weights.

`POST /api/patch/mark` — `{ step }` → `{ ok }`; appends one timestamped line to
`%TEMP%\comfy-patch-trace.log` (the plugin's crash-proof breadcrumb trail).

`POST /api/patch/plan` — `{ box:{x,y,w,h}, pageWidth, pageHeight, padding?, model? }`
→ `{ crop:{x,y,w,h}, inner:{x,y,w,h}, padding, context }` (both boxes in document pixels)

`POST /api/patch/remove` — `{ cropWidth, cropHeight, inner:{x,y,w,h}, channels:1|3,
image:"<base64 raw chunky 8-bit pixels>", model?:"lama"|"aot"|"rorem"|"flux2"|"flux3",
prompt?, seed?:0, flatFill?:true, upsamplePrompt?:false,
mask?:"<base64 raw 8-bit inner.w * inner.h selection bytes>", tileSize?:256|512|768|1024 }`
→ `{ patch:"<base64 raw pixels>", width, height, channels, seconds, prompt, model, seed }`

`inner` is crop-relative here. The server uses the optional shape mask inside that
rectangle, or a white rectangle if omitted,
and `tileSize` defaults to 512 for requests that omit it. The server
inpaints the padded RGB crop, and returns exactly `inner.w × inner.h` pixels,
converted back to grayscale for `channels:1`. Missing model dependencies return
503; generative runtime errors return 502; invalid requests return 422.

For FLUX.3 the panel sends its readable, unfeathered selection shape; final paste
still uses the local alpha channel and optional inward feather. Other models
retain the rectangular inference mask. Missing masks retain rectangular behavior.

Raw pixels keep both sides simple: no PNG encoder in the UXP sandbox and no
image decoder in Python beyond `Image.frombytes`.
