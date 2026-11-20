const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const pixels = require("../lib/pixels.js");

const script = fs.readFileSync(path.join(__dirname, "..", "main.js"), "utf8");
const html = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");

function harness(options = {}) {
  const elements = new Map();
  for (const match of html.matchAll(/id="([^"]+)"/g)) {
    const classes = new Set();
    elements.set(match[1], {
      value: "", checked: false, disabled: false, textContent: "", listeners: {},
      classList: {
        add: (value) => classes.add(value),
        remove: (value) => classes.delete(value),
        contains: (value) => classes.has(value),
        toggle(value, enabled) {
          if (enabled === undefined) enabled = !classes.has(value);
          if (enabled) classes.add(value); else classes.delete(value);
        },
      },
      addEventListener(name, callback) { this.listeners[name] = callback; },
      querySelector() { return null; },
    });
  }
  elements.get("model").value = "lama";
  const stored = new Map(Object.entries(options.stored || {}));
  const requests = [];
  const placed = [];
  const imageData = [];
  const moves = [];
  let reads = 0;
  let maskReads = 0;
  let panel;
  const models = ["lama", "aot", "rorem", "flux2", "flux3"].map((id) => ({
    id, label: id, available: id !== options.unavailable, downloaded: true,
    detail: id === options.unavailable ? "missing model dependencies" : null,
  }));
  // A nested group exercises the recursive layer walk: "Sketch" starts hidden.
  const sketch = { id: 10, name: "Sketch", visible: false };
  const group = { id: 9, name: "Artwork", visible: true, layers: [sketch] };
  const patchLayer = { id: 8, name: "Comfy patch 2", visible: true };
  const background = { id: 7, name: "Background", visible: true };
  const tree = [group, patchLayer, background];
  const flat = [group, sketch, patchLayer, background];
  const doc = {
    id: 1, name: "Synthetic", width: 100, height: 100, mode: "RGB",
    colorProfileName: "sRGB IEC61966-2.1",
    selection: {
      bounds: { left: 10, top: 10, right: 14, bottom: 14 },
      solid: options.solid === undefined ? options.selection === "full" : options.solid,
    },
    layers: tree, activeLayers: [patchLayer],
    async createLayer(kind, settings) {
      placed.push(settings);
      if (options.hostHidesLayers) flat.forEach((layer) => { layer.visible = false; });
      const created = { id: 3, name: settings.name, visible: true };
      created.move = (reference, placement) => moves.push({ reference: reference.id, placement });
      flat.push(created);
      return created;
    },
  };
  const imaging = {
    async getPixels(settings) {
      reads += 1;
      return {
        sourceBounds: settings.sourceBounds,
        imageData: {
          width: 12, height: 12, components: 3,
          async getData() { return new Uint8Array(12 * 12 * 3).fill(255); },
          dispose() {},
        },
      };
    },
    async getSelection(settings) {
      maskReads += 1;
      if (options.selection === null) throw new Error("no selection pixels");
      const width = settings.sourceBounds.right - settings.sourceBounds.left;
      const height = settings.sourceBounds.bottom - settings.sourceBounds.top;
      let mask;
      if (options.selection === "full") {
        mask = new Uint8Array(width * height).fill(255);
      } else {
        // a ring: only the inner pixels are selected
        mask = new Uint8Array(width * height);
        for (let y = 1; y < height - 1; y += 1) {
          for (let x = 1; x < width - 1; x += 1) mask[y * width + x] = 255;
        }
      }
      return {
        sourceBounds: settings.sourceBounds,
        imageData: {
          width, height, components: 1, componentSize: options.selectionBits || 8,
          async getData() {
            return options.selectionBits === 16
              ? Uint16Array.from(mask, (value) => Math.round((value * 32768) / 255))
              : mask;
          },
          dispose() {},
        },
      };
    },
    async createImageDataFromBuffer(bytes, settings) {
      assert.equal(bytes.length, settings.width * settings.height * settings.components);
      imageData.push({ bytes, settings });
      return { dispose() {} };
    },
    async putPixels(settings) { placed.push(settings); },
    async encodeImageData() { return ""; },
  };
  vm.runInNewContext(script, {
    document: {
      getElementById(id) {
        assert.ok(elements.has(id), "missing HTML element: " + id);
        return elements.get(id);
      },
      body: { addEventListener() {} },
    },
    window: { ComfyPatchPixels: pixels, LocalPatchDefaultServer: options.defaultServer },
    require(name) {
      if (name === "uxp") return { entrypoints: { setup(value) { panel = value.panels.comfyPatchPanel; } } };
      assert.equal(name, "photoshop");
      return {
        app: { activeDocument: doc }, imaging,
        core: { executeAsModal: async (callback) => callback() },
        constants: {
          DocumentMode: { GRAYSCALE: "Grayscale" },
          LayerKind: { NORMAL: "normal", GROUP: "group" },
          ElementPlacement: { PLACEBEFORE: "before" },
        },
      };
    },
    localStorage: { getItem: (key) => stored.get(key), setItem: (key, value) => stored.set(key, value) },
    fetch: async (url, init) => {
      const body = init.body ? JSON.parse(init.body) : undefined;
      requests.push({ url, body });
      let result;
      let ok = true;
      if (url.endsWith("/health")) {
        result = options.oldSidecar ? { ok: true, prompt: "old workflow" } : {
          engine: "local-inpaint", protocolVersion: options.protocolVersion || 4, ok: true, models,
          prompts: { rorem: "default rorem", flux2: "default flux2", flux3: "default flux3" },
        };
      } else if (url.endsWith("/plan")) {
        result = { crop: { x: 6, y: 6, w: 12, h: 12 }, inner: { x: 10, y: 10, w: 4, h: 4 } };
      } else if (url.endsWith("/remove")) {
        ok = !!options.patch;
        result = options.patch || { detail: "simulated model failure" };
      } else {
        assert.ok(url.endsWith("/mark"));
        result = { ok: true };
      }
      return { ok, status: ok ? 200 : 503, text: async () => JSON.stringify(result) };
    },
    console: { log() {} }, setTimeout, clearTimeout, Uint8Array,
  });
  return {
    elements, stored, requests, placed, imageData, panel, moves, flat, tree,
    get reads() { return reads; },
    get maskReads() { return maskReads; },
    remove() { return requests.find((request) => request.url.endsWith("/remove")); },
  };
}

