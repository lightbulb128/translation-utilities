import type Konva from 'konva'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Group, Image as KonvaImage, Layer, Rect, Stage, Text, Transformer } from 'react-konva'
import { api, type TranslateBubble, type TranslatePageInfo } from '../api'
import { CanvasHelp } from './CanvasHelp'
import { useCanvasPalette } from '../lib/theme'

type Props = {
  page: TranslatePageInfo
  bubbles: TranslateBubble[]
  selectedId: string | null
  onSelect: (id: string | null) => void
  onAdd: (box: TranslateBubble['box']) => void
  onChange: (id: string, patch: Partial<TranslateBubble>) => void
}

type Point = { x: number; y: number }

const MIN_BOX_SIZE = 12
const MIN_SCALE = 0.02
const MAX_SCALE = 4

export function BubbleCanvas({ page, bubbles, selectedId, onSelect, onAdd, onChange }: Props) {
  const palette = useCanvasPalette()
  const containerRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<Konva.Stage>(null)
  const selectedRectRef = useRef<Konva.Rect>(null)
  const transformerRef = useRef<Konva.Transformer>(null)
  const hoverTimer = useRef<number | null>(null)
  const [size, setSize] = useState({ w: 1, h: 1 })
  const [view, setView] = useState({ scale: 0.1, x: 0, y: 0 })
  const [imageResult, setImageResult] = useState<{
    url: string
    image: HTMLImageElement | null
    error: boolean
  }>({ url: '', image: null, error: false })
  const [spaceDown, setSpaceDown] = useState(false)
  const [panning, setPanning] = useState(false)
  const [drawStart, setDrawStart] = useState<Point | null>(null)
  const [drawBox, setDrawBox] = useState<TranslateBubble['box'] | null>(null)
  const [hoveredId, setHoveredId] = useState<string | null>(null)

  const imageUrl = api.translateImageUrl(page.id, 'hi', page.sourceVersion)
  const image = imageResult.url === imageUrl ? imageResult.image : null
  const imageError = imageResult.url === imageUrl && imageResult.error
  const pixelated = !!image && (page.width * view.scale) / image.naturalWidth > 1
  const selectedBubble = bubbles.find((bubble) => bubble.id === selectedId)
  const selectedColor =
    selectedBubble?.kind === 'outside_bubble' ? palette.warn : palette.accent
  const hoveredBubble = bubbles.find((bubble) => bubble.id === hoveredId)

  const cancelHoverTimer = () => {
    if (hoverTimer.current !== null) {
      window.clearTimeout(hoverTimer.current)
      hoverTimer.current = null
    }
  }

  const scheduleHoverClear = () => {
    cancelHoverTimer()
    hoverTimer.current = window.setTimeout(() => {
      setHoveredId(null)
      hoverTimer.current = null
    }, 140)
  }

  useEffect(() => {
    let alive = true
    const element = new window.Image()
    element.decoding = 'async'
    element.src = imageUrl
    element.onload = () => {
      if (alive) setImageResult({ url: imageUrl, image: element, error: false })
    }
    element.onerror = () => {
      if (alive) setImageResult({ url: imageUrl, image: null, error: true })
    }
    return () => {
      alive = false
      element.onload = null
    }
  }, [imageUrl])

  useEffect(() => {
    const node = containerRef.current
    if (!node) return
    const observer = new ResizeObserver(() => setSize({ w: node.clientWidth, h: node.clientHeight }))
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  const fit = useCallback(() => {
    if (size.w < 10 || size.h < 10) return
    const scale = Math.min((size.w * 0.92) / page.width, (size.h * 0.92) / page.height)
    setView({
      scale,
      x: (size.w - page.width * scale) / 2,
      y: (size.h - page.height * scale) / 2,
    })
  }, [page.height, page.width, size.h, size.w])

  useEffect(() => {
    const frame = window.requestAnimationFrame(fit)
    return () => window.cancelAnimationFrame(frame)
  }, [fit])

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
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (
        target &&
        (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable)
      ) {
        return
      }
      if (
        event.code !== 'KeyZ' ||
        event.repeat ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        !selectedBubble
      ) {
        return
      }
      event.preventDefault()
      onChange(selectedBubble.id, {
        kind: selectedBubble.kind === 'inside_bubble' ? 'outside_bubble' : 'inside_bubble',
      })
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onChange, selectedBubble])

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

  useEffect(() => {
    const transformer = transformerRef.current
    const rect = selectedRectRef.current
    if (transformer) {
      transformer.nodes(rect ? [rect] : [])
      transformer.getLayer()?.batchDraw()
    }
  }, [page.id, selectedId])

  useEffect(() => () => cancelHoverTimer(), [])

  const toWorld = useCallback((clientX: number, clientY: number): Point => {
    const stage = stageRef.current
    if (!stage) return { x: 0, y: 0 }
    const bounds = stage.container().getBoundingClientRect()
    return {
      x: (clientX - bounds.left - view.x) / view.scale,
      y: (clientY - bounds.top - view.y) / view.scale,
    }
  }, [view.scale, view.x, view.y])

  const startDrawing = (event: Konva.KonvaEventObject<MouseEvent>) => {
    if (event.evt.button !== 0 || spaceDown || event.target !== stageRef.current) return
    const point = toWorld(event.evt.clientX, event.evt.clientY)
    const start = {
      x: Math.max(0, Math.min(page.width, point.x)),
      y: Math.max(0, Math.min(page.height, point.y)),
    }
    setDrawStart(start)
    setDrawBox({ x: start.x, y: start.y, w: 0, h: 0 })
    onSelect(null)
  }

  useEffect(() => {
    if (!drawStart) return
    const update = (event: MouseEvent) => {
      const point = toWorld(event.clientX, event.clientY)
      const x = Math.max(0, Math.min(page.width, point.x))
      const y = Math.max(0, Math.min(page.height, point.y))
      setDrawBox({
        x: Math.min(drawStart.x, x),
        y: Math.min(drawStart.y, y),
        w: Math.abs(x - drawStart.x),
        h: Math.abs(y - drawStart.y),
      })
    }
    const finish = (event: MouseEvent) => {
      update(event)
      const point = toWorld(event.clientX, event.clientY)
      const x = Math.max(0, Math.min(page.width, point.x))
      const y = Math.max(0, Math.min(page.height, point.y))
      const left = Math.round(Math.min(drawStart.x, x))
      const top = Math.round(Math.min(drawStart.y, y))
      const width = Math.round(Math.abs(x - drawStart.x))
      const height = Math.round(Math.abs(y - drawStart.y))
      if (width >= MIN_BOX_SIZE && height >= MIN_BOX_SIZE) {
        onAdd({ x: left, y: top, w: width, h: height })
      }
      setDrawStart(null)
      setDrawBox(null)
    }
    const cancel = () => {
      setDrawStart(null)
      setDrawBox(null)
    }
    window.addEventListener('mousemove', update)
    window.addEventListener('mouseup', finish)
    window.addEventListener('blur', cancel)
    return () => {
      window.removeEventListener('mousemove', update)
      window.removeEventListener('mouseup', finish)
      window.removeEventListener('blur', cancel)
    }
  }, [drawStart, onAdd, page.height, page.width, toWorld])

  const onWheel = (event: Konva.KonvaEventObject<WheelEvent>) => {
    event.evt.preventDefault()
    const stage = stageRef.current
    const pointer = stage?.getPointerPosition()
    if (!pointer) return
    const nextScale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * (event.evt.deltaY > 0 ? 1 / 1.15 : 1.15)))
    const worldX = (pointer.x - view.x) / view.scale
    const worldY = (pointer.y - view.y) / view.scale
    setView({ scale: nextScale, x: pointer.x - worldX * nextScale, y: pointer.y - worldY * nextScale })
  }

  const zoomBy = (factor: number) => {
    const nextScale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor))
    const worldX = (size.w / 2 - view.x) / view.scale
    const worldY = (size.h / 2 - view.y) / view.scale
    setView({ scale: nextScale, x: size.w / 2 - worldX * nextScale, y: size.h / 2 - worldY * nextScale })
  }

  const commitBox = (bubble: TranslateBubble, box: TranslateBubble['box']) => {
    const w = Math.max(1, Math.min(page.width, Math.round(box.w)))
    const h = Math.max(1, Math.min(page.height, Math.round(box.h)))
    const x = Math.max(0, Math.min(page.width - w, Math.round(box.x)))
    const y = Math.max(0, Math.min(page.height - h, Math.round(box.y)))
    onChange(bubble.id, { box: { x, y, w, h } })
  }

  const onTransformEnd = (bubble: TranslateBubble) => {
    const node = selectedRectRef.current
    if (!node) return
    const scaleX = node.scaleX()
    const scaleY = node.scaleY()
    node.scaleX(1)
    node.scaleY(1)
    commitBox(bubble, {
      x: node.x(),
      y: node.y(),
      w: bubble.box.w * scaleX,
      h: bubble.box.h * scaleY,
    })
  }

  const orderedBubbles = useMemo(() => [...bubbles].sort((a, b) => a.order - b.order), [bubbles])
  const selectedIndex = orderedBubbles.findIndex((bubble) => bubble.id === selectedId)
  const cursor = panning ? 'grabbing' : spaceDown ? 'grab' : 'crosshair'

  return (
    <div
      ref={containerRef}
      className="relative h-full w-full overflow-hidden"
      style={{ backgroundColor: palette.bg }}
    >
      <Stage
        ref={stageRef}
        width={size.w}
        height={size.h}
        scaleX={view.scale}
        scaleY={view.scale}
        x={view.x}
        y={view.y}
        draggable={spaceDown}
        onMouseDown={startDrawing}
        onWheel={onWheel}
        onDragEnd={(event) => {
          if (event.target === stageRef.current) {
            setView((current) => ({ ...current, x: event.target.x(), y: event.target.y() }))
          }
        }}
        style={{ cursor }}
      >
        <Layer listening={false} imageSmoothingEnabled={!pixelated}>
          {image ? <KonvaImage image={image} width={page.width} height={page.height} /> : null}
        </Layer>
        <Layer>
          {orderedBubbles.map((bubble, index) => {
            const selected = bubble.id === selectedId
            const inside = bubble.kind === 'inside_bubble'
            const color = inside ? palette.accent : palette.warn
            return (
              <Group key={bubble.id}>
                <Rect
                  ref={selected ? selectedRectRef : undefined}
                  x={bubble.box.x}
                  y={bubble.box.y}
                  width={bubble.box.w}
                  height={bubble.box.h}
                  stroke={color}
                  strokeWidth={selected ? 3 : 2}
                  strokeScaleEnabled={false}
                  fill={
                    selected
                      ? inside
                        ? palette.accentSoft
                        : palette.warnSoft
                      : 'rgba(14,17,22,0.12)'
                  }
                  draggable={!spaceDown}
                  onClick={(event) => {
                    event.cancelBubble = true
                    onSelect(bubble.id)
                  }}
                  onTap={() => onSelect(bubble.id)}
                  onMouseEnter={() => {
                    cancelHoverTimer()
                    setHoveredId(bubble.id)
                  }}
                  onMouseLeave={scheduleHoverClear}
                  onDragStart={() => onSelect(bubble.id)}
                  onDragEnd={(event) =>
                    commitBox(bubble, { ...bubble.box, x: event.target.x(), y: event.target.y() })
                  }
                  onTransformEnd={() => onTransformEnd(bubble)}
                />
                <Text
                  x={bubble.box.x + 3}
                  y={bubble.box.y + 3}
                  text={String(index + 1)}
                  fontSize={24 / view.scale}
                  fontStyle="bold"
                  fill={color}
                  shadowColor={palette.halo}
                  shadowBlur={3 / view.scale}
                  listening={false}
                />
              </Group>
            )
          })}
          {drawBox ? (
            <Rect
              {...{ x: drawBox.x, y: drawBox.y, width: drawBox.w, height: drawBox.h }}
              stroke={palette.accent}
              strokeWidth={2}
              strokeScaleEnabled={false}
              dash={[7 / view.scale, 5 / view.scale]}
              fill={palette.accentSoft}
              listening={false}
            />
          ) : null}
          <Transformer
            ref={transformerRef}
            rotateEnabled={false}
            keepRatio={false}
            flipEnabled={false}
            borderStroke={selectedColor}
            borderStrokeWidth={1}
            anchorStroke={selectedColor}
            anchorStrokeWidth={1}
            anchorFill={palette.anchor}
            anchorSize={9}
            boundBoxFunc={(oldBox, nextBox) =>
              nextBox.width < MIN_BOX_SIZE || nextBox.height < MIN_BOX_SIZE ? oldBox : nextBox
            }
          />
        </Layer>
      </Stage>

      <div className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-2 p-3 text-[11px] text-ink-400">
        <span className="rounded bg-ink-900/80 px-2 py-1 font-mono">
          {page.width} × {page.height} · {orderedBubbles.length} boxes
        </span>
        <div className="flex items-center gap-2">
          <span className="rounded bg-ink-900/80 px-2 py-1 font-mono">{Math.round(view.scale * 100)}%</span>
          <CanvasHelp page="translate" />
        </div>
      </div>

      <div className="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-lg border border-ink-700 bg-ink-900/95 p-1 shadow-lg backdrop-blur">
        <button type="button" onClick={() => zoomBy(1 / 1.2)} className="rounded px-2 py-1 text-[11px] text-ink-300 hover:bg-ink-800">−</button>
        <button type="button" onClick={fit} className="rounded px-2 py-1 text-[10px] text-ink-300 hover:bg-ink-800">Fit</button>
        <button type="button" onClick={() => zoomBy(1.2)} className="rounded px-2 py-1 text-[11px] text-ink-300 hover:bg-ink-800">+</button>
        <span className="mx-1 h-4 w-px bg-ink-700" />
        <span className="px-1 text-[10px] text-ink-400">Drag empty image to draw · Space-drag to pan</span>
      </div>

      {selectedBubble ? (
        <div className="pointer-events-none absolute left-3 top-14 rounded bg-ink-900/85 px-2 py-1 text-[10px] text-ink-400">
          Box {selectedIndex + 1} · {bubbleKindLabel(selectedBubble.kind)}
        </div>
      ) : null}
      {hoveredBubble ? (
        <div
          className="absolute z-10 max-h-[320px] overflow-y-auto rounded-lg border border-accent-500/50 bg-ink-950/95 p-3 text-[11px] shadow-xl backdrop-blur"
          style={hoverCardStyle(hoveredBubble, view, size)}
          onMouseEnter={cancelHoverTimer}
          onMouseLeave={() => setHoveredId(null)}
        >
          <div className="mb-2 flex items-center justify-between gap-3">
            <span className="text-[9px] font-semibold uppercase tracking-wide text-accent-400">Type</span>
            <span className="text-right font-medium text-ink-0">{bubbleKindLabel(hoveredBubble.kind)}</span>
          </div>
          <HoverText label="Original text" value={hoveredBubble.text} />
          <HoverText label="Translated text" value={hoveredBubble.translation} />
        </div>
      ) : null}
      {imageError ? (
        <div role="alert" className="absolute inset-0 grid place-items-center bg-ink-950/85 text-[12px] text-red-300 light:text-red-700">
          Could not load this page image.
        </div>
      ) : null}
    </div>
  )
}

function hoverCardStyle(
  bubble: TranslateBubble,
  view: { scale: number; x: number; y: number },
  size: { w: number; h: number },
) {
  const width = Math.min(300, Math.max(180, size.w - 16))
  const right = view.x + (bubble.box.x + bubble.box.w) * view.scale + 10
  const leftSide = view.x + bubble.box.x * view.scale - width - 10
  const left = right + width <= size.w - 8 ? right : Math.max(8, leftSide)
  const top = Math.min(Math.max(8, view.y + bubble.box.y * view.scale), Math.max(8, size.h - 328))
  return { left, top, width }
}

function bubbleKindLabel(kind: TranslateBubble['kind']) {
  const labels: Record<TranslateBubble['kind'], string> = {
    inside_bubble: 'Inside Bubble',
    outside_bubble: 'Outside Bubble',
  }
  return labels[kind]
}

function HoverText({ label, value }: { label: string; value: string }) {
  return (
    <div className="mb-3 last:mb-0">
      <div className="mb-1 text-[9px] font-semibold uppercase tracking-wide text-ink-400">{label}</div>
      <p className="whitespace-pre-wrap break-words leading-relaxed text-ink-0">{value || '—'}</p>
    </div>
  )
}
