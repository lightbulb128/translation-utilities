# ComfyUI Text Removal — Photoshop (UXP) plugin

Select a region on any layer, run the panel, confirm the settings, and the same
Flux Kontext removal workflow that `/embed` uses comes back as **a new pixel
layer covering exactly that selection**.

```
Photoshop (UXP panel)                Python sidecar                 ComfyUI
─────────────────────                ──────────────                 ───────
selection bounds  ──── POST /api/patch/plan ───►  plan_crop()   (bucket aspect + padding)
read crop pixels  ──── POST /api/patch/remove ─►  ComfyClient.remove_text ──► /prompt
new pixel layer   ◄─── raw patch bytes ────────  crop back to the box      ◄── /history
```

The plugin never duplicates the crop geometry or the workflow conversion: those
stay in `backend/app/comfy.py`, so the panel and Step 5 always behave the same.

## Requirements

| | |
| --- | --- |
| Photoshop | 25.0 or newer (developed against Photoshop 2025 / 26.8). **Not** PS CC 2019 — that host predates UXP. |
| UXP Developer Tool | free, from the Creative Cloud desktop app; needed to load an unpacked plugin, and **Developer Mode must be enabled** in its settings or Load fails |
| ComfyUI | the same instance `embed.json` points at (default `http://127.0.0.1:8188`) with `backend/app/workflows/remove_text.api.json` loaded |
| Python sidecar | `ps-plugin/start-server.ps1` (serves `backend/app/patch_api.py` on `127.0.0.1:8010`) |

## Setup

1. Start ComfyUI as usual.
2. Start the sidecar — keep the window open while you work:
   ```powershell
   .\ps-plugin\start-server.ps1          # http://127.0.0.1:8010
   ```
   (If the full app is already running on `:8000` it also serves these routes; set
   the panel's *Sidecar URL* to `http://127.0.0.1:8000`.)
3. Open **UXP Developer Tool** → enable Developer Mode (in *Settings*) →
   **Add Plugin** → pick `ps-plugin/manifest.json` → **Load**.
4. In Photoshop: **Plugins → ComfyUI Text Removal**.

Re-running *Unload* + *Load* in the UDT after an edit picks up the new code; the
plugin is not installed permanently until you **Package** it (unsigned plugins can
be loaded from the developer tool only).

## Using it

1. Select the text you want gone (any selection; its **bounding box** is used).
2. Open the panel. The confirmation dialog pops up on its own when a selection
   exists — otherwise press *Remove text in selection…*.
3. Adjust, if you want:

   | Option | Meaning |
   | --- | --- |
   | Source pixels | `Document composite` (what you see, the usual choice) or `Active layer only` |
   | Context padding % | extra surrounding page sent to the model so it can rebuild the background; defaults to `0` (selection plus the planner's minimum 24 px margin), `embed.json`'s `padding` only drives Step 5 |
   | Feather px | soft alpha ramp inside the patch edge; 0 = hard edge |
   | Prompt | the removal instruction; defaults to the workflow's own prompt |

4. **Generate patch**. The dialog shows each step (plan → read pixels → queue →
   place). A typical 700×1600 px selection takes 30–90 s on the local GPU.
5. A layer named `Comfy patch N` appears directly above the layer you started
   from, holding only the regenerated pixels. `Ctrl+Z` removes it.

Settings (server URL, padding, feather, source, prompt) are remembered per user.

## Notes and limits

- **Loopback only.** `manifest.json` lists the permitted hosts
  (`localhost` / `127.0.0.1`, bare and with the `8010`/`8000` ports) because UXP
  matches domain entries by host and silently denies a URL that has no matching
  entry ("Permission denied … Manifest entry not found"). Pointing the panel at
  another port needs a manifest change — UXP permissions are static.
- The patch is placed at the selection's document position, so it lines up no
  matter the zoom, canvas rotation or layer offset. Layers with effects or
  non-normal blend modes are still read as their raw pixels.
- Very large selections are refused by the sidecar (> 8192 px per side or
  24 MP) because the model only ever sees an ~1 MP bucket.
- The workflow needs the GPU to itself; requests are queued one at a time (the
  same global lock Step 5 uses).
- `embed.json` still decides the ComfyUI URL, workflow path, timeout and padding
  default — the panel only overrides padding per run.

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

Restart Photoshop once and **Plugins → ComfyUI Text Removal** is there on every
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
| Red dot, "Sidecar unreachable" | run `.\ps-plugin\start-server.ps1`; check nothing else owns port 8010 |
| "Permission denied … Manifest entry not found" | UXP matches domain entries by host — the bare `localhost` / `127.0.0.1` entries in `manifest.json` are the ones that work; reload after editing |
| "ComfyUI unreachable at …" | start ComfyUI, or fix `comfy.url` in `embed.json` |
| "workflow is neither a UI graph nor an API graph" | point `comfy.workflow` at a valid export |
| "the layer has no pixels under the selection" | the layer is empty there — switch *Source pixels* to the composite |
| Photoshop dies instantly | the last `[comfy-patch]` line in the UXP log (below) names the step; see *UXP pitfalls* |
| Panel loaded once, gone after a reboot | Photoshop's plugin cache came back — re-run `.\ps-plugin\install.ps1`; the log should say `Number of plugins added from user's fallback: 1` |

Two logs make a hard crash diagnosable, because Photoshop can die in native code
with no JavaScript error:

- `%APPDATA%\Adobe\Adobe Photoshop 2025\Logs\UXPLogs_*.log` — every step is logged
  with the `[comfy-patch]` prefix (UDT's console shows the same lines live).
- `%TEMP%\comfy-patch-trace.log` — the same steps posted to the sidecar, so the
  file survives even when the Photoshop log buffer does not.

**Self-test pixels** (under *Connection*) runs only the native half — read
selection → build image data → create layer → write a solid patch — in about a
second and without ComfyUI, which separates "Photoshop/UXP problem" from "model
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
→ `{ ok, comfyUrl, comfyReachable, workflowError, message, padding, prompt, timeout, maxSide }`

`POST /api/patch/mark` — `{ step }` → `{ ok }`; appends one timestamped line to
`%TEMP%\comfy-patch-trace.log` (the plugin's crash-proof breadcrumb trail).

`POST /api/patch/plan` — `{ box:{x,y,w,h}, pageWidth, pageHeight, padding? }`
→ `{ crop:{x,y,w,h}, inner:{x,y,w,h}, padding }` (both in document pixels)

`POST /api/patch/remove` — `{ cropWidth, cropHeight, inner:{x,y,w,h}, channels:1|3,
image:"<base64 raw chunky 8-bit pixels>", prompt? }`
→ `{ patch:"<base64 raw pixels>", width, height, channels, seconds, prompt }`

Raw pixels keep both sides simple: no PNG encoder in the UXP sandbox and no
image decoder in Python beyond `Image.frombytes`.