test("panel uses the shared backend default", async () => {
  const h = harness();
  h.panel.create();
  await h.panel.show();
  assert.equal(h.elements.get("server").value, "http://127.0.0.1:8030");
  assert.ok(h.requests.every((request) => request.url.startsWith("http://127.0.0.1:8030/")));
});

test("installed public defaults replace the retired port but preserve custom connections", async () => {
  for (const [saved, expected] of [
    ["http://localhost:8010/", "http://127.0.0.1:9123"],
    ["http://127.0.0.1:9001", "http://127.0.0.1:9001"],
    ["", "http://127.0.0.1:9123"],
  ]) {
    const h = harness({
      defaultServer: "http://127.0.0.1:9123",
      stored: { "localPatch.settings.v1": JSON.stringify({ server: saved }) },
    });
    h.panel.create();
    await h.panel.show();
    assert.equal(h.elements.get("server").value, expected);
  }
});

test("panel defaults to LaMa and sends the shared raw-pixel contract", async () => {
  const h = harness();
  h.panel.create();
  await h.panel.show();
  assert.equal(h.elements.get("model").value, "lama");
  assert.equal(h.elements.get("prompt-field").classList.contains("hidden"), true);
  assert.equal(h.elements.get("confirm-button").disabled, false, h.elements.get("log").textContent);
  await h.elements.get("confirm-button").listeners.click();
  const payload = h.remove().body;
  assert.equal(payload.model, "lama");
  assert.equal(payload.prompt, "");
  assert.equal(payload.seed, 0);
  assert.equal(payload.flatFill, true);
  assert.equal(payload.upsamplePrompt, false);
  assert.equal(payload.tileSize, 512);
  assert.deepEqual(payload.inner, { x: 4, y: 4, w: 4, h: 4 });
  assert.equal(Buffer.from(payload.image, "base64").length, 12 * 12 * 3);
  assert.match(h.elements.get("dialog-status").textContent, /simulated model failure/);
  assert.equal(h.placed.length, 0);
});

