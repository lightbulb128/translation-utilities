import type Konva from 'konva'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Circle, Image as KonvaImage, Layer, Rect, Stage, Transformer } from 'react-konva'
import {
  api,
  type EmbedBox,
  type EmbedLayer,
  type EmbedPageInfo,
  type EmbedRasterLayer,
  type EmbedTextLayer,
} from '../api'
import { useCanvasPalette } from '../lib/theme'

export type EmbedTool = 'select' | 'erase' | 'region'

type Props = {
  page: EmbedPageInfo
  layers: EmbedLayer[]
  selectedId: string | null
  tool: EmbedTool
  brushSize: number
  tint: boolean
  pendingRegions: EmbedBox[]
  onSelect: (id: string | null) => void
  onLayerChange: (id: string, patch: Partial<EmbedLayer>) => void
  onAddRegion: (box: EmbedBox) => void
  onMaskCommit: (id: string, mask: HTMLCanvasElement) => void
  onTextMetrics: (id: string, width: number, height: number) => void
}

type CanvasSet = {
  gray: HTMLCanvasElement
  alpha: HTMLCanvasElement
  display: HTMLCanvasElement
  width: number
  height: number
}

const SELECT_TINT = 'rgba(255, 96, 96, 0.34)'
const OTHER_TINT = 'rgba(70, 130, 255, 0.24)'
const MIN_SCALE = 0.02
const MAX_SCALE = 6

function context(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('2d context unavailable')
  return ctx
}

function prepareCanvas(width: number, height: number): HTMLCanvasElement {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  return canvas
}

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new window.Image()
    image.decoding = 'async'
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error(`cannot load ${url}`))
    image.src = url
  })
}

function maskAlpha(gray: HTMLCanvasElement): HTMLCanvasElement {
  const source = context(gray).getImageData(0, 0, gray.width, gray.height)
  const canvas = prepareCanvas(gray.width, gray.height)
  const alpha = context(canvas).createImageData(gray.width, gray.height)
  for (let index = 0; index < source.data.length; index += 4) {
    alpha.data[index] = 255
    alpha.data[index + 1] = 255
    alpha.data[index + 2] = 255
    alpha.data[index + 3] = source.data[index]
  }
  context(canvas).putImageData(alpha, 0, 0)
  return canvas
}

function paint(set: CanvasSet, image: HTMLImageElement, tint: string | null) {
  const ctx = context(set.display)
  ctx.globalCompositeOperation = 'source-over'
  ctx.clearRect(0, 0, set.width, set.height)
  ctx.drawImage(image, 0, 0, set.width, set.height)
  ctx.globalCompositeOperation = 'destination-in'
  ctx.drawImage(set.alpha, 0, 0)
  if (tint) {
    ctx.globalCompositeOperation = 'source-atop'
    ctx.fillStyle = tint
    ctx.fillRect(0, 0, set.width, set.height)
  }
  ctx.globalCompositeOperation = 'source-over'
}

function clampRegion(box: EmbedBox, pageWidth: number, pageHeight: number): EmbedBox | null {
  const x = Math.max(0, Math.min(pageWidth - 1, Math.round(box.x)))
  const y = Math.max(0, Math.min(pageHeight - 1, Math.round(box.y)))
  const w = Math.max(1, Math.min(pageWidth - x, Math.round(box.w)))
  const h = Math.max(1, Math.min(pageHeight - y, Math.round(box.h)))
  return w < 6 || h < 6 ? null : { x, y, w, h }
}

