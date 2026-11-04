// node --test test/  (from ps-plugin/)
const assert = require("node:assert/strict");
const test = require("node:test");

const pixels = require("../lib/pixels.js");

test("base64 matches Node's Buffer for every length remainder", () => {
  for (let length = 0; length < 40; length += 1) {
    const bytes = Uint8Array.from({ length }, (_, i) => (i * 37 + 11) & 255);
    assert.equal(pixels.encodeBase64(bytes), Buffer.from(bytes).toString("base64"));
    assert.deepEqual(Array.from(pixels.decodeBase64(Buffer.from(bytes).toString("base64"))), Array.from(bytes));
  }
});

test("base64 round-trips a realistic crop", () => {
  const bytes = new Uint8Array(512 * 384 * 3);
  for (let i = 0; i < bytes.length; i += 1) bytes[i] = (i * 7) & 255;
  const text = pixels.encodeBase64(bytes);
  assert.equal(text.length, Math.ceil((bytes.length * 4) / 3));
  assert.deepEqual(Array.from(pixels.decodeBase64(text)), Array.from(bytes));
});

test("dropAlpha handles RGBA and grayscale-alpha pixels", () => {
  const rgba = Uint8Array.from([1, 2, 3, 255, 4, 5, 6, 0]);
  assert.deepEqual(Array.from(pixels.dropAlpha(rgba, 4, 3)), [1, 2, 3, 4, 5, 6]);
  const grayAlpha = Uint8Array.from([10, 255, 20, 0]);
  assert.deepEqual(Array.from(pixels.dropAlpha(grayAlpha, 2, 1)), [10, 20]);
  const rgb = Uint8Array.from([1, 2, 3]);
  assert.equal(pixels.dropAlpha(rgb, 3, 3), rgb);
});

test("featherAlpha ramps from 0 at the border to opaque inside", () => {
  const alpha = pixels.featherAlpha(8, 8, 2);
  assert.equal(alpha[0], 0);
  assert.equal(alpha[4 * 8 + 4], 255);
  assert.ok(alpha[8 + 4] > 0 && alpha[8 + 4] < 255);
});

test("buildPatchBuffer appends an alpha channel when feathered", () => {
  const width = 4;
  const height = 4;
  const rgb = new Uint8Array(width * height * 3).fill(9);
  const patch = { patch: pixels.encodeBase64(rgb), width, height };
  const plain = pixels.buildPatchBuffer(patch, 3, 0);
  assert.equal(plain.components, 3);
  assert.equal(plain.bytes.length, width * height * 3);

  const feathered = pixels.buildPatchBuffer(patch, 3, 1);
  assert.equal(feathered.components, 4);
  assert.equal(feathered.bytes.length, width * height * 4);
  assert.equal(feathered.bytes[0], 9);
  assert.equal(feathered.bytes[3], 0);
});

test("buildPatchBuffer refuses a payload of the wrong size", () => {
  const patch = { patch: pixels.encodeBase64(new Uint8Array(7)), width: 2, height: 2 };
  assert.throws(() => pixels.buildPatchBuffer(patch, 3, 0), /expected 12/);
});