for (const model of ["aot", "rorem", "flux2", "flux3"]) {
  test("panel chooses " + model + " and only enables generative controls when needed", async () => {
    const h = harness();
    await h.panel.show();
    h.elements.get("model").value = model;
    h.elements.get("model").listeners.change();
    const generative = model !== "aot";
    assert.equal(h.elements.get("prompt").disabled, !generative);
    assert.equal(h.elements.get("seed-field").classList.contains("hidden"), !generative);
    assert.equal(h.elements.get("upsample-field").classList.contains("hidden"), model !== "flux3");
    assert.equal(h.elements.get("tile-size").disabled, model === "flux3");
    h.elements.get("prompt").value = "Remove lettering";
    h.elements.get("seed").value = "17";
    h.elements.get("flat-fill").checked = false;
    await h.elements.get("confirm-button").listeners.click();
    assert.equal(h.remove().body.model, model);
    assert.equal(h.remove().body.prompt, generative ? "Remove lettering" : "");
    assert.equal(h.remove().body.seed, generative ? 17 : 0);
    assert.equal(h.remove().body.flatFill, false);
    assert.equal(h.remove().body.upsamplePrompt, false);
    if (model === "flux3") {
      const mask = Buffer.from(h.remove().body.mask, "base64");
      assert.equal(mask.length, 16);
      assert.equal([...mask].filter((value) => value === 255).length, 4);
    } else {
      assert.equal(h.remove().body.mask, null);
    }
  });
}

test("Flux3 optional prompt upsampling is sent and remembered only when selected", async () => {
  const h = harness();
  await h.panel.show();
  h.elements.get("model").value = "flux3";
  h.elements.get("model").listeners.change();
  assert.equal(h.elements.get("upsample-prompt").checked, false);
  h.elements.get("upsample-prompt").checked = true;
  await h.elements.get("confirm-button").listeners.click();
  assert.equal(h.remove().body.upsamplePrompt, true);
  assert.equal(JSON.parse(h.stored.get("localPatch.settings.v1")).upsamplePrompt, true);
  h.elements.get("run-button").listeners.click();
  assert.equal(h.elements.get("upsample-prompt").checked, true);
});

test("legacy settings keep connection and pixel options but discard the ComfyUI prompt", async () => {
  const h = harness({ stored: {
    "comfyPatch.settings.v3": JSON.stringify({
      server: "http://localhost:8010", source: "layer", padding: 20, feather: 4, prompt: "OLD COMFY PROMPT",
    }),
  } });
  await h.panel.show();
  assert.equal(h.elements.get("model").value, "lama");
  assert.equal(h.elements.get("source").value, "layer");
  assert.equal(h.elements.get("padding").value, "20");
  assert.equal(h.elements.get("feather").value, "4");
  assert.equal(h.elements.get("prompt").value, "");
  await h.elements.get("confirm-button").listeners.click();
  const settings = JSON.parse(h.stored.get("localPatch.settings.v1"));
  assert.equal(settings.model, "lama");
  assert.equal(settings.server, "http://127.0.0.1:8030");
  assert.equal(settings.prompt, "");
});

test("local model settings are restored", async () => {
  const h = harness({ stored: {
    "localPatch.settings.v1": JSON.stringify({ model: "flux2", prompt: "custom", seed: 56, flatFill: false }),
  } });
  await h.panel.show();
  assert.equal(h.elements.get("model").value, "flux2");
  assert.equal(h.elements.get("seed").value, "56");
  assert.equal(h.elements.get("prompt").value, "custom");
  assert.equal(h.elements.get("flat-fill").checked, false);
});