export function EmbedCanvas(props: Props) {
  const {
    page,
    layers,
    selectedId,
    tool,
    brushSize,
    tint,
    pendingRegions,
    onSelect,
    onLayerChange,
    onAddRegion,
    onMaskCommit,
    onTextMetrics,
  } = props

  const palette = useCanvasPalette()
  const containerRef = useRef<HTMLDivElement>(null)
  const stageRef = useRef<Konva.Stage>(null)
  const transformerRef = useRef<Konva.Transformer>(null)
  const nodes = useRef(new Map<string, Konva.Image>())
  const canvases = useRef(new Map<string, CanvasSet>())
  const images = useRef(new Map<string, HTMLImageElement>())
  const pointer = useRef<{ x: number; y: number } | null>(null)
  const painting = useRef(false)
  const metricsRef = useRef(onTextMetrics)
  metricsRef.current = onTextMetrics

  const [size, setSize] = useState({ w: 1, h: 1 })
  const [view, setView] = useState({ scale: 0.1, x: 0, y: 0 })
  const [spaceDown, setSpaceDown] = useState(false)
  const [panning, setPanning] = useState(false)
  const [brushAt, setBrushAt] = useState<{ x: number; y: number } | null>(null)
  const [drawing, setDrawing] = useState<EmbedBox | null>(null)
  const [ready, setReady] = useState(0)
  const [base, setBase] = useState<{ url: string; image: HTMLImageElement | null }>({ url: '', image: null })

  const selected = layers.find((layer) => layer.id === selectedId) ?? null
  const selectedRaster = selected && selected.kind === 'raster' ? selected : null
  const selectedText = selected && selected.kind === 'text' ? selected : null
  const layerSignature = layers
    .filter((layer): layer is EmbedRasterLayer => layer.kind === 'raster')
    .map((layer) => `${layer.id}:${layer.mask ?? '-'}`)
    .join('|')
  const baseUrl = api.embedImageUrl(page.id, 'hi', page.sourceVersion)
  const baseImage = base.url === baseUrl ? base.image : null
  const pixelated = !!baseImage && (page.width * view.scale) / baseImage.naturalWidth > 1
  const editable = tool === 'select' && !panning && !spaceDown
  const brushRadius = Math.max(1, brushSize / 2)

  useEffect(() => {
    let alive = true
    const element = new window.Image()
    element.decoding = 'async'
    element.src = baseUrl
    element.onload = () => {
      if (alive) setBase({ url: baseUrl, image: element })
    }
    return () => {
      alive = false
      element.onload = null
    }
  }, [baseUrl])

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
    setView({ scale, x: (size.w - page.width * scale) / 2, y: (size.h - page.height * scale) / 2 })
  }, [page.height, page.width, size.h, size.w])

  useEffect(() => {
    const frame = window.requestAnimationFrame(fit)
    return () => window.cancelAnimationFrame(frame)
  }, [fit, page.id])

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

  useEffect(() => {
    let alive = true
    const build = async () => {
      for (const layer of layers) {
        if (layer.kind !== 'raster') continue
        try {
          const image = await loadImage(
            api.embedLayerImageUrl(page.id, layer.id, `${page.sourceVersion}:${layer.image}`),
          )
          if (!alive) return
          const width = image.naturalWidth
          const height = image.naturalHeight
          const gray = prepareCanvas(width, height)
          context(gray).fillStyle = '#ffffff'
          context(gray).fillRect(0, 0, width, height)
          if (layer.mask) {
            try {
              const maskImage = await loadImage(
                api.embedLayerMaskUrl(page.id, layer.id, `${page.sourceVersion}:${layer.mask}`),
              )
              if (!alive) return
              context(gray).drawImage(maskImage, 0, 0, width, height)
            } catch {
              /* treat a missing mask as fully visible */
            }
          }
          const alpha = maskAlpha(gray)
          const display = prepareCanvas(width, height)
          const set: CanvasSet = { gray, alpha, display, width, height }
          const tintColor = tint ? (layer.id === selectedId ? SELECT_TINT : OTHER_TINT) : null
          paint(set, image, tintColor)
          canvases.current.set(layer.id, set)
          images.current.set(layer.id, image)
        } catch {
          canvases.current.delete(layer.id)
        }
      }
      if (alive) setReady((value) => value + 1)
    }
    void build()
    return () => {
      alive = false
    }
  }, [page.id, layerSignature, tint, selectedId])

  useEffect(() => {
    const transformer = transformerRef.current
    if (!transformer) return
    const node = selectedId ? nodes.current.get(selectedId) ?? null : null
    transformer.nodes(node ? [node] : [])
    transformer.resizeEnabled(editable && selectedRaster !== null)
    transformer.getLayer()?.batchDraw()
  }, [selectedId, selectedRaster, editable, ready, layers])

  const toPage = useCallback((point: { x: number; y: number }) => {
    const stage = stageRef.current
    if (!stage) return { x: 0, y: 0 }
    return stage.getAbsoluteTransform().copy().invert().point(point)
  }, [])

  const applyBrush = useCallback(
    (point: { x: number; y: number }) => {
      if (!selectedRaster) return
      const set = canvases.current.get(selectedRaster.id)
      if (!set) return
      const localX = point.x - selectedRaster.x
      const localY = point.y - selectedRaster.y
      const grayCtx = context(set.gray)
      grayCtx.fillStyle = '#000000'
      grayCtx.beginPath()
      grayCtx.arc(localX, localY, brushRadius, 0, Math.PI * 2)
      grayCtx.fill()

      const alphaCtx = context(set.alpha)
      alphaCtx.globalCompositeOperation = 'destination-out'
      alphaCtx.beginPath()
      alphaCtx.arc(localX, localY, brushRadius, 0, Math.PI * 2)
      alphaCtx.fill()
      alphaCtx.globalCompositeOperation = 'source-over'

      const displayCtx = context(set.display)
      displayCtx.globalCompositeOperation = 'destination-out'
      displayCtx.beginPath()
      displayCtx.arc(localX, localY, brushRadius, 0, Math.PI * 2)
      displayCtx.fill()
      displayCtx.globalCompositeOperation = 'source-over'
      stageRef.current?.batchDraw()
    },
    [brushRadius, selectedRaster],
  )

  const pointerDown = () => {
    if (tool === 'select' || panning || spaceDown) return
    if (tool === 'erase') {
      if (!selectedRaster) return
      painting.current = true
      if (pointer.current) applyBrush(pointer.current)
      return
    }
    if (!pointer.current) return
    setDrawing({ x: pointer.current.x, y: pointer.current.y, w: 0, h: 0 })
  }

  const pointerMove = () => {
    if (!pointer.current) return
    if (painting.current) {
      applyBrush(pointer.current)
      return
    }
    if (drawing) {
      const start = { x: drawing.x, y: drawing.y }
      const x = Math.max(0, Math.min(start.x, pointer.current.x))
      const y = Math.max(0, Math.min(start.y, pointer.current.y))
      setDrawing({
        x: Math.round(x),
        y: Math.round(y),
        w: Math.round(Math.abs(pointer.current.x - start.x)),
        h: Math.round(Math.abs(pointer.current.y - start.y)),
      })
    }
  }

  const pointerUp = () => {
    if (painting.current) {
      painting.current = false
      if (selectedRaster) {
        const set = canvases.current.get(selectedRaster.id)
        if (set) onMaskCommit(selectedRaster.id, set.gray)
      }
      return
    }
    if (drawing) {
      const region = clampRegion(drawing, page.width, page.height)
      if (region) onAddRegion(region)
      setDrawing(null)
    }
  }

  const eventPoint = (event: Konva.KonvaEventObject<MouseEvent>) => {
    const position = event.target.getStage()?.getPointerPosition()
    return toPage({ x: position?.x ?? 0, y: position?.y ?? 0 })
  }

  return (
    <div
      ref={containerRef}
      className="relative h-full w-full overflow-hidden"
      style={{ backgroundColor: palette.bg, cursor: tool === 'select' ? 'default' : 'crosshair' }}
    >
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
        onMouseDown={(event) => {
          if (event.evt.button === 1 || spaceDown) return
          pointer.current = eventPoint(event)
          if (tool === 'select' && event.target === event.target.getStage()) onSelect(null)
          pointerDown()
        }}
        onMouseMove={(event) => {
          pointer.current = eventPoint(event)
          if (tool === 'erase') setBrushAt(pointer.current)
          pointerMove()
        }}
        onMouseUp={pointerUp}
        onMouseLeave={() => {
          pointer.current = null
          setBrushAt(null)
          pointerUp()
        }}
      >
        <Layer listening={tool === 'select'} imageSmoothingEnabled={!pixelated}>
          <Rect x={0} y={0} width={page.width} height={page.height} fill={palette.page} />
          {baseImage && <KonvaImage image={baseImage} x={0} y={0} width={page.width} height={page.height} />}
          {tint && selectedRaster && (
            <Rect x={0} y={0} width={page.width} height={page.height} fill="rgba(70,130,255,0.16)" listening={false} />
          )}

          {layers.map((layer) => {
            if (layer.kind === 'raster') {
              const set = canvases.current.get(layer.id)
              if (!set) return null
              return (
                <KonvaImage
                  key={layer.id}
                  ref={(node) => {
                    if (node) nodes.current.set(layer.id, node)
                    else nodes.current.delete(layer.id)
                  }}
                  image={set.display}
                  x={layer.x}
                  y={layer.y}
                  width={layer.w}
                  height={layer.h}
                  opacity={layer.opacity}
                  visible={layer.visible}
                  draggable={editable}
                  onClick={() => onSelect(layer.id)}
                  onTap={() => onSelect(layer.id)}
                  onDragEnd={(event) =>
                    onLayerChange(layer.id, { x: Math.round(event.target.x()), y: Math.round(event.target.y()) })
                  }
                  onTransformEnd={(event) => {
                    const node = event.target
                    const width = Math.max(8, Math.round(layer.w * node.scaleX()))
                    const height = Math.max(8, Math.round(layer.h * node.scaleY()))
                    node.scaleX(1)
                    node.scaleY(1)
                    onLayerChange(layer.id, {
                      x: Math.round(node.x()),
                      y: Math.round(node.y()),
                      w: width,
                      h: height,
                    })
                  }}
                  stroke={layer.id === selectedId ? palette.danger : undefined}
                  strokeWidth={layer.id === selectedId ? 1 : 0}
                  strokeScaleEnabled={false}
                />
              )
            }
            return (
              <TextNode
                key={`${layer.id}:${layer.text}:${layer.fontSize}:${layer.lineHeight}:${layer.columnGap}:${layer.color}`}
                page={page}
                layer={layer}
                selected={layer.id === selectedId}
                interactive={editable}
                register={(node) => {
                  if (node) nodes.current.set(layer.id, node)
                  else nodes.current.delete(layer.id)
                }}
                onSelect={() => onSelect(layer.id)}
                onChange={(patch) => onLayerChange(layer.id, patch)}
                onMetrics={(width, height) => metricsRef.current(layer.id, width, height)}
              />
            )
          })}

          {pendingRegions.map((region, index) => (
            <Rect
              key={`region-${index}`}
              x={region.x}
              y={region.y}
              width={region.w}
              height={region.h}
              stroke={palette.danger}
              strokeWidth={2}
              dash={[10, 6]}
              strokeScaleEnabled={false}
              listening={false}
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
        </Layer>

        {tool === 'erase' && brushAt && (
          <Layer listening={false}>
            <Circle
              x={brushAt.x}
              y={brushAt.y}
              radius={brushRadius}
              stroke={palette.cursor}
              strokeWidth={1}
              strokeScaleEnabled={false}
            />
          </Layer>
        )}

        <Layer>
          <Transformer
            ref={transformerRef}
            rotateEnabled={false}
            borderStrokeWidth={1}
            anchorStrokeWidth={1}
            anchorSize={8}
            boundBoxFunc={(oldBox, newBox) => (newBox.width < 8 || newBox.height < 8 ? oldBox : newBox)}
          />
        </Layer>
      </Stage>

      <div className="pointer-events-none absolute left-3 bottom-3 flex gap-2 font-mono text-[10px] text-ink-300">
        {selectedRaster && tool === 'erase' && (
          <span className="rounded bg-ink-900/80 px-2 py-1">erasing · brush {Math.round(brushSize)}px</span>
        )}
        {selectedText && (
          <span className="rounded bg-ink-900/80 px-2 py-1">
            {Math.round(selectedText.w)}×{Math.round(selectedText.h)} · {selectedText.fontSize.toFixed(1)}px
          </span>
        )}
      </div>
    </div>
  )
}

type TextNodeProps = {
  page: EmbedPageInfo
  layer: EmbedTextLayer
  selected: boolean
  interactive: boolean
  register: (node: Konva.Image | null) => void
  onSelect: () => void
  onChange: (patch: Partial<EmbedTextLayer>) => void
  onMetrics: (width: number, height: number) => void
}

function TextNode({ page, layer, selected, interactive, register, onSelect, onChange, onMetrics }: TextNodeProps) {
  const palette = useCanvasPalette()
  const url = api.embedTextUrl(page.id, layer, 0)
  const [image, setImage] = useState<HTMLImageElement | null>(null)
  const [failed, setFailed] = useState(false)
  const metricsRef = useRef(onMetrics)
  metricsRef.current = onMetrics

  useEffect(() => {
    let alive = true
    setFailed(false)
    loadImage(url)
      .then((loaded) => {
        if (!alive) return
        setImage(loaded)
        metricsRef.current(loaded.naturalWidth, loaded.naturalHeight)
      })
      .catch(() => {
        if (!alive) return
        setImage(null)
        setFailed(true)
      })
    return () => {
      alive = false
    }
  }, [url])

  if (!image) {
    if (!failed) return null
    return (
      <Rect
        x={layer.x}
        y={layer.y}
        width={Math.max(1, layer.w)}
        height={Math.max(1, layer.h)}
        stroke={palette.warn}
        dash={[4, 4]}
        strokeWidth={1}
        strokeScaleEnabled={false}
        onClick={onSelect}
      />
    )
  }

  return (
    <KonvaImage
      ref={register}
      image={image}
      x={layer.x}
      y={layer.y}
      opacity={layer.opacity}
      visible={layer.visible}
      draggable={interactive}
      onClick={onSelect}
      onTap={onSelect}
      onDragEnd={(event) => onChange({ x: Math.round(event.target.x()), y: Math.round(event.target.y()) })}
      stroke={selected ? palette.accent : undefined}
      strokeWidth={selected ? 1 : 0}
      strokeScaleEnabled={false}
    />
  )
}
