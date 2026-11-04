/*
 * ComfyUI text removal for Photoshop.
 *
 * Flow: the user selects a region on any layer, opens this panel, confirms a
 * small dialog (source pixels, padding, feather, prompt), and the panel asks the
 * local sidecar in `backend/app/patch_api.py` for a padded crop plan, hands it
 * the pixels, waits for the Flux Kontext patch and drops it on a new pixel layer
 * exactly over the selection.
 *
 * The plugin only speaks JSON: raw pixels travel base64 encoded, which keeps the
 * UXP side free of PNG encoders and works with the DOM's Imaging API.
 */

(function () {
  "use strict";

  const photoshop = require("photoshop");
  const app = photoshop.app;
  const core = photoshop.core;
  const constants = photoshop.constants;
  const imaging = photoshop.imaging;
  const entrypoints = require("uxp").entrypoints;

  const SETTINGS_KEY = "comfyPatch.settings.v3";
  const DEFAULT_SERVER = "http://127.0.0.1:8010";
  const HEALTH_TIMEOUT = 6000;
  const PLAN_TIMEOUT = 20000;
  const REMOVE_TIMEOUT = 900000;

  const state = {
    region: null,
    docId: null,
    layerId: null,
    server: DEFAULT_SERVER,
    serverDefaults: { prompt: "" },
    busy: false,
    wired: false,
  };

  const $ = (id) => document.getElementById(id);

  // --------------------------------------------------------------- crash trace

  // Native Imaging calls can take Photoshop down with no JS exception, so every
  // step is logged to the UXP log (`[comfy-patch] …`) and posted to the sidecar,
  // whose file survives even when Photoshop's own log buffer does not.
  async function trace(message) {
    note(message);
    try {
      fetch(serverUrl() + "/api/patch/mark", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ step: message }),
      }).catch(function () {
        /* the sidecar may be down; the run reports that on its own */
      });
    } catch (error) {
      /* tracing must never break the run */
    }
  }

  // ------------------------------------------------------------------ settings

  // console-only marker for code that runs inside executeAsModal, where async
  // host or file work is risky; the HTTP trace is written before the modal.
  function note(message) {
    try {
      console.log("[comfy-patch] " + message);
    } catch (error) {
      /* ignore */
    }
  }

  function loadSettings() {
    let stored = {};
    try {
      stored = JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}") || {};
    } catch (error) {
      stored = {};
    }
    return {
      server: typeof stored.server === "string" && stored.server.trim() ? stored.server.trim() : DEFAULT_SERVER,
      padding: Number.isFinite(stored.padding) ? stored.padding : null,
      feather: Number.isFinite(stored.feather) ? stored.feather : 0,
      source: stored.source === "layer" ? "layer" : "composite",
      prompt: typeof stored.prompt === "string" ? stored.prompt : "",
    };
  }

  function saveSettings(settings) {
    try {
      localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
    } catch (error) {
      /* a full plugin store must not break the run */
    }
  }

  // ------------------------------------------------------------------- helpers

  // lib/pixels.js — base64 and alpha plumbing, also covered by node --test
  const pixelTools = window.ComfyPatchPixels;
  const encodeBase64 = pixelTools.encodeBase64;
  const dropAlpha = pixelTools.dropAlpha;
  const buildPatchBuffer = pixelTools.buildPatchBuffer;

  function setLog(message, kind) {
    const log = $("log");
    log.textContent = message || "";
    log.className = "log" + (kind ? " log--" + kind : "");
  }

  function setDialogStatus(message, kind) {
    const line = $("dialog-status");
    line.textContent = message || "";
    line.className = "log" + (kind ? " log--" + kind : "");
  }

  function setHint(message) {
    $("hint").textContent = message;
  }

  function setHealth(kind, title) {
    const dot = $("health-dot");
    dot.className = "dot dot--" + kind;
    dot.title = title || "";
  }

  function serverUrl() {
    const input = $("server");
    const value = (input && input.value ? input.value : state.server) || DEFAULT_SERVER;
    state.server = value.trim().replace(/\/+$/, "") || DEFAULT_SERVER;
    return state.server;
  }

  // UXP matches the manifest's network domains by host, so "127.0.0.1" and
  // "localhost" can disagree about which entry applies. Try the other spelling
  // before giving up.
  function alternateServer(url) {
    if (url.indexOf("127.0.0.1") >= 0) return url.replace("127.0.0.1", "localhost");
    if (url.indexOf("localhost") >= 0) return url.replace("localhost", "127.0.0.1");
    return "";
  }

  function adoptServer(url) {
    $("server").value = url;
    state.server = url;
    const settings = loadSettings();
    settings.server = url;
    saveSettings(settings);
  }

  function describeError(error) {
    if (!error) return "unknown error";
    if (typeof error === "string") return error;
    if (error.message) return error.message;
    return String(error);
  }

  function withTimeout(promise, ms, label) {
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error(label + " timed out")), ms);
      promise.then(
        (value) => {
          clearTimeout(timer);
          resolve(value);
        },
        (error) => {
          clearTimeout(timer);
          reject(error);
        }
      );
    });
  }

  // ---------------------------------------------------------------------- http

  async function request(path, payload, timeoutMs, base) {
    const url = (base || serverUrl()) + path;
    const method = payload === undefined ? "GET" : "POST";
    const init = { method: method, headers: { "Content-Type": "application/json" } };
    if (payload !== undefined) {
      init.body = JSON.stringify(payload);
    }
    const response = await withTimeout(fetch(url, init), timeoutMs, path);
    const text = await response.text();
    let body = null;
    try {
      body = text ? JSON.parse(text) : null;
    } catch (error) {
      body = null;
    }
    if (!response.ok) {
      const detail = body && body.detail ? body.detail : text || "HTTP " + response.status;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return body;
  }

  async function checkHealth(quiet) {
    const current = serverUrl();
    const alternative = alternateServer(current);
    const candidates = alternative ? [current, alternative] : [current];
    let failure = null;
    for (let i = 0; i < candidates.length; i += 1) {
      const base = candidates[i];
      try {
        const body = await request("/api/patch/health", undefined, HEALTH_TIMEOUT, base);
        if (base !== current) {
          adoptServer(base);
          setLog("Using " + base + " (the other loopback spelling is blocked).", "ok");
        }
        state.serverDefaults = {
          prompt: body.prompt || "",
        };
        if (body.ok) {
          setHealth("ok", body.message || "ComfyUI ready");
          if (!quiet) setLog(body.message || "ComfyUI ready", "ok");
        } else {
          setHealth("warn", body.message || "ComfyUI not ready");
          setLog(body.message || body.workflowError || "ComfyUI is not ready", "error");
        }
        return body;
      } catch (error) {
        failure = error;
      }
    }
    const message = describeError(failure);
    setHealth("bad", message);
    setLog(
      "Sidecar unreachable at " + current + " — " + message
      + (/permission|manifest/i.test(message)
        ? "\nUXP blocked the URL: add the host to requiredPermissions.network.domains in manifest.json, then reload the plugin."
        : "\nStart it with ps-plugin\\start-server.ps1."),
      "error"
    );
    return null;
  }

  // ------------------------------------------------------------------ document

  function grayDocument(doc) {
    try {
      return String(doc.mode) === String(constants.DocumentMode.GRAYSCALE);
    } catch (error) {
      return false;
    }
  }

  function documentProfile(doc) {
    try {
      const name = doc.colorProfileName;
      if (typeof name === "string" && name && name !== "None") return name;
    } catch (error) {
      /* fall through */
    }
    return "sRGB IEC61966-2.1";
  }

  function clipToCanvas(bounds, doc) {
    const left = Math.max(0, Math.round(Math.min(bounds.left, bounds.right)));
    const top = Math.max(0, Math.round(Math.min(bounds.top, bounds.bottom)));
    const right = Math.min(Math.round(doc.width), Math.round(Math.max(bounds.left, bounds.right)));
    const bottom = Math.min(Math.round(doc.height), Math.round(Math.max(bounds.top, bounds.bottom)));
    if (right - left < 4 || bottom - top < 4) return null;
    return { x: left, y: top, w: right - left, h: bottom - top };
  }

  function nextPatchName(doc) {
    let highest = 0;
    const layers = doc.layers || [];
    for (let i = 0; i < layers.length; i += 1) {
      const match = /^Comfy patch (\d+)/.exec(layers[i].name || "");
      if (match) highest = Math.max(highest, parseInt(match[1], 10));
    }
    return "Comfy patch " + (highest + 1);
  }

  function showDocumentState() {
    let doc = null;
    try {
      doc = app.activeDocument;
    } catch (error) {
      doc = null;
    }
    if (!doc) {
      $("doc-line").textContent = "No document open.";
      $("run-button").disabled = state.busy;
      return null;
    }
    const layer = (doc.activeLayers && doc.activeLayers[0]) || null;
    const mode = String(doc.mode || "");
    $("doc-line").textContent =
      doc.name + " · " + Math.round(doc.width) + " × " + Math.round(doc.height) + " px · " + mode
      + (layer ? " · layer “" + layer.name + "”" : "");
    $("run-button").disabled = state.busy;
    return doc;
  }

  // -------------------------------------------------------------------- dialog

  function showDialog(dialog) {
    dialog.classList.remove("hidden");
    try {
      const first = dialog.querySelector("input, select, textarea, button");
      if (first && typeof first.focus === "function") first.focus();
    } catch (error) {
      /* focus is a nicety */
    }
  }

  function closeDialog(dialog) {
    dialog.classList.add("hidden");
  }

  function openDialog() {
    note("openDialog: clicked");
    const doc = showDocumentState();
    if (!doc) {
      setHint("Open a document first.");
      return;
    }
    let bounds = null;
    try {
      bounds = doc.selection ? doc.selection.bounds : null;
    } catch (error) {
      bounds = null;
    }
    if (!bounds) {
      setHint("Make a selection around the text first, then press the button.");
      return;
    }
    const region = clipToCanvas(bounds, doc);
    if (!region) {
      setHint("The selection is empty or outside the canvas.");
      return;
    }

    state.region = region;
    state.docId = doc.id;
    state.layerId = doc.activeLayers[0] ? doc.activeLayers[0].id : null;

    const settings = loadSettings();
    $("selection-line").textContent =
      region.w + " × " + region.h + " px at (" + region.x + ", " + region.y + ") · "
      + (grayDocument(doc) ? "grayscale page" : "color page");

    const padding = settings.padding == null ? 0 : settings.padding;
    $("padding").value = String(padding);
    $("feather").value = String(settings.feather);
    $("source").value = settings.source;
    $("prompt").value = settings.prompt || state.serverDefaults.prompt;
    setDialogStatus("");
    showDialog($("confirm"));
    setHint("Confirm the patch settings to queue the job.");
  }

  function readDialogSettings() {
    const padding = Math.min(40, Math.max(0, Number($("padding").value) || 0));
    const feather = Math.min(64, Math.max(0, Number($("feather").value) || 0));
    const settings = {
      server: serverUrl(),
      padding: padding,
      feather: feather,
      source: $("source").value === "layer" ? "layer" : "composite",
      prompt: $("prompt").value.trim(),
    };
    saveSettings(settings);
    return settings;
  }

  // ------------------------------------------------------------------- pixels

  async function readPixels(docId, colorSpace, source, layerId, bounds) {
    let shot = null;
    await trace("getPixels call " + bounds.w + "x" + bounds.h + " @" + bounds.x + "," + bounds.y
      + " " + colorSpace + " source=" + source);
    await core.executeAsModal(
      async function () {
        const doc = app.activeDocument;
        if (!doc || doc.id !== docId) throw new Error("the document changed");
        const options = {
          documentID: doc.id,
          sourceBounds: {
            left: bounds.x,
            top: bounds.y,
            right: bounds.x + bounds.w,
            bottom: bounds.y + bounds.h,
          },
          componentSize: 8,
          colorSpace: colorSpace,
        };
        if (source === "layer" && layerId) {
          options.layerID = layerId;
        }
        note("getPixels about to call, layerID=" + (options.layerID || "composite"));
        const result = await imaging.getPixels(options);
        note("getPixels returned " + result.imageData.width + "x" + result.imageData.height
          + " components=" + result.imageData.components);
        try {
          const data = await result.imageData.getData({ chunky: true });
          const pixels = data instanceof Uint8Array ? data : Array.from(data);
          const actual = result.sourceBounds || options.sourceBounds;
          shot = {
            bytes: pixels,
            left: Math.round(actual.left),
            top: Math.round(actual.top),
            width: result.imageData.width,
            height: result.imageData.height,
            components: result.imageData.components,
          };
        } finally {
          result.imageData.dispose();
        }
      },
      { commandName: "Read selection pixels" }
    );
    await trace("getPixels done " + shot.width + "x" + shot.height + " components=" + shot.components
      + " bytes=" + shot.bytes.length);
    return shot;
  }

  async function placePatch(docId, buffer, target, colorSpace, profile, feather) {
    let preview = "";
    let layerName = "";
    const expected = target.w * target.h * buffer.components;
    if (buffer.bytes.length !== expected) {
      throw new Error("patch buffer is " + buffer.bytes.length + " bytes, expected " + expected);
    }
    await trace("place patch: " + target.w + "x" + target.h + " @" + target.x + "," + target.y
      + " components=" + buffer.components + " bytes=" + buffer.bytes.length + " " + colorSpace);
    await core.executeAsModal(
      async function () {
        const doc = app.activeDocument;
        if (!doc || doc.id !== docId) throw new Error("the document changed while rendering");
        note("createImageDataFromBuffer about to call");
        const imageData = await imaging.createImageDataFromBuffer(buffer.bytes, {
          width: target.w,
          height: target.h,
          components: buffer.components,
          colorSpace: colorSpace,
          colorProfile: profile,
        });
        note("createImageDataFromBuffer returned");
        try {
          layerName = nextPatchName(doc);
          note("createLayer about to call " + layerName);
          const layer = await doc.createLayer(constants.LayerKind.NORMAL, { name: layerName });
          note("createLayer returned id=" + layer.id);
          note("putPixels about to call");
          await imaging.putPixels({
            documentID: doc.id,
            layerID: layer.id,
            imageData: imageData,
            replace: false,
            targetBounds: { left: target.x, top: target.y },
            commandName: "Place Comfy patch",
          });
          note("putPixels returned");
          if (colorSpace === "RGB") {
            try {
              note("encodeImageData about to call");
              const encoded = await imaging.encodeImageData({ imageData: imageData, base64: true });
              note("encodeImageData returned");
              if (typeof encoded === "string" && encoded) {
                preview = "data:image/jpeg;base64," + encoded;
              }
            } catch (error) {
              preview = "";
            }
          }
        } finally {
          imageData.dispose();
        }
      },
      { commandName: "ComfyUI text removal" + (feather ? " (" + feather + " px feather)" : "") }
    );
    await trace("place patch done " + layerName);
    return { preview: preview, layerName: layerName };
  }

  // ---------------------------------------------------------------------- run

  async function runRemoval() {
    note("runRemoval: entered");
    if (state.busy) return;
    const settings = readDialogSettings();
    note("runRemoval: settings feather=" + settings.feather + " padding=" + settings.padding
      + " source=" + settings.source);
    state.busy = true;
    $("confirm-button").disabled = true;
    $("run-button").disabled = true;
    setDialogStatus("Reading the selection…");
    await trace("run: start feather=" + settings.feather + " region=" + JSON.stringify(state.region));

    try {
      const doc = app.activeDocument;
      if (!doc || doc.id !== state.docId) throw new Error("the document changed; run the plugin again");
      const gray = grayDocument(doc);
      const colorSpace = gray ? "Grayscale" : "RGB";
      const profile = gray ? "Gray Gamma 2.2" : documentProfile(doc);

      setDialogStatus("Planning the crop…");
      await trace("run: plan request padding=" + settings.padding + "% source=" + settings.source);
      const plan = await request(
        "/api/patch/plan",
        {
          box: state.region,
          pageWidth: Math.round(doc.width),
          pageHeight: Math.round(doc.height),
          padding: settings.padding / 100,
        },
        PLAN_TIMEOUT
      );
      await trace("run: plan ok crop " + JSON.stringify(plan.crop));

      setDialogStatus("Reading " + plan.crop.w + " × " + plan.crop.h + " pixels…");
      note("run: about to read pixels");
      const shot = await readPixels(doc.id, colorSpace, settings.source, state.layerId, plan.crop);
      if (!shot) throw new Error("Photoshop returned no pixel data");
      note("run: pixels read, encoding " + shot.bytes.length + " bytes");

      const inner = {
        x: plan.inner.x - shot.left,
        y: plan.inner.y - shot.top,
        w: plan.inner.w,
        h: plan.inner.h,
      };
      if (
        inner.x < 0 || inner.y < 0
        || inner.x + inner.w > shot.width || inner.y + inner.h > shot.height
      ) {
        throw new Error("the layer has no pixels under the selection; try the document composite");
      }
      const channels = shot.components >= 3 ? 3 : 1;
      const pixels = dropAlpha(shot.bytes, shot.components, channels);

      setDialogStatus("Queued on ComfyUI — this usually takes 30–90 s…");
      const started = Date.now();
      await trace("run: enqueue crop=" + shot.width + "x" + shot.height + " inner=" + JSON.stringify(inner)
        + " bytes=" + pixels.length + " channels=" + channels);
      const patch = await request(
        "/api/patch/remove",
        {
          cropWidth: shot.width,
          cropHeight: shot.height,
          inner: inner,
          channels: channels,
          image: encodeBase64(pixels),
          prompt: settings.prompt,
        },
        REMOVE_TIMEOUT
      );
      await trace("run: patch received " + patch.width + "x" + patch.height + " channels=" + patch.channels);

      setDialogStatus("Placing the patch on a new layer…");
      const buffer = buildPatchBuffer(patch, patch.channels || channels, settings.feather);
      const target = { x: plan.inner.x, y: plan.inner.y, w: patch.width, h: patch.height };
      note("run: placing " + target.w + "x" + target.h + " components=" + buffer.components);
      const placed = await placePatch(doc.id, buffer, target, colorSpace, profile, settings.feather);
      note("run: placed " + placed.layerName);

      const seconds = (Date.now() - started) / 1000;
      setDialogStatus("Done in " + seconds.toFixed(1) + " s.", "ok");
      setLog(
        placed.layerName + " · " + target.w + " × " + target.h + " px at (" + target.x + ", " + target.y + ")"
        + " · " + seconds.toFixed(1) + " s",
        "ok"
      );
      if (placed.preview) {
        $("result-image").src = placed.preview;
        $("result-caption").textContent = placed.layerName + " · Ctrl+Z undoes it";
        $("result").classList.remove("hidden");
      }
      closeDialog($("confirm"));
      setHint("Patch placed. Select another region to keep going.");
    } catch (error) {
      setDialogStatus(describeError(error), "error");
      setLog(describeError(error), "error");
      await trace("run: FAILED " + describeError(error));
    } finally {
      state.busy = false;
      $("confirm-button").disabled = false;
      $("run-button").disabled = false;
      showDocumentState();
    }
  }

  // ------------------------------------------------------------------ self-test  // Exercises only the native calls (read pixels, build image data, create a
  // layer, write pixels) with a solid magenta patch — no ComfyUI, a second or two.
  async function runSelfTest() {
    note("selftest: clicked");
    if (state.busy) return;
    const doc = showDocumentState();
    if (!doc) {
      setLog("Open a document first.", "error");
      return;
    }
    let bounds = null;
    try {
      bounds = doc.selection ? doc.selection.bounds : null;
    } catch (error) {
      bounds = null;
    }
    const region = bounds ? clipToCanvas(bounds, doc) : null;
    if (!region) {
      setLog("Make a selection first — the self-test uses it as the patch area.", "error");
      return;
    }
    state.busy = true;
    $("run-button").disabled = true;
    $("selftest-button").disabled = true;
    const gray = grayDocument(doc);
    const colorSpace = gray ? "Grayscale" : "RGB";
    const channels = gray ? 1 : 3;
    try {
      await trace("selftest: begin " + region.w + "x" + region.h + " " + colorSpace);
      const shot = await readPixels(doc.id, colorSpace, "composite", null, region);
      await trace("selftest: read ok " + shot.width + "x" + shot.height + " components=" + shot.components);
      const target = { x: region.x, y: region.y, w: region.w, h: region.h };
      const solid = new Uint8Array(target.w * target.h * channels);
      for (let i = 0; i < solid.length; i += channels) {
        solid[i] = 255;
        if (channels === 3) {
          solid[i + 1] = 0;
          solid[i + 2] = 255;
        }
      }
      await trace("selftest: place begin");
      const placed = await placePatch(doc.id, { bytes: solid, components: channels }, target,
        colorSpace, documentProfile(doc), 0);
      await trace("selftest: place ok " + placed.layerName);
      setLog("Self-test passed — " + placed.layerName + " placed at (" + target.x + ", " + target.y + ").", "ok");
    } catch (error) {
      await trace("selftest: FAILED " + describeError(error));
      setLog("Self-test failed: " + describeError(error), "error");
    } finally {
      state.busy = false;
      $("run-button").disabled = false;
      $("selftest-button").disabled = false;
      showDocumentState();
    }
  }

  // --------------------------------------------------------------------- init

  function wireUi() {
    if (state.wired) return;
    state.wired = true;
    const settings = loadSettings();
    state.server = settings.server;
    $("server").value = settings.server;

    if (!imaging || typeof imaging.getPixels !== "function" || typeof imaging.putPixels !== "function") {
      setLog("This Photoshop build has no Imaging API (needs 24.0+). Update Photoshop.", "error");
    }

    $("run-button").addEventListener("click", openDialog);
    $("toggle-connection").addEventListener("click", function () {
      $("connection").classList.toggle("hidden");
    });
    $("cancel-button").addEventListener("click", function () {
      closeDialog($("confirm"));
      setHint("Cancelled. The selection is unchanged.");
    });
    $("confirm-button").addEventListener("click", runRemoval);
    // Refresh the header when the user touches the panel instead of polling:
    // repeated host DOM reads from a timer are what took Photoshop down.
    document.body.addEventListener("pointerdown", function () {
      if (!state.busy) showDocumentState();
    });
    $("recheck").addEventListener("click", async function () {
      setLog("Checking " + serverUrl() + " …");
      const settings = loadSettings();
      settings.server = serverUrl();
      saveSettings(settings);
      await checkHealth(false);
    });
    $("selftest-button").addEventListener("click", runSelfTest);
  }

  entrypoints.setup({
    panels: {
      comfyPatchPanel: {
        create() {
          wireUi();
        },
        async show() {
          wireUi();
          showDocumentState();
          await checkHealth(true);
          const doc = showDocumentState();
          let bounds = null;
          try {
            bounds = doc && doc.selection ? doc.selection.bounds : null;
          } catch (error) {
            bounds = null;
          }
          if (bounds) {
            openDialog();
          } else {
            setHint("Make a selection around the text, then press the button.");
          }
        },
        hide() {
          closeDialog($("confirm"));
        },
      },
    },
  });
})();
