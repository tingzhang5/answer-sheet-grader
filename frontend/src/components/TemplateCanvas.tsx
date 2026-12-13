import React, { useRef, useState } from 'react'
import { FileText, Hash, MousePointer, SquareDashed, UserSquare2, ZoomIn, ZoomOut } from 'lucide-react'
import type { BubbleBlock, IdBubbleBlock, NameRegion, SubjectiveRegion } from '../types'

interface Props {
  imageUrl: string
  blocks: BubbleBlock[]
  idBlocks: IdBubbleBlock[]
  nameRegions: NameRegion[]
  subjectiveRegions: SubjectiveRegion[]
  selectedId: string | null
  onSelect: (id: string | null) => void
  onChangeBlocks: (blocks: BubbleBlock[]) => void
  onChangeIdBlocks: (blocks: IdBubbleBlock[]) => void
  onChangeNameRegions: (regions: NameRegion[]) => void
  onChangeSubjectiveRegions: (regions: SubjectiveRegion[]) => void
}

type ToolMode = 'bubble' | 'id_block' | 'name' | 'subjective' | 'select'

type DragState =
  | {
      kind: 'create'
      mode: 'bubble' | 'id_block' | 'name' | 'subjective'
      startX: number
      startY: number
      curX: number
      curY: number
    }
  | {
      kind: 'move' | 'resize'
      targetType: 'bubble' | 'id_block' | 'name' | 'subjective'
      id: string
      startX: number
      startY: number
      orig: { x: number; y: number; w: number; h: number }
    }

const LETTERS = 'ABCDEFGH'

