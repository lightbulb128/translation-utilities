# Local Text Removal (Photoshop)

UXP panel for Photoshop 25+. Select text, confirm, and a new layer covers that selection. The model fills the bounding box; the paste is clipped to the selection shape. LaMa is the default. AOT, RORem, FLUX.2 and FLUX.3 are the other choices. The panel does not run models. It calls the same `backend/app/inpaint/` pipeline as Embed v3, through `backend/app/patch_api.py`.

```
selection  ->  POST /api/patch/plan    ->  context crop
pixels     ->  POST /api/patch/remove  ->  remove_mask()
new layer  <-  raw patch bytes
```

## Setup

1. `.\run.ps1 download_models` once, if the weights are not already present.
2. `.\run.ps1 ps-plugin` (or `.\ps-plugin\start-server.ps1`). This reuses the main backend on `config.json`'s `server.port` (default `127.0.0.1:8030`). A standalone sidecar does not serve the web UI.
3. `.\ps-plugin\install.ps1`, then restart Photoshop. **Plugins > Local Text Removal**. UXP Developer Tool can load `ps-plugin/manifest.json` instead; enable Developer Mode first.

The installer copies the panel to `%APPDATA%\Adobe\UXP\Plugins\External\<id>\`. It writes BOM-free UTF-8 (a BOM makes UXP reject the manifest) and turns `PluginsInfo\v1\PS.json` into a directory. If that path is a readable cache file, Photoshop stops scanning the fallback folder and the panel disappears after a reboot. `-Uninstall` reverses both. Re-run the installer after editing the panel or changing `server.port`. It copies only the public URL, never `config.json`.

Old sidecars are rejected (`engine` must be `local-inpaint`, protocol 4). Restart the backend after updating.

## Use

Select the text, open the panel, **Generate patch**. The new layer is `Inpaint patch N`, directly above the layer you started from. Other layers keep their visibility. Ctrl+Z removes the patch.

| Option | Notes |
| --- | --- |
| Model | Unavailable models are disabled with a reason |
| Tile core | 256-1024, default 512. Hidden for FLUX.3, which uses one ~1 MP crop |
| Source | Document composite, or the active layer |
| Padding % | Extra context beyond the 128 px minimum (160 for FLUX.3). Default 0 |
| Feather | Fades the pasted edge inward |
| Prompt / seed | RORem and both FLUX models. Empty prompt uses the model default |
| Expand scene prompt | FLUX.3 only, off by default. Separate download, fails closed |
| Fast solid fill | On by default. Flat rings are filled with their median colour first |

FLUX.2 and FLUX.3 stay in GPU memory until the sidecar exits or `POST /api/inpaint/unload`. LaMa and AOT do not unload them. Cancel closes the dialog before generation; it does not stop a request already running. **Self-test pixels** writes a magenta patch and does not call a model.

Describe the finished scene for FLUX.3, not an edit instruction. Its transformer is the leejet Q4_K GGUF.

## Limits

- Loopback only. A new port needs a manifest permission. The installer adds `server.port`.
- Crops over 8192 px or 24 MP are refused.
- RGB and grayscale are supported. CMYK has not been verified.
- One run at a time. No queue.

## If it does not appear

| Symptom | What to do |
| --- | --- |
| Sidecar unreachable | Start `.\run.ps1 ps-plugin`. Connection must match `server.port` |
| Gone after a reboot | Re-run `install.ps1`. The UXP log should say `plugins added from user's fallback: 1` |
| Manifest has invalid JSON | A UTF-8 BOM got into `manifest.json`. Re-run `install.ps1` |
| Permission denied | `manifest.json` needs bare `localhost` and `127.0.0.1` entries |
| Photoshop quits | Last `[inpaint-patch]` line in the UXP log, or `%TEMP%\comfy-patch-trace.log` |

UXP log: `%APPDATA%\Adobe\Adobe Photoshop 2025\Logs\UXPLogs_*.log`.

Do not, in `main.js`: open a native `<dialog>.showModal()`, poll `app.activeDocument` from a timer, or write files inside `executeAsModal`. Any of those has crashed Photoshop 26. Icons must exist as `@1x` and `@2x` next to the manifest.

## HTTP

`GET /api/patch/health` returns `engine: "local-inpaint"`, `protocolVersion: 4`, and model availability. It does not load weights.

`POST /api/patch/plan` takes `{ box, pageWidth, pageHeight, padding?, model? }` and returns the crop and inner box in document pixels.

`POST /api/patch/remove` takes raw base64 pixels (`channels` 1 or 3), optional shape `mask`, `model`, `prompt`, `seed`, `flatFill`, `upsamplePrompt`, `tileSize`. Returns the inner rectangle only. 503 if the model is missing, 502 on a runtime error, 422 if the request is invalid.

`POST /api/patch/mark` appends one line to `%TEMP%\comfy-patch-trace.log`. The filename is historical. ComfyUI is not used.
