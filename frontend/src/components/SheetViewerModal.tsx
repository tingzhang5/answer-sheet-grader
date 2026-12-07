import React, { useState } from 'react'
import { Sparkles, Trash2, X } from 'lucide-react'
import { api } from '../api'
import type { SubmissionItem } from '../types'

interface Props {
  submission: SubmissionItem
  roster: Array<{ id: number; student_no: string; name: string }>
  onClose: () => void
  onUpdated: (sub: SubmissionItem) => void
  onDeleted: (id: number) => void
}

export const SheetViewerModal: React.FC<Props> = ({
  submission,
  roster,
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
  const [aiMessage, setAiMessage] = useState('')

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
            <div className="flex items-center justify-between px-4 py-2 bg-white border-b border-slate-200 text-xs">
              <div className="flex items-center gap-1">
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
              </div>
              {aiMessage && <span className="text-purple-700 font-medium">{aiMessage}</span>}
            </div>
            <div className="flex-1 overflow-auto p-4 flex items-start justify-center">
              <img src={imgSrc} alt="答题卡批改图" className="max-w-full rounded-lg shadow" />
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
                {roster.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.student_no ? `${s.student_no} - ` : ''}
                    {s.name}
                  </option>
                ))}
              </select>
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
                  const opts = Object.keys(ans.option_scores).length > 0 ? Object.keys(ans.option_scores) : ['A', 'B', 'C', 'D']
                  return (
                    <div
                      key={ans.question_no}
                      className={`rounded-lg border p-2 text-xs transition ${
                        ans.needs_review
                          ? 'border-amber-300 bg-amber-50/70'
                          : ans.is_correct
                            ? 'border-emerald-200 bg-emerald-50/60'
                            : 'border-rose-200 bg-rose-50/60'
                      }`}
                    >
                      <div
                        onClick={() => setEditingQ(isEditing ? null : ans.question_no)}
                        className="flex items-center justify-between cursor-pointer"
                      >
                        <span className="font-semibold text-slate-800">Q{ans.question_no}</span>
                        <span className="font-mono font-bold">
                          {ans.selected || '空'}
                          <span className="text-slate-400 font-normal ml-1">/ {ans.standard_answer}</span>
                        </span>
                      </div>
                      {isEditing && (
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