for (const tileSize of [256, 512, 768, 1024]) {
  test("tile core " + tileSize + " is sent and remembered for every model", async () => {
    for (const model of ["lama", "aot", "rorem", "flux2", "flux3"]) {
      const h = harness();
      await h.panel.show();
      h.elements.get("model").value = model;
      h.elements.get("tile-size").value = String(tileSize);
      await h.elements.get("confirm-button").listeners.click();
      assert.equal(h.remove().body.tileSize, tileSize);
      assert.equal(JSON.parse(h.stored.get("localPatch.settings.v1")).tileSize, tileSize);
      h.elements.get("run-button").listeners.click();
      assert.equal(h.elements.get("tile-size").value, String(tileSize));
    }
  });
}

test("invalid saved tile sizes migrate to 512 and invalid input cannot read pixels", async () => {
  const h = harness({ stored: {
    "localPatch.settings.v1": JSON.stringify({ tileSize: 999 }),
  } });
  await h.panel.show();
  assert.equal(h.elements.get("tile-size").value, "512");
  h.elements.get("tile-size").value = "999";
  await h.elements.get("confirm-button").listeners.click();
  assert.equal(h.reads, 0);
  assert.match(h.elements.get("dialog-status").textContent, /supported tile size/);
});

test("protocol 2 sidecars cannot silently ignore the tile size", async () => {
  const h = harness({ protocolVersion: 2 });
  await h.panel.show();
  assert.equal(h.elements.get("confirm-button").disabled, true);
  assert.match(h.elements.get("log").textContent, /Restart it/);
});

test("protocol 3 sidecars cannot silently ignore the mask or optional upsampling", async () => {
  const h = harness({ protocolVersion: 3 });
  await h.panel.show();
  assert.equal(h.elements.get("confirm-button").disabled, true);
  assert.match(h.elements.get("log").textContent, /Restart it/);
});

test("unavailable models are disabled and cannot read Photoshop pixels", async () => {
  const h = harness({ unavailable: "lama" });
  await h.panel.show();
  assert.equal(h.elements.get("model-lama").disabled, true);
  assert.equal(h.elements.get("confirm-button").disabled, true);
  await h.elements.get("confirm-button").listeners.click();
  assert.equal(h.reads, 0);
  assert.equal(h.remove(), undefined);
  assert.match(h.elements.get("dialog-status").textContent, /missing model dependencies/);
  h.elements.get("model").value = "aot";
  h.elements.get("model").listeners.change();
  assert.equal(h.elements.get("confirm-button").disabled, false);
});

test("old sidecars require a restart instead of silently running ComfyUI", async () => {
  const h = harness({ oldSidecar: true });
  await h.panel.show();
  assert.equal(h.elements.get("confirm-button").disabled, true);
  assert.match(h.elements.get("log").textContent, /Restart it/);
  assert.equal(h.remove(), undefined);
});

test("invalid seeds are reported before any native pixel read", async () => {
  const h = harness();
  await h.panel.show();
  h.elements.get("model").value = "flux2";
  h.elements.get("seed").value = "-1";
  await h.elements.get("confirm-button").listeners.click();
  assert.match(h.elements.get("dialog-status").textContent, /Seed must be an integer/);
  assert.equal(h.reads, 0);
});

test("a valid patch keeps placement geometry and migrates layer numbering", async () => {
  const h = harness({ patch: {
    model: "lama", seed: 0, width: 4, height: 4, channels: 3,
    patch: Buffer.alloc(4 * 4 * 3, 200).toString("base64"),
  } });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  assert.equal(h.placed[0].name, "Inpaint patch 3");
  assert.deepEqual(JSON.parse(JSON.stringify(h.placed[1].targetBounds)), { left: 10, top: 10 });
  assert.equal(h.elements.get("confirm").classList.contains("hidden"), true);
});

function patchOf(width, height, value) {
  return {
    model: "lama", seed: 0, width, height, channels: 3,
    patch: Buffer.alloc(width * height * 3, value).toString("base64"),
  };
}

const RING = [0, 0, 0, 0, 0, 255, 255, 0, 0, 255, 255, 0, 0, 0, 0, 0];

