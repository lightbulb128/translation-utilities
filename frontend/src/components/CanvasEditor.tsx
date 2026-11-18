import type Konva from 'konva'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Circle, Group, Image as KonvaImage, Layer, Line, Rect, Stage, Transformer } from 'react-konva'
import { api, type Crop, type PageInfo, type PageTransform } from '../api'
import { CanvasHelp } from './CanvasHelp'
import { clampCrop, recenterCrop, rotatedSize, roundAngle } from '../lib/geometry'
import { useCanvasPalette } from '../lib/theme'

type Props = {
  page: PageInfo
  onChange: (patch: Partial<PageTransform>) => void
}

type Point = { x: number; y: number }

const MIN_SCALE = 0.02
const MAX_SCALE = 4
const MIN_LINE_PX = 8

/**
 * Correction needed to make a reference line horizontal or vertical.
 * Screen y points down, so a line that descends to the right is clockwise-tilted
 * and needs a counter-clockwise (positive) correction.
 */
function lineCorrection(a: Point, b: Point) {
  const dx = b.x - a.x
  const dy = b.y - a.y
  const horizontal = Math.abs(dx) >= Math.abs(dy)
  const degrees = (Math.atan2(dy, dx) * 180) / Math.PI
  const raw = horizontal ? degrees : degrees - 90
  return {
    horizontal,
    delta: (((raw % 180) + 270) % 180) - 90,
    length: Math.hypot(dx, dy),
  }
}

