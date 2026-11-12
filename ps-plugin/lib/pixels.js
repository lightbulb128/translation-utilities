/*
 * Pixel plumbing for the panel, kept free of Photoshop objects so
 * `node --test test/` can exercise it outside UXP.
 *
 * The sidecar exchanges raw pixels (base64 for the wire), which keeps a PNG
 * codec out of the plugin sandbox entirely.
 */

(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.ComfyPatchPixels = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

  const LOOKUP = (function () {
    const table = new Uint8Array(256);
    for (let i = 0; i < ALPHABET.length; i += 1) {
      table[ALPHABET.charCodeAt(i)] = i;
    }
    return table;
  })();

  function encodeBase64(bytes) {
    let out = "";
    let index = 0;
    for (; index + 2 < bytes.length; index += 3) {
      const triple = (bytes[index] << 16) | (bytes[index + 1] << 8) | bytes[index + 2];
      out += ALPHABET[(triple >> 18) & 63] + ALPHABET[(triple >> 12) & 63]
        + ALPHABET[(triple >> 6) & 63] + ALPHABET[triple & 63];
    }
    const rest = bytes.length - index;
    if (rest === 1) {
      const value = bytes[index] << 16;
      out += ALPHABET[(value >> 18) & 63] + ALPHABET[(value >> 12) & 63] + "==";
    } else if (rest === 2) {
      const value = (bytes[index] << 16) | (bytes[index + 1] << 8);
      out += ALPHABET[(value >> 18) & 63] + ALPHABET[(value >> 12) & 63]
        + ALPHABET[(value >> 6) & 63] + "=";
    }
    return out;
  }

  function decodeBase64(text) {
    const clean = String(text || "").replace(/[^A-Za-z0-9+/]/g, "");
    const size = Math.floor((clean.length * 3) / 4);
    const out = new Uint8Array(size);
    let outIndex = 0;
    let buffer = 0;
    let bits = 0;
    for (let i = 0; i < clean.length; i += 1) {
      buffer = ((buffer << 6) | LOOKUP[clean.charCodeAt(i)]) & 0xffff;
      bits += 6;
      if (bits >= 8) {
        bits -= 8;
        out[outIndex] = (buffer >> bits) & 255;
        outIndex += 1;
      }
    }
    return outIndex === size ? out : out.subarray(0, outIndex);
  }

  /** Keep the first `keep` components of every pixel (RGBA -> RGB, GrayA -> Gray). */
  function dropAlpha(bytes, components, keep) {
    if (components === keep) return bytes;
    const pixels = Math.floor(bytes.length / components);
    const out = new Uint8Array(pixels * keep);
    for (let i = 0, j = 0; i < pixels; i += 1, j += keep) {
      for (let c = 0; c < keep; c += 1) {
        out[j + c] = bytes[i * components + c];
      }
    }
    return out;
  }

  /**
   * Scale a Photoshop selection mask to one 0..255 alpha byte per pixel.
   *
   * `getSelection` returns the document's bit depth: 8-bit data is already
   * 0..255, 16-bit data uses the reduced Photoshop range 0..32768, and 32-bit
   * data is a 0..1 float.
   */
  function normalizeSelection(data, componentSize, components) {
    const stride = Math.max(1, components || 1);
    const pixels = Math.floor(data.length / stride);
    if (componentSize === 16) {
      const out = new Uint8Array(pixels);
      for (let i = 0; i < pixels; i += 1) {
        out[i] = Math.min(255, Math.round((data[i * stride] * 255) / 32768));
      }
      return out;
    }
    if (componentSize === 32) {
      const out = new Uint8Array(pixels);
      for (let i = 0; i < pixels; i += 1) {
        out[i] = Math.round(Math.max(0, Math.min(1, data[i * stride])) * 255);
      }
      return out;
    }
    if (stride === 1 && data instanceof Uint8Array) return data;
    const out = new Uint8Array(pixels);
    for (let i = 0; i < pixels; i += 1) out[i] = data[i * stride];
    return out;
  }

  /**
   * Feather a selection alpha inward: opaque from `feather` px inside the shape,
   * fading to 0 on its edge. Distances use a two-pass chamfer approximation
   * clamped to the feather width, so memory stays one byte per pixel.
   */
  function softenAlpha(mask, width, height, feather) {
    const span = Math.floor(feather);
    if (span < 1) return mask;
    const limit = Math.min(span, 254);
    const distance = new Uint8Array(width * height);
    for (let i = 0; i < distance.length; i += 1) distance[i] = mask[i] > 0 ? limit : 0;

    for (let y = 0; y < height; y += 1) {
      for (let x = 0; x < width; x += 1) {
        const i = y * width + x;
        if (distance[i] === 0) continue;
        let best = distance[i];
        if (x > 0) best = Math.min(best, distance[i - 1] + 1);
        if (y > 0) {
          best = Math.min(best, distance[i - width] + 1);
          if (x > 0) best = Math.min(best, distance[i - width - 1] + 2);
          if (x + 1 < width) best = Math.min(best, distance[i - width + 1] + 2);
        }
        distance[i] = Math.min(limit, best);
      }
    }
    for (let y = height - 1; y >= 0; y -= 1) {
      for (let x = width - 1; x >= 0; x -= 1) {
        const i = y * width + x;
        if (distance[i] === 0) continue;
        let best = distance[i];
        if (x + 1 < width) best = Math.min(best, distance[i + 1] + 1);
        if (y + 1 < height) {
          best = Math.min(best, distance[i + width] + 1);
          if (x + 1 < width) best = Math.min(best, distance[i + width + 1] + 2);
          if (x > 0) best = Math.min(best, distance[i + width - 1] + 2);
        }
        distance[i] = Math.min(limit, best);
      }
    }
    const out = new Uint8Array(width * height);
    for (let i = 0; i < out.length; i += 1) {
      out[i] = Math.round((mask[i] * Math.min(limit, distance[i])) / limit);
    }
    return out;
  }

  /** Interleave one alpha byte per pixel into an opaque pixel buffer. */
  function withAlpha(bytes, channels, alpha) {
    const pixels = Math.floor(bytes.length / channels);
    const out = new Uint8Array(pixels * (channels + 1));
    for (let pixel = 0; pixel < pixels; pixel += 1) {
      for (let c = 0; c < channels; c += 1) {
        out[pixel * (channels + 1) + c] = bytes[pixel * channels + c];
      }
      out[pixel * (channels + 1) + channels] = alpha[pixel];
    }
    return out;
  }

  /** Linear alpha ramp `feather` pixels wide along the patch border. */
  function featherAlpha(width, height, feather) {
    const alpha = new Uint8Array(width * height);
    const span = Math.max(1, feather);
    for (let y = 0; y < height; y += 1) {
      const dy = Math.min(y, height - 1 - y);
      for (let x = 0; x < width; x += 1) {
        const distance = Math.min(x, width - 1 - x, dy);
        alpha[y * width + x] = Math.max(0, Math.min(255, Math.round((distance / span) * 255)));
      }
    }
    return alpha;
  }

  /**
   * Turn a sidecar patch into buffer + component count for
   * `imaging.createImageDataFromBuffer`, adding an alpha channel when feathered.
   * An explicit `alpha` (a selection shape, already feathered by the caller)
   * takes precedence over the rectangular `feather` ramp.
   */
  function buildPatchBuffer(patch, channels, feather, alpha) {
    const source = decodeBase64(patch.patch);
    const width = patch.width;
    const height = patch.height;
    const expected = width * height * channels;
    if (source.length !== expected) {
      throw new Error("the sidecar returned " + source.length + " bytes, expected " + expected);
    }
    let mask = null;
    if (alpha && alpha.length === width * height) {
      mask = alpha;
    } else if (feather && feather >= 1) {
      const bounded = Math.max(1, Math.min(feather, Math.floor(Math.min(width, height) / 2)));
      mask = featherAlpha(width, height, bounded);
    }
    if (!mask) {
      return { bytes: source, components: channels };
    }
    return { bytes: withAlpha(source, channels, mask), components: channels + 1 };
  }

  return {
    encodeBase64, decodeBase64, dropAlpha, featherAlpha,
    normalizeSelection, softenAlpha, withAlpha, buildPatchBuffer,
  };
});
