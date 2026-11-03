import type { Crop } from '../api'

/** Mirrors backend `geometry.rotated_size` so both sides agree on the frame. */
export function rotatedSize(angle: number, width: number, height: number) {
  const radians = (angle * Math.PI) / 180
  const cos = Math.abs(Math.cos(radians))
  const sin = Math.abs(Math.sin(radians))
  return {
    w: Math.round(height * sin + width * cos),
    h: Math.round(height * cos + width * sin),
  }
}

export function clampCrop(crop: Crop, frameW: number, frameH: number): Crop {
  const w = Math.min(Math.max(1, Math.round(crop.w)), frameW)
  const h = Math.min(Math.max(1, Math.round(crop.h)), frameH)
  const x = Math.min(Math.max(0, Math.round(crop.x)), frameW - w)
  const y = Math.min(Math.max(0, Math.round(crop.y)), frameH - h)
  return { x, y, w, h }
}

/**
 * Keeps the crop glued to the same spot on the page when the angle changes:
 * both frames are centred on the image centre, so the crop shifts by half the
 * frame-size delta.
 */
export function recenterCrop(
  crop: Crop,
  oldAngle: number,
  newAngle: number,
  width: number,
  height: number,
): Crop {
  const before = rotatedSize(oldAngle, width, height)
  const after = rotatedSize(newAngle, width, height)
  const dx = (after.w - before.w) / 2
  const dy = (after.h - before.h) / 2
  return clampCrop({ ...crop, x: crop.x + dx, y: crop.y + dy }, after.w, after.h)
}

export function roundAngle(value: number) {
  return Math.round(value * 1000) / 1000
}

