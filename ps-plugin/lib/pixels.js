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
   */
  function buildPatchBuffer(patch, channels, feather) {
    const source = decodeBase64(patch.patch);
    const width = patch.width;
    const height = patch.height;
    const expected = width * height * channels;
    if (source.length !== expected) {
      throw new Error("the sidecar returned " + source.length + " bytes, expected " + expected);
    }
    if (!feather || feather < 1) {
      return { bytes: source, components: channels };
    }
    const bounded = Math.max(1, Math.min(feather, Math.floor(Math.min(width, height) / 2)));
    const alpha = featherAlpha(width, height, bounded);
    const out = new Uint8Array(width * height * (channels + 1));
    for (let pixel = 0; pixel < width * height; pixel += 1) {
      for (let c = 0; c < channels; c += 1) {
        out[pixel * (channels + 1) + c] = source[pixel * channels + c];
      }
      out[pixel * (channels + 1) + channels] = alpha[pixel];
    }
    return { bytes: out, components: channels + 1 };
  }

  return { encodeBase64, decodeBase64, dropAlpha, featherAlpha, buildPatchBuffer };
});