export const TemplateCanvas: React.FC<Props> = ({
  imageUrl,
  blocks,
  idBlocks,
  nameRegions,
  subjectiveRegions,
  selectedId,
  onSelect,
  onChangeBlocks,
  onChangeIdBlocks,
  onChangeNameRegions,
  onChangeSubjectiveRegions,
}) => {
  const [tool, setTool] = useState<ToolMode>('bubble')
  const [zoom, setZoom] = useState<number>(1)
  const [drag, setDrag] = useState<DragState | null>(null)
  const containerRef = useRef<HTMLDivElement | null>(null)

  const getNormPoint = (e: React.PointerEvent<HTMLElement>): { x: number; y: number } => {
    const el = containerRef.current
    if (!el) return { x: 0, y: 0 }
    const rect = el.getBoundingClientRect()
    const x = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width))
    const y = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height))
    return { x, y }
  }

  const nextStartQ = (): number => {
    if (blocks.length === 0) return 1
    return Math.max(...blocks.map((b) => b.start_q + b.question_count))
  }

  const nextSubjQ = (): number => {
    const choiceMax = nextStartQ() - 1
    const subjMax = subjectiveRegions.reduce((m, r) => Math.max(m, r.question_no), choiceMax)
    return subjMax + 1
  }

  const handleCanvasPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (tool === 'select') {
      onSelect(null)
      return
    }
    const pt = getNormPoint(e)
    e.currentTarget.setPointerCapture(e.pointerId)
    setDrag({
      kind: 'create',
      mode: tool,
      startX: pt.x,
      startY: pt.y,
      curX: pt.x,
      curY: pt.y,
    })
  }

  const handleBoxPointerDown = (
    e: React.PointerEvent<HTMLDivElement>,
    targetType: 'bubble' | 'id_block' | 'name' | 'subjective',
    item: { id: string; x: number; y: number; w: number; h: number },
    kind: 'move' | 'resize',
  ) => {
    e.stopPropagation()
    onSelect(item.id)
    const pt = getNormPoint(e)
    containerRef.current?.setPointerCapture(e.pointerId)
    setDrag({
      kind,
      targetType,
      id: item.id,
      startX: pt.x,
      startY: pt.y,
      orig: { x: item.x, y: item.y, w: item.w, h: item.h },
    })
  }

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!drag) return
    const pt = getNormPoint(e)
    if (drag.kind === 'create') {
      setDrag({ ...drag, curX: pt.x, curY: pt.y })
      return
    }

    const dx = pt.x - drag.startX
    const dy = pt.y - drag.startY
    const updateRect = (orig: { x: number; y: number; w: number; h: number }) => {
      if (drag.kind === 'move') {
        const nx = Math.max(0, Math.min(1 - orig.w, orig.x + dx))
        const ny = Math.max(0, Math.min(1 - orig.h, orig.y + dy))
        return { ...orig, x: nx, y: ny }
      } else {
        const nw = Math.max(0.015, Math.min(1 - orig.x, orig.w + dx))
        const nh = Math.max(0.015, Math.min(1 - orig.y, orig.h + dy))
        return { ...orig, w: nw, h: nh }
      }
    }

    const nextRect = updateRect(drag.orig)
    if (drag.targetType === 'bubble') {
      onChangeBlocks(blocks.map((b) => (b.id === drag.id ? { ...b, ...nextRect } : b)))
    } else if (drag.targetType === 'id_block') {
      onChangeIdBlocks(idBlocks.map((b) => (b.id === drag.id ? { ...b, ...nextRect } : b)))
    } else if (drag.targetType === 'subjective') {
      onChangeSubjectiveRegions(subjectiveRegions.map((s) => (s.id === drag.id ? { ...s, ...nextRect } : s)))
    } else {
      onChangeNameRegions(nameRegions.map((r) => (r.id === drag.id ? { ...r, ...nextRect } : r)))
    }
  }

  const handlePointerUp = () => {
    if (!drag) return
    if (drag.kind === 'create') {
      const x = Math.min(drag.startX, drag.curX)
      const y = Math.min(drag.startY, drag.curY)
      const w = Math.abs(drag.curX - drag.startX)
      const h = Math.abs(drag.curY - drag.startY)
      if (w >= 0.015 && h >= 0.012) {
        const id = `${drag.mode}_${Date.now()}_${Math.floor(Math.random() * 1000)}`
        if (drag.mode === 'bubble') {
          const newBlock: BubbleBlock = {
            id,
            x,
            y,
            w,
            h,
            start_q: nextStartQ(),
            question_count: 4,
            option_count: 4,
            direction: 'horizontal',
            cell_padding: 0.14,
          }
          onChangeBlocks([...blocks, newBlock])
          onSelect(id)
        } else if (drag.mode === 'id_block') {
          const newIdBlock: IdBubbleBlock = {
            id,
            label: idBlocks.length === 0 ? '考号涂卡区' : `考号区${idBlocks.length + 1}`,
            x,
            y,
            w,
            h,
            digits: 4,
            direction: 'vertical',
            zero_first: true,
            cell_padding: 0.14,
          }
          onChangeIdBlocks([...idBlocks, newIdBlock])
          onSelect(id)
        } else if (drag.mode === 'subjective') {
          const qNo = nextSubjQ()
          const newSubj: SubjectiveRegion = {
            id,
            question_no: qNo,
            question_label: String(qNo),
            question_type: 'subjective',
            x,
            y,
            w,
            h,
            max_score: 4,
            answer: '',
            rubric: '',
          }
          onChangeSubjectiveRegions([...subjectiveRegions, newSubj])
          onSelect(id)
        } else {
          const newReg: NameRegion = {
            id,
            label: nameRegions.length === 0 ? '姓名/学号区' : `信息区${nameRegions.length + 1}`,
            x,
            y,
            w,
            h,
          }
          onChangeNameRegions([...nameRegions, newReg])
          onSelect(id)
        }
      }
    }
    setDrag(null)
  }

  const previewRect =
    drag?.kind === 'create'
      ? {
          left: `${Math.min(drag.startX, drag.curX) * 100}%`,
          top: `${Math.min(drag.startY, drag.curY) * 100}%`,
          width: `${Math.abs(drag.curX - drag.startX) * 100}%`,
          height: `${Math.abs(drag.curY - drag.startY) * 100}%`,
        }
      : null

  return (
    <div className="flex flex-col border border-slate-200 rounded-xl bg-white overflow-hidden">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 bg-slate-50 border-b border-slate-200">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setTool('bubble')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
              tool === 'bubble'
                ? 'bg-emerald-600 text-white shadow-sm'
                : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-100'
            }`}
          >
            <SquareDashed className="w-3.5 h-3.5" />
            涂卡题块
          </button>
          <button
            type="button"
            onClick={() => setTool('id_block')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
              tool === 'id_block'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-100'
            }`}
          >
            <Hash className="w-3.5 h-3.5" />
            考号涂卡区
          </button>
          <button
            type="button"
            onClick={() => setTool('name')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
              tool === 'name'
                ? 'bg-amber-500 text-white shadow-sm'
                : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-100'
            }`}
          >
            <UserSquare2 className="w-3.5 h-3.5" />
            姓名手写区
          </button>
          <button
            type="button"
            onClick={() => setTool('subjective')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
              tool === 'subjective'
                ? 'bg-purple-600 text-white shadow-sm'
                : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-100'
            }`}
          >
            <FileText className="w-3.5 h-3.5" />
            非选择题区
          </button>
          <button
            type="button"
            onClick={() => setTool('select')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${
              tool === 'select'
                ? 'bg-slate-800 text-white shadow-sm'
                : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-100'
            }`}
          >
            <MousePointer className="w-3.5 h-3.5" />
            选择微调
          </button>
        </div>

        <div className="flex items-center gap-1.5 text-sm text-slate-600">
          <button
            type="button"
            onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.15).toFixed(2)))}
            className="p-1.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-100"
            title="缩小"
          >
            <ZoomOut className="w-4 h-4" />
          </button>
          <span className="w-12 text-center font-mono text-xs">{Math.round(zoom * 100)}%</span>
          <button
            type="button"
            onClick={() => setZoom((z) => Math.min(2.2, +(z + 0.15).toFixed(2)))}
            className="p-1.5 rounded-lg bg-white border border-slate-200 hover:bg-slate-100"
            title="放大"
          >
            <ZoomIn className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Scrollable Stage */}
      <div className="overflow-auto bg-slate-200/70 p-4 max-h-[72vh]">
        <div
          ref={containerRef}
          onPointerDown={handleCanvasPointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerUp}
          style={{ width: `${zoom * 100}%`, minWidth: '520px' }}
          className={`relative mx-auto select-none shadow-md bg-white ${
            tool === 'select' ? 'cursor-default' : 'cursor-crosshair'
          }`}
        >
          <img src={imageUrl} alt="空白答题卡" className="w-full h-auto block pointer-events-none" draggable={false} />

          {/* Existing Bubble Blocks */}
          {blocks.map((block) => {
            const isSel = selectedId === block.id
            const rows = block.direction === 'horizontal' ? block.question_count : block.option_count
            const cols = block.direction === 'horizontal' ? block.option_count : block.question_count
            return (
              <div
                key={block.id}
                onPointerDown={(e) => handleBoxPointerDown(e, 'bubble', block, 'move')}
                style={{
                  left: `${block.x * 100}%`,
                  top: `${block.y * 100}%`,
                  width: `${block.w * 100}%`,
                  height: `${block.h * 100}%`,
                }}
                className={`absolute group border-2 cursor-move ${
                  isSel
                    ? 'border-emerald-600 bg-emerald-500/10 ring-2 ring-emerald-400/50 z-20'
                    : 'border-emerald-500/80 bg-emerald-400/5 hover:border-emerald-600 z-10'
                }`}
              >
                {/* Floating Header Tag */}
                <div className="absolute -top-5 left-0 px-1.5 py-0.5 rounded bg-emerald-600 text-white text-[10px] font-semibold whitespace-nowrap shadow-sm pointer-events-none">
                  第 {block.start_q}-{block.start_q + block.question_count - 1} 题
                </div>

                {/* Exact Sub-cell Preview Grid */}
                <div
                  className="w-full h-full grid pointer-events-none"
                  style={{
                    gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))`,
                    gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
                  }}
                >
                  {Array.from({ length: rows }).map((_, rIdx) =>
                    Array.from({ length: cols }).map((__, cIdx) => {
                      const qIdx = block.direction === 'horizontal' ? rIdx : cIdx
                      const oIdx = block.direction === 'horizontal' ? cIdx : rIdx
                      const qNo = block.start_q + qIdx
                      const letter = LETTERS[oIdx] || ''
                      const padPct = Math.round(block.cell_padding * 100)
                      return (
                        <div key={`${rIdx}-${cIdx}`} className="relative flex items-center justify-center">
                          <div
                            style={{
                              width: `${100 - padPct * 2}%`,
                              height: `${100 - padPct * 2}%`,
                            }}
                            className="border border-emerald-600/75 rounded-[2px] flex items-center justify-center bg-emerald-500/10"
                          >
                            {qIdx === 0 && (
                              <span className="text-[9px] font-bold text-emerald-900/80 leading-none">{letter}</span>
                            )}
                          </div>
                          {oIdx === 0 && (
                            <span
                              className={`absolute -left-5 text-[9px] font-bold px-1 rounded ${
                                qIdx === 0 || qIdx === block.question_count - 1
                                  ? 'bg-emerald-600 text-white shadow-xs'
                                  : 'bg-white/90 text-emerald-800'
                              }`}
                            >
                              {qNo}
                            </span>
                          )}
                        </div>
                      )
                    }),
                  )}
                </div>

                {/* Bottom-Right Resize Handle */}
                <div
                  onPointerDown={(e) => handleBoxPointerDown(e, 'bubble', block, 'resize')}
                  className="absolute -right-1.5 -bottom-1.5 w-3.5 h-3.5 rounded-sm bg-emerald-600 border-2 border-white cursor-nwse-resize shadow"
                  title="拖拽调整区块大小"
                />
              </div>
            )
          })}

          {/* Existing ID Bubble Blocks */}
          {idBlocks.map((ib) => {
            const isSel = selectedId === ib.id
            const rows = ib.direction === 'vertical' ? 10 : ib.digits
            const cols = ib.direction === 'vertical' ? ib.digits : 10
            const digitsStr = ib.zero_first ? '0123456789' : '1234567890'
            return (
              <div
                key={ib.id}
                onPointerDown={(e) => handleBoxPointerDown(e, 'id_block', ib, 'move')}
                style={{
                  left: `${ib.x * 100}%`,
                  top: `${ib.y * 100}%`,
                  width: `${ib.w * 100}%`,
                  height: `${ib.h * 100}%`,
                }}
                className={`absolute border-2 cursor-move ${
                  isSel
                    ? 'border-sky-600 bg-sky-500/15 ring-2 ring-sky-400/50 z-20'
                    : 'border-sky-500/80 bg-sky-400/10 hover:border-sky-600 z-10'
                }`}
              >
                <div className="absolute -top-5 left-0 px-1.5 py-0.5 rounded bg-sky-600 text-white text-[10px] font-semibold whitespace-nowrap shadow-sm pointer-events-none">
                  {ib.label} ({ib.digits}位)
                </div>
                <div
                  className="w-full h-full grid pointer-events-none"
                  style={{
                    gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))`,
                    gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
                  }}
                >
                  {Array.from({ length: rows }).map((_, rIdx) =>
                    Array.from({ length: cols }).map((__, cIdx) => {
                      const digitChar = ib.direction === 'vertical' ? digitsStr[rIdx] : digitsStr[cIdx]
                      const showLabel = ib.direction === 'vertical' ? cIdx === 0 : rIdx === 0
                      return (
                        <div key={`${rIdx}-${cIdx}`} className="flex items-center justify-center border border-sky-500/35">
                          {showLabel && <span className="text-[8px] font-bold text-sky-900/80">{digitChar}</span>}
                        </div>
                      )
                    }),
                  )}
                </div>
                <div
                  onPointerDown={(e) => handleBoxPointerDown(e, 'id_block', ib, 'resize')}
                  className="absolute -right-1.5 -bottom-1.5 w-3.5 h-3.5 rounded-sm bg-sky-600 border-2 border-white cursor-nwse-resize shadow"
                />
              </div>
            )
          })}

          {/* Existing Name Regions */}
          {nameRegions.map((reg) => {
            const isSel = selectedId === reg.id
            return (
              <div
                key={reg.id}
                onPointerDown={(e) => handleBoxPointerDown(e, 'name', reg, 'move')}
                style={{
                  left: `${reg.x * 100}%`,
                  top: `${reg.y * 100}%`,
                  width: `${reg.w * 100}%`,
                  height: `${reg.h * 100}%`,
                }}
                className={`absolute border-2 border-dashed cursor-move ${
                  isSel
                    ? 'border-amber-600 bg-amber-400/20 ring-2 ring-amber-400/50 z-20'
                    : 'border-amber-500 bg-amber-400/10 z-10'
                }`}
              >
                <div className="absolute -top-5 left-0 px-1.5 py-0.5 rounded bg-amber-500 text-white text-[10px] font-semibold whitespace-nowrap shadow-sm pointer-events-none">
                  {reg.label}
                </div>
                <div
                  onPointerDown={(e) => handleBoxPointerDown(e, 'name', reg, 'resize')}
                  className="absolute -right-1.5 -bottom-1.5 w-3.5 h-3.5 rounded-sm bg-amber-500 border-2 border-white cursor-nwse-resize shadow"
                />
              </div>
            )
          })}

          {/* Existing Subjective Regions */}
          {subjectiveRegions.map((sr) => {
            const isSel = selectedId === sr.id
            return (
              <div
                key={sr.id}
                onPointerDown={(e) => handleBoxPointerDown(e, 'subjective', sr, 'move')}
                style={{
                  left: `${sr.x * 100}%`,
                  top: `${sr.y * 100}%`,
                  width: `${sr.w * 100}%`,
                  height: `${sr.h * 100}%`,
                }}
                className={`absolute border-2 border-dashed cursor-move ${
                  isSel
                    ? 'border-purple-600 bg-purple-400/15 ring-2 ring-purple-400/50 z-20'
                    : 'border-purple-500 bg-purple-400/10 z-10'
                }`}
              >
                <div className="absolute -top-5 left-0 px-1.5 py-0.5 rounded bg-purple-600 text-white text-[10px] font-semibold whitespace-nowrap shadow-sm pointer-events-none">
                  Q{sr.question_label || sr.question_no} ({sr.max_score}分)
                </div>
                <div
                  onPointerDown={(e) => handleBoxPointerDown(e, 'subjective', sr, 'resize')}
                  className="absolute -right-1.5 -bottom-1.5 w-3.5 h-3.5 rounded-sm bg-purple-600 border-2 border-white cursor-nwse-resize shadow"
                />
              </div>
            )
          })}

          {/* Active Creation Preview */}
          {previewRect && (
            <div
              style={previewRect}
              className={`absolute border-2 pointer-events-none z-30 ${
                drag?.kind === 'create' && drag.mode === 'name'
                  ? 'border-amber-500 border-dashed bg-amber-400/20'
                  : drag?.kind === 'create' && drag.mode === 'id_block'
                    ? 'border-sky-600 bg-sky-400/20'
                    : drag?.kind === 'create' && drag.mode === 'subjective'
                      ? 'border-purple-600 border-dashed bg-purple-400/20'
                      : 'border-emerald-600 bg-emerald-400/20'
              }`}
            />
          )}
        </div>
      </div>
    </div>
  )
}
