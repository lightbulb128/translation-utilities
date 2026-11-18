import type Konva from 'konva'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Circle, Image as KonvaImage, Layer, Line, Rect, Stage } from 'react-konva'
import { Check, Maximize, X } from 'lucide-react'
import { api, type Embed3PageDoc, type Embed3PageInfo, type Embed3TextLayer } from '../api'
import { CanvasHelp } from './CanvasHelp'
import { useCanvasPalette } from '../lib/theme'

export type Embed3Tool = 'select' | 'bubble' | 'rect' | 'text' | 'erase'

type Props = {
  page: Embed3PageInfo
  doc: Embed3PageDoc
  previewVersion: number
  showOriginal: boolean
  showAnnotations: boolean
  annotations: { x: number; y: number; w: number; h: number }[]
  selectionUrl: string | null
  rasterOverlayUrl: string | null
  tool: Embed3Tool
  brushRadius: number
  zoomScale: number
  zoomToken: number
  selectedId: string | null
  onSelect: (id: string | null) => void
  onMoveText: (id: string, anchorX: number, y: number) => void
  onToggleAccepted: (id: string) => void
  onBubbleSelect: (x: number, y: number, subtract: boolean) => void
  onRectSelect: (x: number, y: number, w: number, h: number, subtract: boolean) => void
  onPlaceText: (x: number, y: number) => void
  onEraseStroke: (points: { x: number; y: number }[], radius: number) => void
}

const MIN_SCALE = 0.02
const MAX_SCALE = 8
const DRAG_THRESHOLD = 5

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new window.Image()
    image.decoding = 'async'
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error(`cannot load ${url}`))
    image.src = url
  })
}