export function CanvasEditor({ page, onChange }: Props) {
  const palette = useCanvasPalette()
  const containerRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<Konva.Stage>(null)
  const rectRef = useRef<Konva.Rect>(null)
  const transformerRef = useRef<Konva.Transformer>(null)

  const [box, setBox] = useState({ w: 1, h: 1 })
  const [view, setView] = useState({ scale: 0.2, x: 0, y: 0 })
  const [image, setImage] = useState<HTMLImageElement | null>(null)
  const [panning, setPanning] = useState(false)
  const [spaceDown, setSpaceDown] = useState(false)
  const [shiftDown, setShiftDown] = useState(false)
  const [moving, setMoving] = useState(false)
  const [overCrop, setOverCrop] = useState(false)
  const [line, setLine] = useState<{ a: Point; b: Point } | null>(null)
  const [drawing, setDrawing] = useState(false)

  const viewRef = useRef(view)
  useEffect(() => {
    viewRef.current = view
  }, [view])

  const beginPan = useCallback((event: MouseEvent) => {
    event.preventDefault()
    let lastX = event.clientX
    let lastY = event.clientY
    setPanning(true)
    const onMove = (moveEvent: MouseEvent) => {
      const dx = moveEvent.clientX - lastX
      const dy = moveEvent.clientY - lastY
      lastX = moveEvent.clientX
      lastY = moveEvent.clientY
      setView((current) => ({ ...current, x: current.x + dx, y: current.y + dy }))
    }
    const onUp = () => {
      setPanning(false)
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }, [])

  const { angle, crop } = page.transform
  const frame = useMemo(() => rotatedSize(angle, page.width, page.height), [angle, page.width, page.height])
  const cropRef = useRef(crop)
  const frameRef = useRef(frame)
  useEffect(() => {
    cropRef.current = crop
    frameRef.current = frame
  }, [crop, frame])
  const hiRes = view.scale * page.width > 1500
  const src = api.previewUrl(page.id, hiRes ? 'hi' : 'mid', page.sourceVersion)

  useEffect(() => {
    let alive = true
    const element = new window.Image()
    element.decoding = 'async'
    element.src = src
    element.onload = () => {
      if (alive) setImage(element)
    }
    return () => {
      alive = false
      element.onload = null
    }
  }, [src])

  useEffect(() => {
    const node = containerRef.current
    if (!node) return
    const observer = new ResizeObserver(() => {
      setBox({ w: node.clientWidth, h: node.clientHeight })
    })
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  const fit = useCallback(() => {
    if (box.w < 10 || box.h < 10) return
    const scale = Math.min((box.w * 0.92) / frame.w, (box.h * 0.92) / frame.h)
    setView({
      scale,
      x: (box.w - frame.w * scale) / 2,
      y: (box.h - frame.h * scale) / 2,
    })
  }, [box.w, box.h, frame.w, frame.h])

  useEffect(() => {
    fit()
    setLine(null)
    setDrawing(false)
  }, [page.id, box.w, box.h]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const matches = (event: KeyboardEvent) => event.code === 'Space'
    const down = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
      if (event.key === 'Escape') {
        setLine(null)
        setDrawing(false)
        return
      }
      if (event.key === 'Shift') {
        setShiftDown(true)
        return
      }
      if (!matches(event)) return
      event.preventDefault()
      setSpaceDown(true)
    }
    const up = (event: KeyboardEvent) => {
      if (event.key === 'Shift') setShiftDown(false)
      if (matches(event)) setSpaceDown(false)
    }
    const reset = () => {
      setSpaceDown(false)
      setShiftDown(false)
    }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    window.addEventListener('blur', reset)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
      window.removeEventListener('blur', reset)
    }
  }, [])

  useEffect(() => {
    const node = containerRef.current
    if (!node) return
    // Middle-button drag pans from anywhere, including over the crop handles.
    const onDown = (event: MouseEvent) => {
      if (event.button !== 1) return
      event.stopPropagation()
      beginPan(event)
    }
    node.addEventListener('mousedown', onDown, true)
    return () => node.removeEventListener('mousedown', onDown, true)
  }, [beginPan])

  useEffect(() => {
    const transformer = transformerRef.current
    const rect = rectRef.current
    if (transformer && rect) {
      transformer.nodes([rect])
      transformer.getLayer()?.batchDraw()
    }
  }, [page.id, image])

  const commitCrop = (next: Crop) => onChange({ crop: clampCrop(next, frame.w, frame.h) })

  const onWheel = (event: Konva.KonvaEventObject<WheelEvent>) => {
    event.evt.preventDefault()
    const stage = stageRef.current
    if (!stage) return
    const pointer = stage.getPointerPosition()
    if (!pointer) return
    const factor = event.evt.deltaY > 0 ? 1 / 1.15 : 1.15
    const nextScale = Math.min(Math.max(view.scale * factor, MIN_SCALE), MAX_SCALE)
    const worldX = (pointer.x - view.x) / view.scale
    const worldY = (pointer.y - view.y) / view.scale
    setView({
      scale: nextScale,
      x: pointer.x - worldX * nextScale,
      y: pointer.y - worldY * nextScale,
    })
  }

  const zoomBy = (factor: number) => {
    const centerX = box.w / 2
    const centerY = box.h / 2
    const nextScale = Math.min(Math.max(view.scale * factor, MIN_SCALE), MAX_SCALE)
    const worldX = (centerX - view.x) / view.scale
    const worldY = (centerY - view.y) / view.scale
    setView({
      scale: nextScale,
      x: centerX - worldX * nextScale,
      y: centerY - worldY * nextScale,
    })
  }

  const toWorld = useCallback((clientX: number, clientY: number): Point => {
    const stage = stageRef.current
    if (!stage) return { x: 0, y: 0 }
    const bounds = stage.container().getBoundingClientRect()
    const current = viewRef.current
    return {
      x: (clientX - bounds.left - current.x) / current.scale,
      y: (clientY - bounds.top - current.y) / current.scale,
    }
  }, [])

  const startLine = (event: Konva.KonvaEventObject<MouseEvent>) => {
    if (event.evt.button !== 0 || spaceDown || panning) return
    // Only empty canvas starts a line; transformer anchors must keep resizing.
    if (event.target !== stageRef.current) return
    event.evt.preventDefault()
    const point = toWorld(event.evt.clientX, event.evt.clientY)
    setLine({ a: point, b: point })
    setDrawing(true)
  }

  const insideCrop = useCallback(
    (point: Point) =>
      point.x >= cropRef.current.x &&
      point.x <= cropRef.current.x + cropRef.current.w &&
      point.y >= cropRef.current.y &&
      point.y <= cropRef.current.y + cropRef.current.h,
    [],
  )

  const startMove = useCallback(
    (event: MouseEvent, point: Point) => {
      event.preventDefault()
      const start = { pointer: point, crop: { ...cropRef.current } }
      setMoving(true)
      const onMove = (moveEvent: MouseEvent) => {
        const world = toWorld(moveEvent.clientX, moveEvent.clientY)
        onChange({
          crop: clampCrop(
            {
              x: start.crop.x + world.x - start.pointer.x,
              y: start.crop.y + world.y - start.pointer.y,
              w: start.crop.w,
              h: start.crop.h,
            },
            frameRef.current.w,
            frameRef.current.h,
          ),
        })
      }
      const onUp = () => {
        setMoving(false)
        window.removeEventListener('mousemove', onMove)
        window.removeEventListener('mouseup', onUp)
      }
      window.addEventListener('mousemove', onMove)
      window.addEventListener('mouseup', onUp)
    },
    [onChange, toWorld],
  )

  // Left-drag inside the crop moves it (size unchanged); outside it pans.
  // Shift+left-drag draws the reference line; transformer anchors resize.
  const onStageMouseDown = (event: Konva.KonvaEventObject<MouseEvent>) => {
    if (event.evt.button !== 0 || spaceDown || panning || moving) return
    if (event.target !== stageRef.current) return
    if (event.evt.shiftKey) {
      startLine(event)
      return
    }
    const point = toWorld(event.evt.clientX, event.evt.clientY)
    if (insideCrop(point)) startMove(event.evt, point)
    else beginPan(event.evt)
  }

  const onStageMouseMove = (event: Konva.KonvaEventObject<MouseEvent>) => {
    if (moving || panning || drawing) return
    const point = toWorld(event.evt.clientX, event.evt.clientY)
    setOverCrop(insideCrop(point))
  }

  useEffect(() => {
    if (!drawing) return
    const onMove = (event: MouseEvent) => {
      const point = toWorld(event.clientX, event.clientY)
      setLine((current) => (current ? { ...current, b: point } : current))
    }
    const onUp = () => {
      setDrawing(false)
      setLine((current) => {
        if (!current) return null
        const length = lineCorrection(current.a, current.b).length * viewRef.current.scale
        return length < MIN_LINE_PX ? null : current
      })
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    window.addEventListener('blur', onUp)
    return () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
      window.removeEventListener('blur', onUp)
    }
  }, [drawing, toWorld])

  const lineInfo = useMemo(() => (line ? lineCorrection(line.a, line.b) : null), [line])

  const alignToLine = () => {
    if (!line) return
    const { delta, length } = lineCorrection(line.a, line.b)
    if (length * view.scale < MIN_LINE_PX) return
    const nextAngle = roundAngle(angle + delta)
    onChange({
      angle: nextAngle,
      crop: recenterCrop(crop, angle, nextAngle, page.width, page.height),
    })
    setLine(null)
  }

  const onTransformEnd = () => {
    const node = rectRef.current
    if (!node) return
    const scaleX = node.scaleX()
    const scaleY = node.scaleY()
    node.scaleX(1)
    node.scaleY(1)
    commitCrop({
      x: node.x(),
      y: node.y(),
      w: crop.w * scaleX,
      h: crop.h * scaleY,
    })
  }

  // Strokes that must stay exactly 1 screen pixel regardless of the stage scale.
  const hairline = { strokeWidth: 1, strokeScaleEnabled: false }
  const masks = [
    { x: 0, y: 0, width: frame.w, height: crop.y },
    { x: 0, y: crop.y + crop.h, width: frame.w, height: Math.max(0, frame.h - crop.y - crop.h) },
    { x: 0, y: crop.y, width: crop.x, height: crop.h },
    {
      x: crop.x + crop.w,
      y: crop.y,
      width: Math.max(0, frame.w - crop.x - crop.w),
      height: crop.h,
    },
  ]

  const thirds = [1 / 3, 2 / 3]
  const pixelated = !!image && (page.width * view.scale) / image.naturalWidth > 1

  return (
    <div
      ref={containerRef}
      className="relative h-full w-full overflow-hidden"
      style={{ backgroundColor: palette.bg }}
    >
      <Stage
        ref={stageRef}
        width={box.w}
        height={box.h}
        scaleX={view.scale}
        scaleY={view.scale}
        x={view.x}
        y={view.y}
        draggable={spaceDown}
        onWheel={onWheel}
        onMouseDown={onStageMouseDown}
        onMouseMove={onStageMouseMove}
        onMouseLeave={() => setOverCrop(false)}
        onDragEnd={(event) => {
          if (event.target === stageRef.current) {
            setView((current) => ({ ...current, x: event.target.x(), y: event.target.y() }))
          }
        }}
        style={{
          cursor: shiftDown ? 'crosshair' : panning ? 'grabbing' : moving || overCrop ? 'move' : 'grab',
        }}
      >
        <Layer listening={false} imageSmoothingEnabled={!pixelated}>
          <Rect
            x={0}
            y={0}
            width={frame.w}
            height={frame.h}
            stroke={palette.frame}
            {...hairline}
          />
          {image ? (
            <KonvaImage
              image={image}
              x={frame.w / 2}
              y={frame.h / 2}
              offsetX={page.width / 2}
              offsetY={page.height / 2}
              width={page.width}
              height={page.height}
              rotation={-angle}
            />
          ) : null}
          {masks.map((mask, index) => (
            <Rect key={index} {...mask} fill={palette.mask} opacity={0.66} />
          ))}
        </Layer>

        <Layer>
          <Rect
            ref={rectRef}
            x={crop.x}
            y={crop.y}
            width={crop.w}
            height={crop.h}
            stroke={palette.accent}
            {...hairline}
            fill={palette.accentFaint}
            listening={false}
            onTransformEnd={onTransformEnd}
          />
          {thirds.map((ratio) => (
            <Line
              key={`v${ratio}`}
              points={[crop.x + crop.w * ratio, crop.y, crop.x + crop.w * ratio, crop.y + crop.h]}
              stroke={palette.accent}
              {...hairline}
              opacity={0.24}
              listening={false}
            />
          ))}
          {thirds.map((ratio) => (
            <Line
              key={`h${ratio}`}
              points={[crop.x, crop.y + crop.h * ratio, crop.x + crop.w, crop.y + crop.h * ratio]}
              stroke={palette.accent}
              {...hairline}
              opacity={0.24}
              listening={false}
            />
          ))}
          <Transformer
            ref={transformerRef}
            rotateEnabled={false}
            keepRatio={false}
            flipEnabled={false}
            borderStroke={palette.accent}
            borderStrokeWidth={1}
            anchorStroke={palette.accent}
            anchorStrokeWidth={1}
            anchorFill={palette.anchor}
            anchorSize={9}
            anchorCornerRadius={2}
            boundBoxFunc={(oldBox, newBox) =>
              newBox.width < 40 || newBox.height < 40 ? oldBox : newBox
            }
          />
        </Layer>

        <Layer listening={false}>
          {line ? (
            <Group>
              <Line
                points={[line.a.x, line.a.y, line.b.x, line.b.y]}
                stroke={palette.warn}
                strokeWidth={1.5}
                strokeScaleEnabled={false}
                shadowColor={palette.halo}
                shadowBlur={2}
                opacity={0.95}
              />
              <Circle
                x={line.a.x}
                y={line.a.y}
                radius={3 / view.scale}
                fill={palette.warn}
                stroke={palette.anchor}
                strokeWidth={1 / view.scale}
              />
              <Circle
                x={line.b.x}
                y={line.b.y}
                radius={3 / view.scale}
                fill={palette.warn}
                stroke={palette.anchor}
                strokeWidth={1 / view.scale}
              />
            </Group>
          ) : null}
        </Layer>
      </Stage>

      <div className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-2 p-3 text-[11px] text-ink-400">
        <span className="rounded bg-ink-900/80 px-2 py-1 font-mono">
          {frame.w} × {frame.h} frame
        </span>
        <div className="flex items-center gap-2">
          <span className="rounded bg-ink-900/80 px-2 py-1 font-mono">
            {Math.round(view.scale * 100)}%
          </span>
          <CanvasHelp page="align" />
        </div>
      </div>

      {line && lineInfo ? (
        <div className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-2 rounded-lg border border-ink-700 bg-ink-900/95 px-2 py-1.5 text-[11px] shadow-lg backdrop-blur">
          <span className="font-mono text-amber-300 light:text-amber-700">
            {lineInfo.delta >= 0 ? '+' : '−'}
            {Math.abs(lineInfo.delta).toFixed(2)}°
          </span>
          <span className="text-ink-400">to {lineInfo.horizontal ? 'horizontal' : 'vertical'}</span>
          <button
            type="button"
            onClick={alignToLine}
            className="rounded bg-accent-500 px-2 py-1 font-semibold text-on-accent transition hover:bg-accent-400"
          >
            Align
          </button>
          <button
            type="button"
            onClick={() => setLine(null)}
            className="rounded border border-ink-700 px-2 py-1 text-ink-300 transition hover:border-ink-500 hover:text-ink-0"
          >
            Clear
          </button>
        </div>
      ) : (
        <div className="pointer-events-none absolute bottom-3 left-3 rounded bg-ink-900/70 px-2 py-1 text-[10px] text-ink-600">
          drag the crop to move · Shift-drag to align · middle-drag to pan
        </div>
      )}

      <div className="absolute bottom-3 right-3 flex items-center gap-1 rounded-lg border border-ink-700 bg-ink-900/90 p-1 shadow-lg backdrop-blur">
        <ZoomButton label="−" onClick={() => zoomBy(1 / 1.25)} />
        <button
          type="button"
          onClick={fit}
          className="rounded px-2 py-1 text-[11px] font-medium text-ink-300 hover:bg-ink-800 hover:text-ink-0"
        >
          Fit
        </button>
        <ZoomButton label="+" onClick={() => zoomBy(1.25)} />
      </div>
    </div>
  )
}

function ZoomButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="h-7 w-7 rounded text-sm font-medium text-ink-300 hover:bg-ink-800 hover:text-ink-0"
    >
      {label}
    </button>
  )
}