test("a non-rectangular selection pastes only its own pixels", async () => {
  const h = harness({ patch: patchOf(4, 4, 200) });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  assert.equal(h.imageData.length, 1);
  const { bytes, settings } = h.imageData[0];
  assert.equal(settings.components, 4, "a shaped paste carries an alpha channel");
  assert.deepEqual(Array.from(bytes).filter((_, index) => index % 4 === 3), RING);
  assert.match(h.elements.get("log").textContent, /selection shape/);
  assert.match(h.elements.get("selection-line").textContent, /selection shape/);
});

test("the patch lands directly above the layer it came from", async () => {
  const h = harness({ patch: patchOf(4, 4, 200) });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  assert.deepEqual(h.moves, [{ reference: 8, placement: "before" }]);
});

test("layer visibility is preserved when creating a layer hides siblings", async () => {
  const h = harness({ hostHidesLayers: true, patch: patchOf(4, 4, 200) });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  assert.equal(h.tree[0].visible, true, "a visible group is shown again");
  assert.equal(h.tree[0].layers[0].visible, false, "a layer hidden by the operator stays hidden");
  assert.equal(h.tree[1].visible, true);
  assert.equal(h.tree[2].visible, true);
  assert.match(h.elements.get("log").textContent, /3 hidden layers restored/);
});

test("a normal run leaves layer visibility untouched", async () => {
  const h = harness({ patch: patchOf(4, 4, 200) });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  assert.equal(h.tree[0].visible, true);
  assert.equal(h.tree[0].layers[0].visible, false);
  assert.doesNotMatch(h.elements.get("log").textContent, /hidden layers restored/);
});

test("a rectangular selection keeps the plain opaque paste", async () => {
  const h = harness({ selection: "full", patch: patchOf(4, 4, 200) });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  assert.equal(h.imageData[0].settings.components, 3);
  assert.equal(h.maskReads, 0, "a solid rectangle needs no selection mask");
  assert.match(h.elements.get("log").textContent, /rectangle/);
  assert.match(h.elements.get("selection-line").textContent, /whole rectangle/);
});

test("an unreadable selection mask still pastes the rectangle", async () => {
  const h = harness({ selection: null, patch: patchOf(4, 4, 200) });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  const { settings } = h.imageData[0];
  assert.equal(settings.components, 3);
  assert.equal(h.maskReads, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(h.placed[1].targetBounds)), { left: 10, top: 10 });
});

test("16-bit selection masks shape the paste the same way", async () => {
  const h = harness({ selectionBits: 16, patch: patchOf(4, 4, 200) });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  const { bytes, settings } = h.imageData[0];
  assert.equal(settings.components, 4);
  assert.deepEqual(Array.from(bytes).filter((_, index) => index % 4 === 3), RING);
});

test("feather fades a shaped paste inward without growing it", async () => {
  const h = harness({
    stored: { "localPatch.settings.v1": JSON.stringify({ feather: 4 }) },
    patch: patchOf(4, 4, 200),
  });
  await h.panel.show();
  await h.elements.get("confirm-button").listeners.click();
  const alpha = Array.from(h.imageData[0].bytes).filter((_, index) => index % 4 === 3);
  assert.equal(alpha[0], 0, "outside the selection stays clear");
  assert.ok(alpha[5] > 0 && alpha[5] < 255, "the selection outline fades: " + alpha[5]);
});

test("self-test writes a solid patch shaped like the selection", async () => {
  const h = harness();
  h.panel.create();
  await h.elements.get("selftest-button").listeners.click();
  assert.equal(h.imageData.length, 1);
  assert.equal(h.imageData[0].settings.components, 4);
  assert.match(h.elements.get("log").textContent, /shaped like the selection/);
});

for (const invalid of [{ model: "comfy" }, { width: 5 }, { channels: 1 }]) {
  test("unexpected patch metadata is rejected: " + JSON.stringify(invalid), async () => {
    const h = harness({ patch: { model: "lama", width: 4, height: 4, channels: 3, ...invalid } });
    await h.panel.show();
    await h.elements.get("confirm-button").listeners.click();
    assert.match(h.elements.get("dialog-status").textContent, /unexpected patch/);
    assert.equal(h.placed.length, 0);
  });
}