export function Embed3Canvas(props: Props) {
  const {
    page,
    doc,
    previewVersion,
    showOriginal,
    showAnnotations,
    annotations,
    selectionUrl,
    rasterOverlayUrl,
    tool,
    brushRadius,
    zoomScale,
    zoomToken,
    selectedId,
    onSelect,
    onMoveText,
    onToggleAccepted,
    onBubbleSelect,
    onRectSelect,
    onPlaceText,
    onEraseStroke,
  } = props
  const palette = useCanvasPalette()
  const containerRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<Konva.Stage>(null)
  const [size, setSize] = useState({ w: 1, h: 1 })
  const [view, setView] = useState({ scale: 0.1, x: 0, y: 0 })
  const [spaceDown, setSpaceDown] = useState(false)
  const [panning, setPanning] = useState(false)
  const [base, setBase] = useState<HTMLImageElement | null>(null)
  const [drawing, setDrawing] = useState<{ x: number; y: number; w: number; h: number } | null>(null)
  const [stroke, setStroke] = useState<{ points: { x: number; y: number }[]; radius: number } | null>(null)
  const strokeRef = useRef<{ points: { x: number; y: number }[]; radius: number } | null>(null)
  const [pointer, setPointer] = useState<{ x: number; y: number } | null>(null)
  const start = useRef<{ x: number; y: number; screenX: number; screenY: number } | null>(null)
  const moved = useRef(false)
  const pointerRef = useRef<{ x: number; y: number } | null>(null)

  const baseUrl = showOriginal
    ? api.embed3SourceUrl(page.id, 'hi', previewVersion, page.sourceVersion)
    : api.embed3PreviewUrl(page.id, 'hi', previewVersion, `${page.sourceVersion}:${doc.rasterVersion}`)
  const pixelated = !!base && (page.width * view.scale) / base.naturalWidth > 1

  useEffect(() => {
    let alive = true
    loadImage(baseUrl)
      .then((image) => {
        if (alive) setBase(image)
      })
      .catch(() => {
        if (alive) setBase(null)
      })
    return () => {
      alive = false
    }
  }, [baseUrl])

  useEffect(() => {
    const node = containerRef.current
    if (!node) return
    const update = () => setSize({ w: node.clientWidth, h: node.clientHeight })
    // Measure once synchronously: a headless/background page may never deliver
    // the observer's initial callback, and the stage would stay 1x1.
    update()
    const observer = new ResizeObserver(update)
    observer.observe(node)
    window.addEventListener('resize', update)
    const frame = window.requestAnimationFrame(update)
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', update)
      window.cancelAnimationFrame(frame)
    }
  }, [])

  const fit = useCallback(() => {
    if (size.w < 10 || size.h < 10) return
    const scale = Math.min((size.w * 0.94) / page.width, (size.h * 0.94) / page.height)
    setView({ scale, x: (size.w - page.width * scale) / 2, y: (size.h - page.height * scale) / 2 })
  }, [page.height, page.width, size.h, size.w])

  useEffect(() => {
    const frame = window.requestAnimationFrame(fit)
    return () => window.cancelAnimationFrame(frame)
  }, [fit, page.id])

  const pageRef = useRef(page)
  useEffect(() => {
    pageRef.current = page
  }, [page])
  const sizeRef = useRef(size)
  useEffect(() => {
    sizeRef.current = size
  }, [size])

  useEffect(() => {
    if (!zoomToken) return
    const { w, h } = sizeRef.current
    const current = pageRef.current
    if (w < 10 || h < 10) return
    const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, zoomScale))
    setView({
      scale,
      x: (w - current.width * scale) / 2,
      y: (h - current.height * scale) / 2,
    })
  }, [zoomScale, zoomToken])

  useEffect(() => {
    const down = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
      if (event.code === 'Space') {
        event.preventDefault()
        setSpaceDown(true)
      }
    }
    const up = (event: KeyboardEvent) => {
      if (event.code === 'Space') setSpaceDown(false)
    }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
    }
  }, [])

  useEffect(() => {
    const node = containerRef.current
    if (!node) return
    const onDown = (event: MouseEvent) => {
      if (event.button !== 1) return
      event.preventDefault()
      event.stopPropagation()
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
    }
    node.addEventListener('mousedown', onDown, true)
    return () => node.removeEventListener('mousedown', onDown, true)
  }, [])

  const toPage = useCallback((point: { x: number; y: number }) => {
    const stage = stageRef.current
    if (!stage) return { x: 0, y: 0 }
    return stage.getAbsoluteTransform().copy().invert().point(point)
  }, [])

  const eventPoint = (event: Konva.KonvaEventObject<MouseEvent>) => {
    const point = event.target.getStage()?.getPointerPosition()
    return toPage({ x: point?.x ?? 0, y: point?.y ?? 0 })
  }

  const begin = (event: Konva.KonvaEventObject<MouseEvent>) => {
    if (event.evt.button === 1 || spaceDown) return
    const point = eventPoint(event)
    const screen = event.target.getStage()?.getPointerPosition()
    start.current = {
      x: Math.round(point.x),
      y: Math.round(point.y),
      screenX: screen?.x ?? 0,
      screenY: screen?.y ?? 0,
    }
    moved.current = false
    pointerRef.current = point
    setPointer(point)
    if (tool === 'select' && event.target === event.target.getStage()) {
      onSelect(null)
    }
    if (tool === 'rect') {
      setDrawing({ x: Math.round(point.x), y: Math.round(point.y), w: 0, h: 0 })
    }
    if (tool === 'erase') {
      const next = {
        radius: brushRadius,
        points: [{ x: Math.round(point.x), y: Math.round(point.y) }],
      }
      strokeRef.current = next
      setStroke(next)
    }
  }

  const move = (event: Konva.KonvaEventObject<MouseEvent>) => {
    const point = eventPoint(event)
    pointerRef.current = point
    setPointer(point)
    const origin = start.current
    const screen = event.target.getStage()?.getPointerPosition()
    if (origin && screen) {
      if (Math.abs(screen.x - origin.screenX) > DRAG_THRESHOLD || Math.abs(screen.y - origin.screenY) > DRAG_THRESHOLD) {
        moved.current = true
      }
    }
    if (drawing && origin) {
      const x = Math.max(0, Math.min(origin.x, point.x))
      const y = Math.max(0, Math.min(origin.y, point.y))
      setDrawing({
        x: Math.round(x),
        y: Math.round(y),
        w: Math.round(Math.abs(point.x - origin.x)),
        h: Math.round(Math.abs(point.y - origin.y)),
      })
    }
    if (stroke && origin) {
      const current = strokeRef.current
      if (current) {
        const last = current.points[current.points.length - 1]
        const spacing = Math.max(1, brushRadius / 3)
        if (Math.hypot(point.x - last.x, point.y - last.y) >= spacing) {
          const next = {
            radius: current.radius,
            points: [...current.points, { x: Math.round(point.x), y: Math.round(point.y) }],
          }
          strokeRef.current = next
          setStroke(next)
        }
      }
    }
  }

  const end = (event: Konva.KonvaEventObject<MouseEvent>) => {
    const origin = start.current
    const point = pointerRef.current
    start.current = null
    if (!origin || !point || spaceDown) {
      setDrawing(null)
      return
    }
    const subtract = event.evt.altKey
    if (tool === 'erase') {
      const current = strokeRef.current
      if (current?.points.length) onEraseStroke(current.points, current.radius)
      strokeRef.current = null
      setStroke(null)
      return
    }
    if (tool === 'rect' && drawing) {
      if (drawing.w >= 4 && drawing.h >= 4) {
        onRectSelect(drawing.x, drawing.y, drawing.w, drawing.h, subtract)
      }
      setDrawing(null)
      return
    }
    if (!moved.current) {
      if (tool === 'bubble') {
        onBubbleSelect(origin.x, origin.y, subtract)
      } else if (tool === 'text') {
        onPlaceText(origin.x, origin.y)
      }
    }
    setDrawing(null)
  }

  const cursor = panning
    ? 'grabbing'
    : spaceDown
      ? 'grab'
      : tool === 'select'
        ? 'default'
        : 'crosshair'
  const selectedLayer = doc.texts.find((layer) => layer.id === selectedId && layer.visible) ?? null
  const acceptButton = selectedLayer
    ? {
        x: view.x
          + (selectedLayer.anchorX - (selectedLayer.anchorOffsetX ?? selectedLayer.w / 2) + selectedLayer.w) * view.scale,
        y: view.y + (selectedLayer.y - (selectedLayer.anchorOffsetY ?? 0)) * view.scale,
      }
    : null

  return (
    <div ref={containerRef} className="relative h-full w-full overflow-hidden" style={{ backgroundColor: palette.bg, cursor }}>
      <Stage
        ref={stageRef}
        width={size.w}
        height={size.h}
        x={view.x}
        y={view.y}
        scaleX={view.scale}
        scaleY={view.scale}
        onWheel={(event) => {
          event.evt.preventDefault()
          const position = stageRef.current?.getPointerPosition()
          if (!position) return
          const factor = event.evt.deltaY < 0 ? 1.12 : 1 / 1.12
          const next = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor))
          const world = { x: (position.x - view.x) / view.scale, y: (position.y - view.y) / view.scale }
          setView({ scale: next, x: position.x - world.x * next, y: position.y - world.y * next })
        }}
        onMouseDown={begin}
        onMouseMove={move}
        onMouseUp={end}
        onMouseLeave={() => {
          pointerRef.current = null
          setPointer(null)
          setDrawing(null)
          strokeRef.current = null
          setStroke(null)
        }}
      >
        <Layer imageSmoothingEnabled={!pixelated} listening={!panning && !spaceDown}>
          <Rect x={0} y={0} width={page.width} height={page.height} fill={palette.page} listening={false} />
          {base && <KonvaImage image={base} x={0} y={0} width={page.width} height={page.height} listening={false} />}

          {tool === 'erase' && (
            <SelectionImage url={rasterOverlayUrl} width={page.width} height={page.height} />
          )}

          {tool !== 'erase' && (
            <SelectionImage url={selectionUrl} width={page.width} height={page.height} />
          )}

          {showAnnotations &&
            annotations.map((box, index) => (
              <Rect
                key={`annotation-${index}`}
                x={box.x}
                y={box.y}
                width={box.w}
                height={box.h}
                stroke={palette.accent}
                strokeWidth={1}
                dash={[8, 6]}
                strokeScaleEnabled={false}
                listening={false}
              />
            ))}

          {doc.texts.map((layer) => (
            <TextLayerNode
              key={layer.id}
              page={page}
              layer={layer}
              selected={layer.id === selectedId}
              interactive={tool === 'select' && !panning && !spaceDown}
              onSelect={onSelect}
              onMove={onMoveText}
            />
          ))}

          {drawing && (
            <Rect
              x={drawing.x}
              y={drawing.y}
              width={drawing.w}
              height={drawing.h}
              stroke={palette.warn}
              strokeWidth={2}
              dash={[8, 5]}
              strokeScaleEnabled={false}
              listening={false}
            />
          )}

          {tool === 'erase' && stroke && (
            <Line
              points={stroke.points.flatMap((point) => [point.x, point.y])}
              stroke={palette.warn}
              strokeWidth={stroke.radius * 2}
              lineCap="round"
              lineJoin="round"
              opacity={0.45}
              listening={false}
            />
          )}

          {tool === 'erase' && pointer && !panning && !spaceDown && (
            <Circle
              x={pointer.x}
              y={pointer.y}
              radius={brushRadius}
              stroke={palette.accent}
              strokeWidth={1}
              strokeScaleEnabled={false}
              listening={false}
            />
          )}
        </Layer>
      </Stage>

      <div className="pointer-events-none absolute inset-x-0 top-0 flex justify-end p-3">
        <CanvasHelp page="embed3" />
      </div>

      {selectedLayer && acceptButton && tool === 'select' && !panning && (
        <button
          type="button"
          aria-label={selectedLayer.accepted ? 'Mark text unaccepted' : 'Accept text'}
          title={selectedLayer.accepted
            ? 'Accepted: rasterised into exports — click to un-accept'
            : 'Accept this text: only accepted text is rasterised into exports'}
          onPointerDown={(event) => event.stopPropagation()}
          onClick={(event) => {
            event.stopPropagation()
            onToggleAccepted(selectedLayer.id)
          }}
          style={{ left: acceptButton.x, top: acceptButton.y }}
          className={`absolute z-10 grid h-10 w-10 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full border shadow-md transition ${
            selectedLayer.accepted
              ? 'border-emerald-500/60 bg-ink-900/90 text-emerald-400 hover:border-red-500/70 hover:text-red-300'
              : 'border-amber-500/60 bg-ink-900/90 text-amber-300 hover:border-emerald-500/70 hover:text-emerald-400'
          }`}
        >
          {selectedLayer.accepted ? <Check size={19} /> : <X size={19} />}
        </button>
      )}

      <div className="pointer-events-none absolute bottom-3 left-3 flex gap-2 font-mono text-[10px] text-ink-300">
        <span className="rounded bg-ink-900/80 px-2 py-1">
          {Math.round(view.scale * 100)}% · {page.width}×{page.height}
        </span>
        {pointer && (
          <span className="rounded bg-ink-900/80 px-2 py-1">
            {Math.round(pointer.x)}, {Math.round(pointer.y)}
          </span>
        )}
        <span className="rounded bg-ink-900/80 px-2 py-1">
          {tool === 'select'
            ? 'drag text · arrows nudge'
            : tool === 'bubble'
              ? 'click paper to select · Alt subtracts · middle-drag pans'
              : tool === 'rect'
                ? 'drag a rectangle · Alt subtracts · middle-drag pans'
                : tool === 'erase'
                  ? 'drag to erase raster edits · tinted areas are painted · middle-drag pans'
                  : 'click to place text'}
        </span>
      </div>

      <button
        type="button"
        onClick={fit}
        title="Fit page to the window"
        className="absolute bottom-3 right-3 flex items-center gap-1 rounded-md border border-ink-700 bg-ink-900/85 px-2 py-1 text-[10px] text-ink-300 hover:border-ink-500 hover:text-ink-0"
      >
        <Maximize size={11} /> Fit
      </button>
    </div>
  )
}

