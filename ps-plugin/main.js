/*
 * Local model text removal for Photoshop.
 *
 * Flow: the user selects a region on any layer, opens this panel, confirms a
 * small dialog (source pixels, padding, feather, prompt), and the panel asks the
 * local sidecar in `backend/app/patch_api.py` for a padded crop plan, hands it
 * the pixels, waits for the selected inpainting model and drops its patch on a new pixel layer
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

  const SETTINGS_KEY = "localPatch.settings.v1";
  const LEGACY_SETTINGS_KEY = "comfyPatch.settings.v3";
  const MODEL_IDS = ["lama", "aot", "rorem", "flux2", "flux3"];
  const TILE_SIZES = [256, 512, 768, 1024];
  const DEFAULT_SERVER = window.LocalPatchDefaultServer || "http://127.0.0.1:8030";
  const HEALTH_TIMEOUT = 6000;
  const PLAN_TIMEOUT = 20000;
  const REMOVE_TIMEOUT = 1860000;

  const state = {
    region: null,
    docId: null,
    layerId: null,
    server: DEFAULT_SERVER,
    serverDefaults: { prompts: {} },
    models: [],
    busy: false,
    wired: false,
  };

  const $ = (id) => document.getElementById(id);

  // --------------------------------------------------------------- crash trace

  // Native Imaging calls can take Photoshop down with no JS exception, so every
  // step is logged to the UXP log (`[inpaint-patch] …`) and posted to the sidecar,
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
      console.log("[inpaint-patch] " + message);
    } catch (error) {
      /* ignore */
    }
  }

  function loadSettings() {
    let stored = {};
    let legacy = false;
    try {
      const current = localStorage.getItem(SETTINGS_KEY);
      legacy = !current;
      stored = JSON.parse(current || localStorage.getItem(LEGACY_SETTINGS_KEY) || "{}") || {};
    } catch (error) {
      stored = {};
    }
    const server = typeof stored.server === "string" ? stored.server.trim().replace(/\/+$/, "") : "";
    const oldDefault = /^http:\/\/(?:127\.0\.0\.1|localhost):8010$/.test(server);
    return {
      server: server && !oldDefault ? server : DEFAULT_SERVER,
      padding: Number.isFinite(stored.padding) ? stored.padding : null,
      feather: Number.isFinite(stored.feather) ? stored.feather : 0,
      source: stored.source === "layer" ? "layer" : "composite",
      model: !legacy && MODEL_IDS.indexOf(stored.model) >= 0 ? stored.model : "lama",
      prompt: !legacy && typeof stored.prompt === "string" ? stored.prompt : "",
      seed: !legacy && Number.isInteger(stored.seed) && stored.seed >= 0 && stored.seed <= 2147483647 ? stored.seed : 0,
      flatFill: stored.flatFill !== false,
      upsamplePrompt: !legacy && stored.upsamplePrompt === true,
      tileSize: TILE_SIZES.indexOf(stored.tileSize) >= 0 ? stored.tileSize : 512,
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
  const normalizeSelection = pixelTools.normalizeSelection;
  const softenAlpha = pixelTools.softenAlpha;
  const withAlpha = pixelTools.withAlpha;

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
        if (!body || body.engine !== "local-inpaint" || body.protocolVersion !== 4 || !Array.isArray(body.models)) {
          throw new Error("This is an old or incompatible sidecar. Restart it with ps-plugin\\start-server.ps1.");
        }
        if (base !== current) {
          adoptServer(base);
          setLog("Using " + base + " (the other loopback spelling is blocked).", "ok");
        }
        state.serverDefaults = {
          prompts: body.prompts || {},
        };
        state.models = body.models;
        updateModelControls();
        if (body.ok) {
          setHealth("ok", body.message || "Local inpainting ready");
          if (!quiet) setLog(body.message || "Local inpainting ready", "ok");
        } else {
          setHealth("warn", body.message || "Local models not ready");
          setLog(body.message || "Local models are not ready", "error");
        }
        return body;
      } catch (error) {
        failure = error;
      }
    }
    state.models = [];
    updateModelControls();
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

  // Flatten the layer tree (group children included) so numbering, lookup and the
  // visibility guard see every layer.
  function collectLayers(items, out) {
    const list = out || [];
    if (!items) return list;
    for (let i = 0; i < items.length; i += 1) {
      const layer = items[i];
      list.push(layer);
      try {
        const children = layer.layers;
        if (children && children.length) collectLayers(children, list);
      } catch (error) {
        /* a non-group layer has no children */
      }
    }
    return list;
  }

  function findLayer(layers, id) {
    if (id === null || id === undefined) return null;
    for (let i = 0; i < layers.length; i += 1) {
      if (layers[i].id === id) return layers[i];
    }
    return null;
  }

  // Photoshop can hide sibling layers while a layer is created through the DOM;
  // remember what the operator had so the run never changes layer visibility.
  function snapshotVisibility(layers) {
    const snapshot = [];
    for (let i = 0; i < layers.length; i += 1) {
      try {
        snapshot.push({ layer: layers[i], visible: layers[i].visible });
      } catch (error) {
        /* unreadable layers are left alone */
      }
    }
    return snapshot;
  }

  function restoreVisibility(snapshot) {
    let restored = 0;
    for (let i = 0; i < snapshot.length; i += 1) {
      const entry = snapshot[i];
      try {
        if (entry.layer.visible !== entry.visible) {
          entry.layer.visible = entry.visible;
          restored += 1;
        }
      } catch (error) {
        /* a locked layer is not worth failing the patch over */
      }
    }
    return restored;
  }

  function nextPatchName(doc) {
    let highest = 0;
    const layers = collectLayers(doc.layers);
    for (let i = 0; i < layers.length; i += 1) {
      const match = /^(?:Comfy|Inpaint) patch (\d+)/.exec(layers[i].name || "");
      if (match) highest = Math.max(highest, parseInt(match[1], 10));
    }
    return "Inpaint patch " + (highest + 1);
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

  function generativeModel(model) {
    return model === "rorem" || model === "flux2" || model === "flux3";
  }

  function updateModelControls() {
    const model = $("model").value || "lama";
    const option = state.models.find(function (item) { return item.id === model; });
    const generative = generativeModel(model);
    MODEL_IDS.forEach(function (id) {
      const available = state.models.find(function (item) { return item.id === id; });
      $("model-" + id).disabled = !available || !available.available;
    });
    ["model", "padding", "feather", "source", "flat-fill", "tile-size"].forEach(function (id) {
      $(id).disabled = state.busy;
    });
    $("tile-size").disabled = state.busy || model === "flux3";
    $("upsample-field").classList.toggle("hidden", model !== "flux3");
    $("upsample-prompt").disabled = state.busy || model !== "flux3";
    $("prompt-label").textContent = model === "flux3"
      ? "Finished scene (empty uses model default)" : "Prompt (empty uses model default)";
    $("tile-hint").textContent = model === "flux3"
      ? "FLUX.3 uses one mask crop at about 1 MP with 160 px context, not tiled cores."
      : "Adds up to 128 px context per side. Larger tiles use more memory.";
    $("prompt-field").classList.toggle("hidden", !generative);
    $("seed-field").classList.toggle("hidden", !generative);
    $("prompt").disabled = state.busy || !generative;
    $("seed").disabled = state.busy || !generative;
    $("prompt").placeholder = state.serverDefaults.prompts[model] || "";
    $("model-detail").textContent = option
      ? (option.detail || (option.downloaded ? "Weights downloaded." : "Weights download on first use."))
        + (generative ? " Generative models may take several minutes." : " Direct inpainting; no prompt needed.")
      : "Check the sidecar connection to load model availability.";
    $("confirm-button").disabled = state.busy || !option || !option.available;
    $("cancel-button").disabled = state.busy;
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
    let solid = false;
    try {
      solid = !!(doc.selection && doc.selection.solid);
    } catch (error) {
      solid = false;
    }
    $("selection-line").textContent =
      region.w + " × " + region.h + " px at (" + region.x + ", " + region.y + ") · "
      + (grayDocument(doc) ? "grayscale page" : "color page") + " · "
      + (solid ? "whole rectangle" : "selection shape");

    const padding = settings.padding == null ? 0 : settings.padding;
    $("padding").value = String(padding);
    $("feather").value = String(settings.feather);
    $("source").value = settings.source;
    $("model").value = settings.model;
    $("prompt").value = settings.prompt;
    $("seed").value = String(settings.seed);
    $("flat-fill").checked = settings.flatFill;
    $("upsample-prompt").checked = settings.upsamplePrompt;
    $("tile-size").value = String(settings.tileSize);
    updateModelControls();
    setDialogStatus("");
    showDialog($("confirm"));
    setHint("Choose a local model and confirm the patch settings.");
  }

  function readDialogSettings() {
    const padding = Math.min(40, Math.max(0, Number($("padding").value) || 0));
    const feather = Math.min(64, Math.max(0, Number($("feather").value) || 0));
    const model = $("model").value;
    if (MODEL_IDS.indexOf(model) < 0) throw new Error("Choose a supported inpainting model.");
    const tileSize = Number($("tile-size").value);
    if (TILE_SIZES.indexOf(tileSize) < 0) throw new Error("Choose a supported tile size.");
    const seed = Number($("seed").value);
    if (generativeModel(model) && (!Number.isInteger(seed) || seed < 0 || seed > 2147483647)) {
      throw new Error("Seed must be an integer between 0 and 2147483647.");
    }
    const settings = {
      server: serverUrl(),
      padding: padding,
      feather: feather,
      source: $("source").value === "layer" ? "layer" : "composite",
      prompt: $("prompt").value.trim(),
      model: model,
      seed: generativeModel(model) ? seed : 0,
      flatFill: $("flat-fill").checked,
      upsamplePrompt: model === "flux3" && $("upsample-prompt").checked,
      tileSize: tileSize,
    };
    saveSettings(settings);
    return settings;
  }

  // ------------------------------------------------------------------- pixels

  async function readPixels(docId, colorSpace, source, layerId, bounds, selectionBox) {
    let shot = null;
    await trace("getPixels call " + bounds.w + "x" + bounds.h + " @" + bounds.x + "," + bounds.y
      + " " + colorSpace + " source=" + source
      + (selectionBox ? " shape=" + selectionBox.w + "x" + selectionBox.h + " @" + selectionBox.x + "," + selectionBox.y : ""));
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
        let selection = null;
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
        // The selection mask says which pixels of the box the paste may touch.
        // It is only an alpha source: the model still regenerates the whole box.
        // A solid rectangular selection needs no mask — it is opaque by definition.
        let solid = false;
        try {
          solid = !!(doc.selection && doc.selection.solid);
        } catch (error) {
          solid = false;
        }
        if (selectionBox && !solid && typeof imaging.getSelection === "function") {
          try {
            note("getSelection about to call");
            const mask = await imaging.getSelection({
              documentID: doc.id,
              sourceBounds: {
                left: selectionBox.x,
                top: selectionBox.y,
                right: selectionBox.x + selectionBox.w,
                bottom: selectionBox.y + selectionBox.h,
              },
            });
            try {
              const data = await mask.imageData.getData({ chunky: true });
              const actual = mask.sourceBounds || selectionBox;
              selection = {
                bytes: normalizeSelection(data, mask.imageData.componentSize, mask.imageData.components),
                left: Math.round(actual.left),
                top: Math.round(actual.top),
                width: mask.imageData.width,
                height: mask.imageData.height,
              };
              note("getSelection returned " + selection.width + "x" + selection.height
                + " at " + selection.left + "," + selection.top);
            } finally {
              mask.imageData.dispose();
            }
          } catch (error) {
            // A rectangular paste still works when the mask cannot be read.
            note("getSelection failed: " + describeError(error));
            selection = null;
          }
        }
        shot.selection = selection;
      },
      { commandName: "Read selection pixels" }
    );
    await trace("getPixels done " + shot.width + "x" + shot.height + " components=" + shot.components
      + " bytes=" + shot.bytes.length + " shape=" + (shot.selection ? "yes" : "no"));
    return shot;
  }

  // Align the document selection mask to the pasted box; outside the selection
  // it stays 0, so those pixels are never written to the new layer.
  function selectionAlpha(mask, box) {
    if (!mask || !mask.bytes || !mask.width || !mask.height) return null;
    const alpha = new Uint8Array(box.w * box.h);
    const left = Math.max(box.x, mask.left);
    const top = Math.max(box.y, mask.top);
    const right = Math.min(box.x + box.w, mask.left + mask.width);
    const bottom = Math.min(box.y + box.h, mask.top + mask.height);
    if (right <= left || bottom <= top) return { alpha: alpha, coverage: 0 };
    let sum = 0;
    for (let y = top; y < bottom; y += 1) {
      const source = (y - mask.top) * mask.width - mask.left;
      const target = (y - box.y) * box.w - box.x;
      for (let x = left; x < right; x += 1) {
        const value = mask.bytes[source + x];
        alpha[target + x] = value;
        sum += value;
      }
    }
    return { alpha: alpha, coverage: sum / (255 * box.w * box.h) };
  }

  // A shaped paste needs an alpha channel; a full rectangle (or an unreadable
  // mask) keeps the plain rectangular buffer, feathers included.
  function shapeAlpha(shot, box, feather) {
    const aligned = selectionAlpha(shot.selection, box);
    if (!aligned || aligned.coverage <= 0 || aligned.coverage >= 0.9999) return null;
    return softenAlpha(aligned.alpha, box.w, box.h, feather);
  }

  async function placePatch(docId, buffer, target, colorSpace, profile, feather, referenceId) {
    let preview = "";
    let layerName = "";
    let restored = 0;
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
        const layers = collectLayers(doc.layers);
        const visibility = snapshotVisibility(layers);
        const reference = findLayer(layers, referenceId)
          || (doc.activeLayers && doc.activeLayers[0])
          || null;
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
          const placement = constants.ElementPlacement && constants.ElementPlacement.PLACEBEFORE;
          if (reference && reference.id !== layer.id && placement && typeof layer.move === "function") {
            try {
              layer.move(reference, placement);
              note("moved " + layer.id + " above layer " + reference.id);
            } catch (error) {
              note("could not place above the reference layer: " + describeError(error));
            }
          }
          note("putPixels about to call");
          await imaging.putPixels({
            documentID: doc.id,
            layerID: layer.id,
            imageData: imageData,
            replace: false,
            targetBounds: { left: target.x, top: target.y },
            commandName: "Place inpaint patch",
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
          // Restore the operator's layer visibility before the modal commits, so a
          // new layer never leaves the rest of the stack hidden.
          restored = restoreVisibility(visibility);
          imageData.dispose();
        }
      },
      { commandName: "Local text removal" + (feather ? " (" + feather + " px feather)" : "") }
    );
    if (restored) note("restored visibility of " + restored + " layer(s)");
    await trace("place patch done " + layerName + (restored ? " (restored " + restored + " hidden layers)" : ""));
    return { preview: preview, layerName: layerName, restored: restored };
  }

  // ---------------------------------------------------------------------- run

  async function runRemoval() {
    note("runRemoval: entered");
    if (state.busy) return;
    let settings;
    try {
      settings = readDialogSettings();
    } catch (error) {
      setDialogStatus(describeError(error), "error");
      setLog(describeError(error), "error");
      return;
    }
    note("runRemoval: settings feather=" + settings.feather + " padding=" + settings.padding
      + " source=" + settings.source);
    state.busy = true;
    updateModelControls();
    $("run-button").disabled = true;
    setDialogStatus("Reading the selection…");
    await trace("run: start feather=" + settings.feather + " region=" + JSON.stringify(state.region));

    try {
      const doc = app.activeDocument;
      if (!doc || doc.id !== state.docId) throw new Error("the document changed; run the plugin again");
      const gray = grayDocument(doc);
      const colorSpace = gray ? "Grayscale" : "RGB";
      const profile = gray ? "Gray Gamma 2.2" : documentProfile(doc);

      setDialogStatus("Checking " + settings.model + " availability…");
      const health = await checkHealth(true);
      const option = state.models.find(function (item) { return item.id === settings.model; });
      if (!health || !option || !option.available) {
        throw new Error(option && option.detail ? option.detail : "Selected model is unavailable. Check the sidecar connection and local model installation.");
      }
      setDialogStatus("Planning the crop…");
      await trace("run: plan request padding=" + settings.padding + "% source=" + settings.source);
      const plan = await request(
        "/api/patch/plan",
        {
          box: state.region,
          pageWidth: Math.round(doc.width),
          pageHeight: Math.round(doc.height),
          padding: settings.padding / 100,
          model: settings.model,
        },
        PLAN_TIMEOUT
      );
      if (!plan || !plan.crop || !plan.inner) throw new Error("Invalid crop plan from the sidecar; restart it.");
      await trace("run: plan ok crop " + JSON.stringify(plan.crop));

      setDialogStatus("Reading " + plan.crop.w + " × " + plan.crop.h + " pixels…");
      note("run: about to read pixels");
      const shot = await readPixels(doc.id, colorSpace, settings.source, state.layerId, plan.crop, plan.inner);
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
      const inferenceMask = settings.model === "flux3" ? shapeAlpha(shot, plan.inner, 0) : null;

      setDialogStatus("Generating with " + option.label + "… First use may download weights; generative models can take several minutes.");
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
          mask: inferenceMask ? encodeBase64(inferenceMask) : null,
          model: settings.model,
          prompt: generativeModel(settings.model) ? settings.prompt : "",
          seed: settings.seed,
          flatFill: settings.flatFill,
          upsamplePrompt: settings.upsamplePrompt,
          tileSize: settings.tileSize,
        },
        REMOVE_TIMEOUT
      );
      if (!patch || patch.model !== settings.model || patch.width !== inner.w
        || patch.height !== inner.h || patch.channels !== channels) {
        throw new Error("The sidecar returned an unexpected patch model, size or channel count; restart it.");
      }
      await trace("run: patch received " + patch.width + "x" + patch.height + " channels=" + patch.channels);

      setDialogStatus("Placing the patch on a new layer…");
      const alpha = shapeAlpha(shot, plan.inner, settings.feather);
      const buffer = buildPatchBuffer(patch, patch.channels || channels, settings.feather, alpha);
      const target = { x: plan.inner.x, y: plan.inner.y, w: patch.width, h: patch.height };
      note("run: placing " + target.w + "x" + target.h + " components=" + buffer.components
        + (alpha ? " shaped" : " rectangular"));
      const placed = await placePatch(doc.id, buffer, target, colorSpace, profile, settings.feather, state.layerId);
      note("run: placed " + placed.layerName);

      const seconds = (Date.now() - started) / 1000;
      setDialogStatus("Done in " + seconds.toFixed(1) + " s.", "ok");
      setLog(
        placed.layerName + " · " + target.w + " × " + target.h + " px at (" + target.x + ", " + target.y + ")"
        + " · " + (alpha ? "selection shape" : "rectangle") + " · " + option.label
        + " · " + seconds.toFixed(1) + " s"
        + (placed.restored ? " · " + placed.restored + " hidden layers restored" : ""),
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
      updateModelControls();
      $("run-button").disabled = false;
      showDocumentState();
    }
  }

  // ------------------------------------------------------------------ self-test  // Exercises only the native calls (read pixels, build image data, create a
  // layer, write pixels) with a solid magenta patch — no model inference.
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
      const shot = await readPixels(doc.id, colorSpace, "composite", null, region, region);
      await trace("selftest: read ok " + shot.width + "x" + shot.height + " components=" + shot.components
        + " shape=" + (shot.selection ? "yes" : "no"));
      const target = { x: region.x, y: region.y, w: region.w, h: region.h };
      const solid = new Uint8Array(target.w * target.h * channels);
      for (let i = 0; i < solid.length; i += channels) {
        solid[i] = 255;
        if (channels === 3) {
          solid[i + 1] = 0;
          solid[i + 2] = 255;
        }
      }
      const alpha = shapeAlpha(shot, target, 0);
      const buffer = alpha
        ? { bytes: withAlpha(solid, channels, alpha), components: channels + 1 }
        : { bytes: solid, components: channels };
      await trace("selftest: place begin components=" + buffer.components);
      const active = doc.activeLayers && doc.activeLayers[0];
      const placed = await placePatch(doc.id, buffer, target,
        colorSpace, documentProfile(doc), 0, active ? active.id : null);
      await trace("selftest: place ok " + placed.layerName);
      setLog("Self-test passed — " + placed.layerName + " placed at (" + target.x + ", " + target.y + ")"
        + (alpha ? ", shaped like the selection." : ", as a rectangle.")
        + (placed.restored ? " " + placed.restored + " hidden layers restored." : ""), "ok");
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
    $("model").addEventListener("change", updateModelControls);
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
