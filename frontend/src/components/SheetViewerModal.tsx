import React, { useMemo, useRef, useState } from 'react'
import { Check, Move, Sparkles, Trash2, X } from 'lucide-react'
import { api } from '../api'
import type { SubmissionItem } from '../types'
import {
  getDuplicateNameMap,
  getStudentSubmissionMap,
  getSubmissionDuplicateInfo,
} from '../utils/rosterWarnings'

interface Props {
  submission: SubmissionItem
  roster: Array<{ id: number; student_no: string; name: string }>
  submissions?: SubmissionItem[]
  onClose: () => void
  onUpdated: (sub: SubmissionItem) => void
  onDeleted: (id: number) => void
}

type BoxDragState = {
  qNo: number
  kind: 'move' | 'resize'
  startX: number
  startY: number
  orig: [number, number, number, number]
}

export const SheetViewerModal: React.FC<Props> = ({
  submission,
  roster,
  submissions = [],
  onClose,
  onUpdated,
  onDeleted,
}) => {
  const [imgMode, setImgMode] = useState<'annotated' | 'aligned'>('annotated')
  const [selectedStudentId, setSelectedStudentId] = useState<string>(
    submission.student_id ? String(submission.student_id) : '',
  )
  const [busy, setBusy] = useState(false)
  const [editingQ, setEditingQ] = useState<number | null>(null)
  const [scoreDraft, setScoreDraft] = useState<string>('')
  const [aiMessage, setAiMessage] = useState('')
  const [editingBoxes, setEditingBoxes] = useState(false)
  const [boxDraft, setBoxDraft] = useState<Record<number, [number, number, number, number]>>({})
  const [boxDrag, setBoxDrag] = useState<BoxDragState | null>(null)
  const stageRef = useRef<HTMLDivElement | null>(null)

  const dupNameMap = useMemo(() => getDuplicateNameMap(roster), [roster])
  const subMap = useMemo(() => getStudentSubmissionMap(submissions), [submissions])
  const dupInfo = useMemo(
    () => getSubmissionDuplicateInfo(submission, roster, submissions, dupNameMap, subMap),
    [submission, roster, submissions, dupNameMap, subMap],
  )

  const hasHomeworkBoxes =
    submission.alignment_status === 'ai_direct' ||
    submission.answers.some((a) => Array.isArray(a.bbox) && a.bbox.length === 4)

  const startEditingBoxes = () => {
    const initial: Record<number, [number, number, number, number]> = {}
    for (const a of submission.answers) {
      if (Array.isArray(a.bbox) && a.bbox.length === 4) {
        initial[a.question_no] = [a.bbox[0], a.bbox[1], a.bbox[2], a.bbox[3]]
      }
    }
    setBoxDraft(initial)
    setEditingBoxes(true)
  }

  const getNormPt = (e: React.PointerEvent<HTMLElement>) => {
    const el = stageRef.current
    if (!el) return { x: 0, y: 0 }
    const rect = el.getBoundingClientRect()
    return {
      x: Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
      y: Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
    }
  }

  const onBoxPointerDown = (
    e: React.PointerEvent<HTMLDivElement>,
    qNo: number,
    kind: 'move' | 'resize',
  ) => {
    e.stopPropagation()
    const orig = boxDraft[qNo]
    if (!orig) return
    const pt = getNormPt(e)
    stageRef.current?.setPointerCapture(e.pointerId)
    setBoxDrag({ qNo, kind, startX: pt.x, startY: pt.y, orig })
  }

  const onStagePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!boxDrag) return
    const pt = getNormPt(e)
    const dx = pt.x - boxDrag.startX
    const dy = pt.y - boxDrag.startY
    const [ox, oy, ow, oh] = boxDrag.orig
    let next: [number, number, number, number]
    if (boxDrag.kind === 'move') {
      const nx = Math.max(0, Math.min(1 - ow, ox + dx))
      const ny = Math.max(0, Math.min(1 - oh, oy + dy))
      next = [nx, ny, ow, oh]
    } else {
      const nw = Math.max(0.015, Math.min(1 - ox, ow + dx))
      const nh = Math.max(0.015, Math.min(1 - oy, oh + dy))
      next = [ox, oy, nw, nh]
    }
    setBoxDraft((prev) => ({ ...prev, [boxDrag.qNo]: next }))
  }

  const onStagePointerUp = () => {
    setBoxDrag(null)
  }

  const handleSaveBoxes = async () => {
    setBusy(true)
    try {
      const updated = await api.overrideSubmission(submission.id, { bbox_overrides: boxDraft })
      onUpdated(updated)
      setEditingBoxes(false)
      setImgMode('annotated')
      setAiMessage('已更新红绿框位置')
    } finally {
      setBusy(false)
    }
  }

  const handleAssignStudent = async (sid: string) => {
    setSelectedStudentId(sid)
    setBusy(true)
    try {
      const updated = await api.overrideSubmission(submission.id, {
        student_id: sid ? Number(sid) : null,
        confirm_name: true,
      })
      onUpdated(updated)
    } finally {
      setBusy(false)
    }
  }

  const handleOverrideAnswer = async (qNo: number, val: string) => {
    setBusy(true)
    try {
      const updated = await api.overrideSubmission(submission.id, { answers: { [qNo]: val } })
      onUpdated(updated)
      setEditingQ(null)
    } finally {
      setBusy(false)
    }
  }

  const handleOverrideScore = async (qNo: number, sc: number) => {
    setBusy(true)
    try {
      const updated = await api.overrideSubmission(submission.id, { score_overrides: { [qNo]: sc } })
      onUpdated(updated)
      setEditingQ(null)
    } finally {
      setBusy(false)
    }
  }

  const handleAiReverify = async () => {
    setBusy(true)
    setAiMessage('')
    try {
      const updated = await api.reverifySingleAi(submission.id, 'full_cross_check')
      onUpdated(updated)
      setAiMessage('AI 全卷校验完成')
    } catch (err: any) {
      setAiMessage(err.message || 'AI 校验失败')
    } finally {
      setBusy(false)
    }
  }

  const handleDelete = async () => {
    if (!window.confirm('确定删除这张已上传的答题卡记录吗？')) return
    await api.deleteSubmission(submission.id)
    onDeleted(submission.id)
    onClose()
  }

  const imgSrc =
    imgMode === 'annotated'
      ? `${submission.annotated_image_url}?v=${encodeURIComponent(submission.updated_at)}`
      : `${submission.aligned_image_url}?v=${encodeURIComponent(submission.updated_at)}`

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-6xl w-full max-h-[92vh] flex flex-col shadow-2xl border border-slate-200 overflow-hidden">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 border-b border-slate-200 bg-slate-50">
          <div className="flex items-center gap-3">
            <h3 className="font-semibold text-slate-900 text-base">
              {submission.student_name || `试卷 #${submission.id}`}
            </h3>
            <span className="px-2.5 py-0.5 rounded-full text-sm font-bold bg-rose-50 text-rose-700 border border-rose-200">
              {submission.score} / {submission.max_score} 分
            </span>
            <span className="text-xs text-slate-500">
              对 {submission.correct_count}/{submission.total_questions} 题
            </span>
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={handleAiReverify}
              disabled={busy}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-50 hover:bg-purple-100 text-purple-700 border border-purple-200 text-xs font-medium"
            >
              <Sparkles className="w-3.5 h-3.5" />
              触发 AI 校验此卷
            </button>
            <button
              onClick={handleDelete}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-rose-600 hover:bg-rose-50 text-xs font-medium"
            >
              <Trash2 className="w-4 h-4" />
              删除
            </button>
            <button onClick={onClose} className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-200">
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-hidden grid grid-cols-1 lg:grid-cols-12">
          {/* Left Image Area */}
          <div className="lg:col-span-8 bg-slate-100 flex flex-col overflow-hidden border-r border-slate-200">
            <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 bg-white border-b border-slate-200 text-xs">
              <div className="flex items-center gap-1">
                {!editingBoxes ? (
                  <>
                    <button
                      onClick={() => setImgMode('annotated')}
                      className={`px-3 py-1 rounded-md font-medium ${
                        imgMode === 'annotated' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      红绿批改标记图
                    </button>
                    <button
                      onClick={() => setImgMode('aligned')}
                      className={`px-3 py-1 rounded-md font-medium ${
                        imgMode === 'aligned' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      纠偏后原图
                    </button>
                    {hasHomeworkBoxes && (
                      <button
                        type="button"
                        onClick={startEditingBoxes}
                        className="ml-2 inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-100 font-medium"
                      >
                        <Move className="w-3.5 h-3.5" />
                        微调红绿框
                      </button>
                    )}
                  </>
                ) : (
                  <div className="flex items-center gap-2">
                    <span className="text-emerald-800 font-semibold">拖动方框可移动位置，拖动右下角圆点可缩放大小</span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={handleSaveBoxes}
                      className="inline-flex items-center gap-1 px-3 py-1 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white font-medium"
                    >
                      <Check className="w-3.5 h-3.5" />
                      保存框位
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setEditingBoxes(false)}
                      className="px-2.5 py-1 rounded-md bg-slate-100 hover:bg-slate-200 text-slate-700"
                    >
                      取消
                    </button>
                  </div>
                )}
              </div>
              {aiMessage && <span className="text-purple-700 font-medium">{aiMessage}</span>}
            </div>
            <div className="flex-1 overflow-auto p-4 flex items-start justify-center">
              {editingBoxes ? (
                <div
                  ref={stageRef}
                  onPointerMove={onStagePointerMove}
                  onPointerUp={onStagePointerUp}
                  className="relative inline-block select-none max-w-full"
                >
                  <img
                    src={`${submission.aligned_image_url || submission.raw_image_url}?v=${encodeURIComponent(submission.updated_at)}`}
                    alt="微调红绿框底图"
                    className="max-w-full rounded-lg shadow block pointer-events-none"
                    draggable={false}
                  />
                  {submission.answers.map((ans) => {
                    const box = boxDraft[ans.question_no]
                    if (!box) return null
                    const [bx, by, bw, bh] = box
                    const colorCls = ans.needs_review
                      ? 'border-amber-500 bg-amber-500/15 text-amber-800'
                      : ans.is_correct
                        ? 'border-emerald-600 bg-emerald-500/15 text-emerald-800'
                        : 'border-rose-600 bg-rose-500/15 text-rose-800'
                    const badgeCls = ans.needs_review
                      ? 'bg-amber-500'
                      : ans.is_correct
                        ? 'bg-emerald-600'
                        : 'bg-rose-600'
                    return (
                      <div
                        key={ans.question_no}
                        onPointerDown={(e) => onBoxPointerDown(e, ans.question_no, 'move')}
                        style={{
                          left: `${bx * 100}%`,
                          top: `${by * 100}%`,
                          width: `${bw * 100}%`,
                          height: `${bh * 100}%`,
                        }}
                        className={`absolute border-2 rounded-md cursor-move z-20 ${colorCls}`}
                      >
                        <span
                          className={`absolute -top-5 left-0 px-1.5 py-0.5 rounded text-[10px] font-bold text-white whitespace-nowrap pointer-events-none shadow-xs ${badgeCls}`}
                        >
                          Q{ans.question_label || ans.question_no}
                        </span>
                        <div
                          onPointerDown={(e) => onBoxPointerDown(e, ans.question_no, 'resize')}
                          className={`absolute -right-1.5 -bottom-1.5 w-3.5 h-3.5 rounded-full border-2 border-white cursor-nwse-resize shadow ${badgeCls}`}
                          title="拖拽调整框大小"
                        />
                      </div>
                    )
                  })}
                </div>
              ) : (
                <img src={imgSrc} alt="答题卡批改图" className="max-w-full rounded-lg shadow" />
              )}
            </div>
          </div>

          {/* Right Inspector Area */}
          <div className="lg:col-span-4 overflow-y-auto p-4 space-y-4 bg-white">
            {/* Student Assign */}
            <div className="space-y-2 pb-3 border-b border-slate-100">
              <label className="text-xs font-semibold text-slate-500 uppercase">归属学生</label>
              {submission.name_crop_url && (
                <div className="p-2 bg-slate-50 border border-slate-200 rounded-lg flex justify-center">
                  <img src={submission.name_crop_url} alt="手写区" className="max-h-20 object-contain" />
                </div>
              )}
              <select
                value={selectedStudentId}
                disabled={busy}
                onChange={(e) => handleAssignStudent(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                <option value="">-- 未匹配学生 --</option>
                {roster.map((s) => {
                  const isDup = dupNameMap.has((s.name || '').trim())
                  const isAssigned = dupInfo.otherAssignedIds.has(s.id)
                  const tags = [isDup ? '重名' : '', isAssigned ? '已交' : ''].filter(Boolean).join('/')
                  return (
                    <option key={s.id} value={s.id}>
                      {s.student_no ? `${s.student_no} - ` : ''}
                      {s.name}
                      {tags ? ` (${tags})` : ''}
                    </option>
                  )
                })}
              </select>
              {dupInfo.isDupName && (
                <div className="text-xs bg-amber-50 border border-amber-200 text-amber-900 rounded-lg px-2.5 py-1.5">
                  ⚠️ 同班重名（{dupInfo.sameNamePeers[0]?.name} 共 {dupInfo.sameNamePeers.length} 人）：请核对学号归属
                </div>
              )}
              {dupInfo.isDupSubmission && (
                <div className="text-xs bg-rose-50 border border-rose-200 text-rose-800 rounded-lg px-2.5 py-1.5">
                  ⚠️ 重复交卷提醒：该生本场已有 {dupInfo.dupSubIds.length} 份记录（
                  {dupInfo.dupSubIds.map((id) => `#${id}`).join('、')}）
                </div>
              )}
            </div>

            {submission.warning_message && (
              <div className="text-xs bg-amber-50 border border-amber-200 text-amber-800 rounded-lg p-2.5">
                {submission.warning_message}
              </div>
            )}

            {/* Answers List */}
            <div>
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-semibold text-slate-500">各题作答（点击题号可手动改判）</span>
              </div>
              <div className="grid grid-cols-2 gap-2">
                {submission.answers.map((ans) => {
                  const isEditing = editingQ === ans.question_no
                  const isSubjective = Boolean(ans.question_type && ans.question_type !== 'choice')
                  const opts = Object.keys(ans.option_scores).length > 0 ? Object.keys(ans.option_scores) : ['A', 'B', 'C', 'D']
                  return (
                    <div
                      key={ans.question_no}
                      className={`rounded-lg border p-2 text-xs transition ${isSubjective ? 'col-span-2' : ''} ${
                        ans.needs_review
                          ? 'border-amber-300 bg-amber-50/70'
                          : ans.is_correct
                            ? 'border-emerald-200 bg-emerald-50/60'
                            : ans.earned_score > 0
                              ? 'border-amber-200 bg-amber-50/50'
                              : 'border-rose-200 bg-rose-50/60'
                      }`}
                    >
                      <div
                        onClick={() => {
                          if (isEditing) {
                            setEditingQ(null)
                          } else {
                            setEditingQ(ans.question_no)
                            setScoreDraft(String(ans.earned_score))
                          }
                        }}
                        className="flex items-center justify-between cursor-pointer gap-2"
                      >
                        <span className="font-semibold text-slate-800">
                          Q{ans.question_label || ans.question_no}
                          {isSubjective && (
                            <span className="ml-1 text-[10px] font-normal text-slate-500">
                              ({ans.earned_score}/{ans.max_score}分)
                            </span>
                          )}
                        </span>
                        <span className="font-mono font-bold truncate max-w-[160px]">
                          {ans.selected || '空'}
                          {!isSubjective && <span className="text-slate-400 font-normal ml-1">/ {ans.standard_answer}</span>}
                        </span>
                      </div>
                      {ans.ai_comment && (
                        <div className="text-[11px] text-purple-700 mt-1 leading-snug">{ans.ai_comment}</div>
                      )}
                      {editingBoxes && !boxDraft[ans.question_no] && (
                        <button
                          type="button"
                          onClick={() =>
                            setBoxDraft((prev) => ({
                              ...prev,
                              [ans.question_no]: [0.35, Math.min(0.88, 0.15 + ans.question_no * 0.06), 0.08, 0.045],
                            }))
                          }
                          className="mt-1.5 text-[11px] px-2 py-0.5 rounded bg-emerald-50 border border-emerald-200 text-emerald-700 hover:bg-emerald-100"
                        >
                          + 添加此题红绿框
                        </button>
                      )}
                      {isEditing && isSubjective && (
                        <div className="flex flex-wrap items-center gap-1.5 mt-2 pt-2 border-t border-slate-200/70">
                          <button
                            disabled={busy}
                            onClick={() => handleOverrideScore(ans.question_no, ans.max_score)}
                            className="px-2 py-0.5 rounded bg-emerald-600 text-white font-semibold"
                          >
                            满分 ({ans.max_score})
                          </button>
                          <button
                            disabled={busy}
                            onClick={() => handleOverrideScore(ans.question_no, Number((ans.max_score * 0.5).toFixed(1)))}
                            className="px-2 py-0.5 rounded bg-amber-100 border border-amber-300 text-amber-900 font-semibold"
                          >
                            半分
                          </button>
                          <button
                            disabled={busy}
                            onClick={() => handleOverrideScore(ans.question_no, 0)}
                            className="px-2 py-0.5 rounded bg-white border border-slate-300 text-rose-700 font-semibold"
                          >
                            0分
                          </button>
                          <input
                            type="number"
                            step="0.5"
                            min="0"
                            max={ans.max_score}
                            value={scoreDraft}
                            onChange={(e) => setScoreDraft(e.target.value)}
                            className="w-14 rounded border border-slate-300 px-1.5 py-0.5 text-center bg-white"
                          />
                          <button
                            disabled={busy}
                            onClick={() => handleOverrideScore(ans.question_no, Number(scoreDraft) || 0)}
                            className="px-2 py-0.5 rounded bg-slate-900 text-white font-semibold"
                          >
                            保存
                          </button>
                        </div>
                      )}
                      {isEditing && !isSubjective && (
                        <div className="flex flex-wrap gap-1 mt-2 pt-2 border-t border-slate-200/70">
                          {opts.map((opt) => (
                            <button
                              key={opt}
                              disabled={busy}
                              onClick={() => handleOverrideAnswer(ans.question_no, opt)}
                              className={`px-2 py-0.5 rounded font-semibold ${
                                ans.selected === opt
                                  ? 'bg-slate-900 text-white'
                                  : 'bg-white border border-slate-300 hover:bg-slate-100'
                              }`}
                            >
                              {opt}
                            </button>
                          ))}
                          <button
                            disabled={busy}
                            onClick={() => handleOverrideAnswer(ans.question_no, '')}
                            className="px-2 py-0.5 rounded bg-white border border-slate-300 hover:bg-slate-100"
                          >
                            空
                          </button>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