function SelectionImage({ url, width, height }: { url: string | null; width: number; height: number }) {
  const [image, setImage] = useState<HTMLImageElement | null>(null)
  useEffect(() => {
    let alive = true
    if (!url) {
      setImage(null)
      return
    }
    loadImage(url)
      .then((loaded) => {
        if (alive) setImage(loaded)
      })
      .catch(() => {
        if (alive) setImage(null)
      })
    return () => {
      alive = false
    }
  }, [url])
  if (!image) return null
  return <KonvaImage image={image} x={0} y={0} width={width} height={height} listening={false} />
}

type TextLayerNodeProps = {
  page: Embed3PageInfo
  layer: Embed3TextLayer
  selected: boolean
  interactive: boolean
  onSelect: (id: string) => void
  onMove: (id: string, anchorX: number, y: number) => void
}

function TextLayerNode({ page, layer, selected, interactive, onSelect, onMove }: TextLayerNodeProps) {
  const palette = useCanvasPalette()
  const [image, setImage] = useState<HTMLImageElement | null>(null)
  const [dragging, setDragging] = useState(false)
  const url = !layer.needRender && layer.renderedKey
    ? api.embed3TextUrl(page.id, layer.id, layer.renderedKey)
    : ''

  useEffect(() => {
    let alive = true
    if (!url) {
      setImage(null)
      return
    }
    loadImage(url)
      .then((loaded) => {
        if (alive) setImage(loaded)
      })
      .catch(() => {
        if (alive) setImage(null)
      })
    return () => {
      alive = false
    }
  }, [url, page.id, layer.id])

  if (!layer.visible) return null
  const offsetX = image && layer.anchorOffsetX != null ? layer.anchorOffsetX : layer.w / 2
  const offsetY = image && layer.anchorOffsetY != null ? layer.anchorOffsetY : 0
  const left = layer.anchorX - offsetX
  const top = layer.y - offsetY
  const opacity = dragging ? 0.45 : layer.opacity

  if (!image) {
    const width = Math.max(24, layer.w > 1 ? layer.w : layer.fontSize * 1.4)
    const height = Math.max(24, layer.h > 1 ? layer.h : layer.fontSize * 1.8)
    return (
      <Rect
        x={layer.anchorX - width / 2}
        y={layer.y}
        width={width}
        height={height}
        fill={palette.warnSoft}
        stroke={layer.accepted ? palette.accent : palette.warn}
        strokeWidth={selected ? 4 : 2}
        dash={layer.accepted ? undefined : [6, 4]}
        strokeScaleEnabled={false}
        listening={interactive}
        draggable={interactive}
        onDragStart={() => setDragging(true)}
        onDragEnd={(event) => {
          setDragging(false)
          onMove(layer.id, event.target.x() + width / 2, event.target.y())
        }}
        onClick={() => onSelect(layer.id)}
        onTap={() => onSelect(layer.id)}
      />
    )
  }

  return (
    <>
      <KonvaImage
        image={image}
        x={left}
        y={top}
        width={layer.w}
        height={layer.h}
        opacity={opacity}
        listening={interactive}
        draggable={interactive}
        onDragStart={() => {
          setDragging(true)
          onSelect(layer.id)
        }}
        onDragEnd={(event) => {
          setDragging(false)
          onMove(layer.id, event.target.x() + offsetX, event.target.y() + offsetY)
        }}
        onClick={() => onSelect(layer.id)}
        onTap={() => onSelect(layer.id)}
      />
      {/* Every layer keeps a visible box: orange while unaccepted, blue once
          accepted, and twice as thick for the selected layer. */}
      <Rect
        x={left}
        y={top}
        width={layer.w}
        height={layer.h}
        stroke={layer.accepted ? palette.accent : palette.warn}
        strokeWidth={selected ? 4 : 2}
        dash={layer.accepted ? undefined : [6, 4]}
        strokeScaleEnabled={false}
        listening={false}
      />
    </>
  )
}
