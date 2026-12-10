import React, { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, CheckCircle2, Sparkles, UserCheck } from 'lucide-react'
import { api } from '../api'
import type { AnswerResultItem, SubmissionItem } from '../types'

interface Props {
  submissions: SubmissionItem[]
  roster: Array<{ id: number; student_no: string; name: string }>
  onUpdated: (sub: SubmissionItem) => void
  onOpenSheet: (sub: SubmissionItem) => void
}

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  faint: { label: '涂抹偏浅', cls: 'bg-amber-100 text-amber-800 border-amber-200' },
  multi: { label: '疑似多涂', cls: 'bg-rose-100 text-rose-800 border-rose-200' },
  ambiguous: { label: '擦除不清', cls: 'bg-orange-100 text-orange-800 border-orange-200' },
  ai_conflict: { label: 'AI/算法分歧', cls: 'bg-purple-100 text-purple-800 border-purple-200' },
  blank: { label: '未涂/漏涂', cls: 'bg-slate-100 text-slate-700 border-slate-200' },
}

export const ReviewQueue: React.FC<Props> = ({ submissions, roster, onUpdated, onOpenSheet }) => {
  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [manualSelectMap, setManualSelectMap] = useState<Record<number, string>>({})
  const [scoreDraftMap, setScoreDraftMap] = useState<Record<string, string>>({})
  const [focusedTask, setFocusedTask] = useState<{ subId: number; qNo: number } | null>(null)

  const nameReviewSubs = useMemo(
    () => submissions.filter((s) => s.name_needs_review || s.student_id === null),
    [submissions],
  )

  const bubbleReviewTasks = useMemo(() => {
    const tasks: Array<{ sub: SubmissionItem; item: AnswerResultItem }> = []
    for (const sub of submissions) {
      for (const item of sub.answers) {
        if (item.needs_review) {
          tasks.push({ sub, item })
        }
      }
    }
    return tasks
  }, [submissions])

  useEffect(() => {
    if (bubbleReviewTasks.length === 0) {
      setFocusedTask(null)
      return
    }
    if (!focusedTask || !bubbleReviewTasks.some((t) => t.sub.id === focusedTask.subId && t.item.question_no === focusedTask.qNo)) {
      setFocusedTask({ subId: bubbleReviewTasks[0].sub.id, qNo: bubbleReviewTasks[0].item.question_no })
    }
  }, [bubbleReviewTasks, focusedTask])

  const assignStudent = async (subId: number, studentId: number) => {
    setBusyKey(`name-${subId}`)
    try {
      const updated = await api.overrideSubmission(subId, { student_id: studentId, confirm_name: true })
      onUpdated(updated)
    } finally {
      setBusyKey(null)
    }
  }

  const fixQuestion = async (subId: number, qNo: number, choice: string) => {
    setBusyKey(`q-${subId}-${qNo}`)
    try {
      const updated = await api.overrideSubmission(subId, { answers: { [qNo]: choice } })
      onUpdated(updated)
    } finally {
      setBusyKey(null)
    }
  }

  const fixSubjectiveScore = async (subId: number, qNo: number, scoreVal: number) => {
    setBusyKey(`q-${subId}-${qNo}`)
    try {
      const updated = await api.overrideSubmission(subId, { score_overrides: { [qNo]: scoreVal } })
      onUpdated(updated)
    } finally {
      setBusyKey(null)
    }
  }

  const confirmAllBlanks = async () => {
    const blankSubs = new Set<number>()
    const perSubOverrides: Record<number, Record<number, string>> = {}
    for (const { sub, item } of bubbleReviewTasks) {
      if (item.status === 'blank') {
        blankSubs.add(sub.id)
        perSubOverrides[sub.id] = perSubOverrides[sub.id] || {}
        perSubOverrides[sub.id][item.question_no] = ''
      }
    }
    setBusyKey('confirm-all-blanks')
    try {
      for (const sid of blankSubs) {
        const updated = await api.overrideSubmission(sid, { answers: perSubOverrides[sid] })
        onUpdated(updated)
      }
    } finally {
      setBusyKey(null)
    }
  }

  // Keyboard shortcuts A/B/C/D/X for currently focused choice anomaly card
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (!focusedTask) return
      const tag = (e.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return
      const activeItem = bubbleReviewTasks.find(
        (t) => t.sub.id === focusedTask.subId && t.item.question_no === focusedTask.qNo,
      )
      if (activeItem && activeItem.item.question_type && activeItem.item.question_type !== 'choice') return
      const key = e.key.toUpperCase()
      if (['A', 'B', 'C', 'D'].includes(key)) {
        e.preventDefault()
        fixQuestion(focusedTask.subId, focusedTask.qNo, key)
      } else if (key === 'X') {
        e.preventDefault()
        fixQuestion(focusedTask.subId, focusedTask.qNo, '')
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  })

  if (nameReviewSubs.length === 0 && bubbleReviewTasks.length === 0) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200 p-12 text-center">
        <CheckCircle2 className="w-12 h-12 text-emerald-500 mx-auto mb-3" />
        <h3 className="text-lg font-semibold text-slate-900 mb-1">全部待复核项已处理完成！</h3>
        <p className="text-sm text-slate-500">所有试卷姓名归属与涂卡识别均已确认，可以直接查看学情分析或导出成绩与批改卷。</p>
      </div>
    )
  }

  const blankCount = bubbleReviewTasks.filter((t) => t.item.status === 'blank').length

  return (
    <div className="space-y-8">
      {/* Section 1: Name Review */}
      {nameReviewSubs.length > 0 && (
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
              <UserCheck className="w-5 h-5 text-amber-500" />
              姓名 / 学号待确认（{nameReviewSubs.length} 份）
            </h3>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {nameReviewSubs.map((sub) => {
              const selectedManual = manualSelectMap[sub.id] || (sub.student_id ? String(sub.student_id) : '')
              return (
                <div key={sub.id} className="bg-white border border-amber-200 rounded-xl p-4 shadow-xs space-y-3">
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>试卷 #{sub.id} · 当前识别：{sub.ocr_raw_text || '未识出文字'}</span>
                    <button onClick={() => onOpenSheet(sub)} className="text-emerald-600 hover:underline font-medium">
                      查看整卷
                    </button>
                  </div>

                  {sub.name_crop_url ? (
                    <div className="bg-slate-50 border border-slate-200 rounded-lg p-2 flex items-center justify-center">
                      <img src={sub.name_crop_url} alt="手写姓名裁切" className="max-h-28 object-contain" />
                    </div>
                  ) : (
                    <div className="text-xs text-slate-400 bg-slate-50 p-3 rounded-lg">未配置姓名裁剪区域</div>
                  )}

                  {sub.name_candidates.length > 0 && (
                    <div>
                      <div className="text-xs text-slate-500 mb-1.5">推荐匹配学生（点击直接归属）：</div>
                      <div className="flex flex-wrap gap-2">
                        {sub.name_candidates.map((cand) => (
                          <button
                            key={cand.student_id}
                            disabled={busyKey === `name-${sub.id}`}
                            onClick={() => assignStudent(sub.id, cand.student_id)}
                            className="px-3 py-1.5 rounded-lg border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-900 text-xs font-medium transition"
                          >
                            {cand.student_no ? `${cand.student_no} ` : ''}
                            {cand.name}
                            <span className="ml-1.5 text-emerald-600">({Math.round(cand.confidence * 100)}%)</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="flex items-center gap-2 pt-1">
                    <select
                      value={selectedManual}
                      onChange={(e) => setManualSelectMap((m) => ({ ...m, [sub.id]: e.target.value }))}
                      className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm bg-white"
                    >
                      <option value="">-- 从班级花名册手动选择 --</option>
                      {roster.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.student_no ? `${s.student_no} - ` : ''}
                          {s.name}
                        </option>
                      ))}
                    </select>
                    <button
                      disabled={!selectedManual || busyKey === `name-${sub.id}`}
                      onClick={() => assignStudent(sub.id, Number(selectedManual))}
                      className="px-3.5 py-1.5 rounded-lg bg-slate-900 text-white text-sm font-medium disabled:opacity-40 hover:bg-slate-800"
                    >
                      确认归属
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        </section>
      )}

      {/* Section 2: Bubble Anomalies */}
      {bubbleReviewTasks.length > 0 && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-semibold text-slate-900 flex items-center gap-2">
                <AlertTriangle className="w-5 h-5 text-rose-500" />
                涂卡异常待确认（{bubbleReviewTasks.length} 题）
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">
                提示：点击任意卡片聚焦后，可直接按键盘 <kbd className="px-1.5 py-0.5 bg-slate-200 rounded">A</kbd> /{' '}
                <kbd className="px-1.5 py-0.5 bg-slate-200 rounded">B</kbd> /{' '}
                <kbd className="px-1.5 py-0.5 bg-slate-200 rounded">C</kbd> /{' '}
                <kbd className="px-1.5 py-0.5 bg-slate-200 rounded">D</kbd> 或{' '}
                <kbd className="px-1.5 py-0.5 bg-slate-200 rounded">X</kbd>(未涂) 极速批复
              </p>
            </div>

            {blankCount > 0 && (
              <button
                onClick={confirmAllBlanks}
                disabled={busyKey === 'confirm-all-blanks'}
                className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-medium border border-slate-200"
              >
                一键确认所有 {blankCount} 道“未涂/漏涂”项为空
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {bubbleReviewTasks.map(({ sub, item }) => {
              const badge = STATUS_BADGE[item.status] || { label: item.status, cls: 'bg-slate-100 text-slate-700' }
              const isFocused = focusedTask?.subId === sub.id && focusedTask?.qNo === item.question_no
              const options = Object.keys(item.option_scores).length > 0 ? Object.keys(item.option_scores) : ['A', 'B', 'C', 'D']
              return (
                <div
                  key={`${sub.id}-${item.question_no}`}
                  onClick={() => setFocusedTask({ subId: sub.id, qNo: item.question_no })}
                  className={`bg-white rounded-xl p-4 border transition cursor-pointer space-y-3 ${
                    isFocused ? 'border-emerald-500 ring-2 ring-emerald-200 shadow-sm' : 'border-slate-200 shadow-xs'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-slate-900">
                        {sub.student_name || `试卷 #${sub.id}`}
                      </span>
                      <span className="text-xs px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">
                        第 {item.question_no} 题
                      </span>
                      <span className={`text-xs px-2 py-0.5 rounded border font-medium ${badge.cls}`}>
                        {badge.label}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        onOpenSheet(sub)
                      }}
                      className="text-xs text-emerald-600 hover:underline"
                    >
                      整卷
                    </button>
                  </div>

                  {/* Cropped Question Row */}
                  <div className="bg-slate-50 border border-slate-200 rounded-lg p-2 flex items-center justify-center min-h-[72px]">
                    <img
                      src={`/api/submissions/${sub.id}/crop/${item.question_no}?v=${encodeURIComponent(sub.updated_at)}`}
                      alt={`第${item.question_no}题局部`}
                      className="max-h-24 object-contain"
                    />
                  </div>

                  {/* Signal Details */}
                  <div className="space-y-1 text-xs text-slate-600">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-3">
                        <span>
                          {item.verified_by === 'ai_homework' ? 'AI 识别' : '算法初判'}：
                          <strong>{item.selected || '未作答'}</strong>
                        </span>
                        {item.ai_choice !== '' && item.verified_by !== 'ai_homework' && (
                          <span className="inline-flex items-center gap-1 text-purple-700 font-medium">
                            <Sparkles className="w-3.5 h-3.5" />
                            AI 判读：{item.ai_choice === 'MULTI' ? '多涂' : item.ai_choice || '未涂'}
                          </span>
                        )}
                        <span>标准答案：{item.standard_answer || '-'}</span>
                      </div>
                      {item.question_type && item.question_type !== 'choice' && (
                        <span className="font-semibold text-rose-600">
                          得分 {item.earned_score} / {item.max_score}
                        </span>
                      )}
                    </div>
                    {item.ai_comment && (
                      <div className="text-[11px] text-purple-700 bg-purple-50 border border-purple-100 rounded px-2 py-1">
                        {item.ai_comment}
                      </div>
                    )}
                  </div>

                  {/* Option Fill Bars */}
                  {Object.keys(item.option_scores).length > 0 && (
                    <div className="grid grid-cols-4 gap-1.5 text-[11px]">
                      {options.map((opt) => {
                        const pct = Math.round((item.option_scores[opt] || 0) * 100)
                        return (
                          <div key={opt} className="bg-slate-50 rounded px-2 py-1 border border-slate-100">
                            <div className="flex justify-between text-slate-600 mb-0.5">
                              <span className="font-semibold">{opt}</span>
                              <span>{pct}%</span>
                            </div>
                            <div className="h-1 bg-slate-200 rounded-full overflow-hidden">
                              <div className="h-full bg-emerald-500" style={{ width: `${Math.min(100, pct)}%` }} />
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  )}

                  {/* Quick Decision Buttons */}
                  {item.question_type && item.question_type !== 'choice' ? (
                    <div className="flex flex-wrap items-center gap-1.5 pt-1" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        disabled={busyKey === `q-${sub.id}-${item.question_no}`}
                        onClick={() => fixSubjectiveScore(sub.id, item.question_no, item.max_score)}
                        className="px-2.5 py-1 rounded-lg text-xs font-semibold bg-emerald-600 text-white hover:bg-emerald-700"
                      >
                        满分 ({item.max_score})
                      </button>
                      <button
                        type="button"
                        disabled={busyKey === `q-${sub.id}-${item.question_no}`}
                        onClick={() => fixSubjectiveScore(sub.id, item.question_no, Number((item.max_score * 0.5).toFixed(1)))}
                        className="px-2.5 py-1 rounded-lg text-xs font-semibold bg-amber-100 text-amber-900 border border-amber-200 hover:bg-amber-200"
                      >
                        半分
                      </button>
                      <button
                        type="button"
                        disabled={busyKey === `q-${sub.id}-${item.question_no}`}
                        onClick={() => fixSubjectiveScore(sub.id, item.question_no, 0)}
                        className="px-2.5 py-1 rounded-lg text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100"
                      >
                        0分
                      </button>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max={item.max_score}
                        value={scoreDraftMap[`${sub.id}-${item.question_no}`] ?? String(item.earned_score)}
                        onChange={(e) =>
                          setScoreDraftMap((m) => ({ ...m, [`${sub.id}-${item.question_no}`]: e.target.value }))
                        }
                        className="w-16 rounded-lg border border-slate-300 px-2 py-1 text-xs text-center"
                      />
                      <button
                        type="button"
                        disabled={busyKey === `q-${sub.id}-${item.question_no}`}
                        onClick={() =>
                          fixSubjectiveScore(
                            sub.id,
                            item.question_no,
                            Number(scoreDraftMap[`${sub.id}-${item.question_no}`] ?? item.earned_score) || 0,
                          )
                        }
                        className="px-3 py-1 rounded-lg text-xs font-medium bg-slate-900 text-white hover:bg-slate-800"
                      >
                        确认分值
                      </button>
                    </div>
                  ) : (
                    <div className="flex flex-wrap items-center gap-1.5 pt-1">
                      {options.map((opt) => (
                        <button
                          key={opt}
                          type="button"
                          disabled={busyKey === `q-${sub.id}-${item.question_no}`}
                          onClick={(e) => {
                            e.stopPropagation()
                            fixQuestion(sub.id, item.question_no, opt)
                          }}
                          className={`flex-1 min-w-[44px] py-1.5 rounded-lg text-sm font-semibold border transition ${
                            item.selected === opt
                              ? 'bg-emerald-600 text-white border-emerald-600'
                              : 'bg-white text-slate-800 border-slate-300 hover:bg-emerald-50 hover:border-emerald-400'
                          }`}
                        >
                          {opt}
                        </button>
                      ))}
                      <button
                        type="button"
                        disabled={busyKey === `q-${sub.id}-${item.question_no}`}
                        onClick={(e) => {
                          e.stopPropagation()
                          fixQuestion(sub.id, item.question_no, '')
                        }}
                        className="px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-300 bg-slate-50 hover:bg-slate-200 text-slate-700"
                      >
                        标空 (X)
                      </button>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </section>
      )}
    </div>
  )
}
