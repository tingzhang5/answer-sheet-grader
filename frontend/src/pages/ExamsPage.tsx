import React, { useEffect, useMemo, useState } from 'react'
import { ArrowLeft, Check, Copy, FileUp, Plus, Save, Trash2 } from 'lucide-react'
import { api } from '../api'
import { TemplateCanvas } from '../components/TemplateCanvas'
import type { AnswerKeyItem, BubbleBlock, ExamItem, NameRegion } from '../types'

interface Props {
  examIdParam?: number
  navigate: (path: string) => void
}

const LETTERS = 'ABCDEFGH'

export const ExamsPage: React.FC<Props> = ({ examIdParam, navigate }) => {
  const [exams, setExams] = useState<ExamItem[]>([])
  const [activeExam, setActiveExam] = useState<ExamItem | null>(null)

  // New exam form
  const [newTitle, setNewTitle] = useState('')
  const [newSubject, setNewSubject] = useState('')
  const [creating, setCreating] = useState(false)

  // Editor state
  const [title, setTitle] = useState('')
  const [subject, setSubject] = useState('')
  const [blocks, setBlocks] = useState<BubbleBlock[]>([])
  const [nameRegions, setNameRegions] = useState<NameRegion[]>([])
  const [answerKey, setAnswerKey] = useState<AnswerKeyItem[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [quickAnswerStr, setQuickAnswerStr] = useState('')
  const [defaultScore, setDefaultScore] = useState('2')
  const [saving, setSaving] = useState(false)
  const [saveNotice, setSaveNotice] = useState('')

  const loadList = async () => {
    const list = await api.listExams()
    setExams(list)
  }

  const loadOne = async (id: number) => {
    const ex = await api.getExam(id)
    setActiveExam(ex)
    setTitle(ex.title)
    setSubject(ex.subject)
    setBlocks(ex.blocks)
    setNameRegions(ex.name_regions)
    setAnswerKey(ex.answer_key)
    setSelectedId(ex.blocks[0]?.id || ex.name_regions[0]?.id || null)
  }

  useEffect(() => {
    if (examIdParam) {
      loadOne(examIdParam)
    } else {
      setActiveExam(null)
      loadList()
    }
  }, [examIdParam])

  const handleCreateExam = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newTitle.trim()) return
    setCreating(true)
    try {
      const created = await api.createExam(newTitle.trim(), newSubject.trim())
      setNewTitle('')
      setNewSubject('')
      navigate(`/exams/${created.id}`)
    } finally {
      setCreating(false)
    }
  }

  const handleUploadBlank = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !activeExam) return
    const updated = await api.uploadBlankSheet(activeExam.id, file)
    setActiveExam(updated)
    e.target.value = ''
  }

  // All question numbers defined by current blocks
  const blockQuestionMeta = useMemo(() => {
    const map = new Map<number, number>() // q_no -> option_count
    for (const b of blocks) {
      for (let i = 0; i < b.question_count; i++) {
        map.set(b.start_q + i, b.option_count)
      }
    }
    return Array.from(map.entries()).sort((a, b) => a[0] - b[0])
  }, [blocks])

  const syncAnswerKeyFromBlocks = () => {
    const perQScore = Math.max(0.5, Number(defaultScore) || 2)
    const existingMap = new Map(answerKey.map((a) => [a.question_no, a]))
    const next: AnswerKeyItem[] = blockQuestionMeta.map(([qNo]) => {
      const prev = existingMap.get(qNo)
      return prev || { question_no: qNo, answer: 'A', score: perQScore }
    })
    setAnswerKey(next)
  }

  const applyQuickAnswers = () => {
    const letters = quickAnswerStr.toUpperCase().replace(/[^A-H]/g, '').split('')
    if (letters.length === 0) return
    const perQScore = Math.max(0.5, Number(defaultScore) || 2)
    const qList = blockQuestionMeta.length > 0 ? blockQuestionMeta.map(([q]) => q) : letters.map((_, idx) => idx + 1)
    const existingMap = new Map(answerKey.map((a) => [a.question_no, a]))

    const next: AnswerKeyItem[] = qList.map((qNo, idx) => {
      const prev = existingMap.get(qNo)
      return {
        question_no: qNo,
        answer: letters[idx] || prev?.answer || 'A',
        score: prev?.score || perQScore,
      }
    })
    setAnswerKey(next)
  }

  const applyUniformScore = () => {
    const perQScore = Math.max(0.5, Number(defaultScore) || 2)
    setAnswerKey((prev) => prev.map((k) => ({ ...k, score: perQScore })))
  }

  const duplicateBlock = (block: BubbleBlock) => {
    const nextStart = block.start_q + block.question_count
    let nx = block.x
    let ny = block.y
    if (block.direction === 'horizontal') {
      const tryX = block.x + block.w * 1.12
      if (tryX + block.w <= 0.98) {
        nx = tryX
      } else {
        nx = block.x
        ny = Math.min(0.98 - block.h, block.y + block.h * 1.15)
      }
    } else {
      const tryY = block.y + block.h * 1.15
      if (tryY + block.h <= 0.98) {
        ny = tryY
      } else {
        ny = block.y
        nx = Math.min(0.98 - block.w, block.x + block.w * 1.12)
      }
    }
    const copy: BubbleBlock = {
      ...block,
      id: `bubble_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
      x: nx,
      y: ny,
      start_q: nextStart,
    }
    setBlocks((prev) => [...prev, copy])
    setSelectedId(copy.id)
  }

  const handleSaveExam = async () => {
    if (!activeExam) return
    setSaving(true)
    setSaveNotice('')
    try {
      // Ensure answer_key covers all block questions if user hasn't synced yet
      let keyToSave = answerKey
      if (keyToSave.length === 0 && blockQuestionMeta.length > 0) {
        const perQScore = Math.max(0.5, Number(defaultScore) || 2)
        keyToSave = blockQuestionMeta.map(([qNo]) => ({ question_no: qNo, answer: 'A', score: perQScore }))
        setAnswerKey(keyToSave)
      }
      const updated = await api.updateExam(activeExam.id, {
        title,
        subject,
        blocks,
        name_regions: nameRegions,
        answer_key: keyToSave,
      })
      setActiveExam(updated)
      setSaveNotice('模板与标准答案已保存')
      setTimeout(() => setSaveNotice(''), 2500)
    } finally {
      setSaving(false)
    }
  }

  const selectedBlock = blocks.find((b) => b.id === selectedId) || null
  const selectedNameReg = nameRegions.find((r) => r.id === selectedId) || null

  // List View
  if (!examIdParam) {
    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-900">测验模板与标准答案</h1>
            <p className="text-xs text-slate-500 mt-0.5">上传空白试卷后框选涂卡区与手写姓名区，同一套模板可复用于多个班级。</p>
          </div>
        </div>

        <form onSubmit={handleCreateExam} className="bg-white rounded-xl border border-slate-200 p-4 flex flex-wrap gap-3 items-end">
          <div className="flex-1 min-w-[200px]">
            <label className="block text-xs font-medium text-slate-600 mb-1">测验/作业名称</label>
            <input
              type="text"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="例如：2026 高二历史第一次小测"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div className="w-44">
            <label className="block text-xs font-medium text-slate-600 mb-1">学科（可选）</label>
            <input
              type="text"
              value={newSubject}
              onChange={(e) => setNewSubject(e.target.value)}
              placeholder="历史 / 数学 / 英语"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={creating}
            className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg bg-emerald-600 text-white text-sm font-medium hover:bg-emerald-700"
          >
            <Plus className="w-4 h-4" />
            新建模板并标定
          </button>
        </form>

        {exams.length === 0 ? (
          <div className="bg-white rounded-xl border border-slate-200 p-12 text-center text-sm text-slate-400">
            暂无测验模板，请在上方输入名称创建第一套答题卡模板
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {exams.map((ex) => (
              <div
                key={ex.id}
                onClick={() => navigate(`/exams/${ex.id}`)}
                className="bg-white rounded-xl border border-slate-200 hover:border-emerald-400 hover:shadow-md overflow-hidden cursor-pointer transition flex flex-col"
              >
                <div className="h-40 bg-slate-100 flex items-center justify-center overflow-hidden border-b border-slate-100">
                  {ex.blank_image_url ? (
                    <img src={ex.blank_image_url} alt={ex.title} className="w-full h-full object-cover object-top" />
                  ) : (
                    <span className="text-xs text-slate-400">尚未上传空白基准卷</span>
                  )}
                </div>
                <div className="p-4 flex items-start justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-900">{ex.title}</div>
                    <div className="text-xs text-slate-500 mt-1">
                      {ex.subject ? `${ex.subject} · ` : ''}
                      {ex.blocks.length} 个涂卡区块 · {ex.answer_key.length} 题（满分 {ex.total_score} 分）
                    </div>
                  </div>
                  <button
                    onClick={async (e) => {
                      e.stopPropagation()
                      if (!window.confirm(`确定删除模板「${ex.title}」吗？`)) return
                      await api.deleteExam(ex.id)
                      loadList()
                    }}
                    className="p-1.5 rounded text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    )
  }

  // Editor View
  if (!activeExam) {
    return <div className="p-8 text-center text-slate-400 text-sm">正在加载模板...</div>
  }

  const totalKeyScore = answerKey.reduce((sum, k) => sum + Number(k.score || 0), 0)

  return (
    <div className="space-y-5">
      {/* Top Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 bg-white p-4 rounded-xl border border-slate-200">
        <div className="flex items-center gap-3 flex-wrap">
          <button
            onClick={() => navigate('/exams')}
            className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900"
          >
            <ArrowLeft className="w-4 h-4" />
            返回列表
          </button>
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="font-bold text-slate-900 border-b border-transparent focus:border-emerald-500 outline-none px-1 py-0.5 text-base"
          />
          <input
            type="text"
            value={subject}
            onChange={(e) => setSubject(e.target.value)}
            placeholder="学科"
            className="text-xs text-slate-600 bg-slate-100 rounded-md px-2.5 py-1 w-24"
          />
        </div>

        <div className="flex items-center gap-2">
          {saveNotice && (
            <span className="inline-flex items-center gap-1 text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-1 rounded-lg">
              <Check className="w-3.5 h-3.5" />
              {saveNotice}
            </span>
          )}
          <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-slate-300 hover:bg-slate-50 text-xs font-medium text-slate-700 cursor-pointer">
            <FileUp className="w-4 h-4" />
            {activeExam.blank_image_url ? '更换空白基准卷' : '上传空白基准卷'}
            <input type="file" accept="image/*,.pdf" onChange={handleUploadBlank} className="hidden" />
          </label>
          <button
            onClick={handleSaveExam}
            disabled={saving}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium shadow-xs"
          >
            <Save className="w-4 h-4" />
            {saving ? '保存中...' : '保存模板与答案'}
          </button>
        </div>
      </div>

      {!activeExam.blank_image_url ? (
        <div className="bg-white rounded-2xl border-2 border-dashed border-slate-300 p-16 text-center space-y-3">
          <FileUp className="w-12 h-12 mx-auto text-slate-400" />
          <div className="text-base font-semibold text-slate-800">第 1 步：请先上传一张空白试卷 / 答题卡</div>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            支持 JPG / PNG 照片或 PDF 文件（自动取首页）。上传后即可在空白卷上直接框选涂卡区块与姓名区。
          </p>
          <label className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium cursor-pointer">
            选择空白卷图片或 PDF
            <input type="file" accept="image/*,.pdf" onChange={handleUploadBlank} className="hidden" />
          </label>
        </div>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
          {/* Left Canvas */}
          <div className="xl:col-span-8">
            <TemplateCanvas
              imageUrl={activeExam.blank_image_url}
              blocks={blocks}
              nameRegions={nameRegions}
              selectedId={selectedId}
              onSelect={setSelectedId}
              onChangeBlocks={setBlocks}
              onChangeNameRegions={setNameRegions}
            />
          </div>

          {/* Right Controls & Answer Key */}
          <div className="xl:col-span-4 space-y-4">
            {/* Block / Region Property Panel */}
            <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900">选中区域参数</h3>
                <span className="text-xs text-slate-400">
                  共 {blocks.length} 涂卡区 / {nameRegions.length} 姓名区
                </span>
              </div>

              {selectedBlock ? (
                <div className="space-y-3 text-xs">
                  <div className="grid grid-cols-2 gap-2.5">
                    <div>
                      <label className="block text-slate-600 mb-1">起始题号</label>
                      <input
                        type="number"
                        min={1}
                        value={selectedBlock.start_q}
                        onChange={(e) =>
                          setBlocks((prev) =>
                            prev.map((b) =>
                              b.id === selectedBlock.id ? { ...b, start_q: Math.max(1, Number(e.target.value) || 1) } : b,
                            ),
                          )
                        }
                        className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block text-slate-600 mb-1">本区题数</label>
                      <input
                        type="number"
                        min={1}
                        max={200}
                        value={selectedBlock.question_count}
                        onChange={(e) =>
                          setBlocks((prev) =>
                            prev.map((b) =>
                              b.id === selectedBlock.id
                                ? { ...b, question_count: Math.max(1, Number(e.target.value) || 1) }
                                : b,
                            ),
                          )
                        }
                        className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block text-slate-600 mb-1">选项个数</label>
                      <select
                        value={selectedBlock.option_count}
                        onChange={(e) =>
                          setBlocks((prev) =>
                            prev.map((b) =>
                              b.id === selectedBlock.id ? { ...b, option_count: Number(e.target.value) } : b,
                            ),
                          )
                        }
                        className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white"
                      >
                        <option value={4}>4 个 (A-D)</option>
                        <option value={5}>5 个 (A-E)</option>
                        <option value={3}>3 个 (A-C)</option>
                        <option value={2}>2 个 (A-B)</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-slate-600 mb-1">排列方向</label>
                      <select
                        value={selectedBlock.direction}
                        onChange={(e) =>
                          setBlocks((prev) =>
                            prev.map((b) =>
                              b.id === selectedBlock.id
                                ? { ...b, direction: e.target.value as 'horizontal' | 'vertical' }
                                : b,
                            ),
                          )
                        }
                        className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white"
                      >
                        <option value="horizontal">横向（每行一题）</option>
                        <option value="vertical">纵向（每列一题）</option>
                      </select>
                    </div>
                  </div>

                  <div>
                    <label className="flex justify-between text-slate-600 mb-1">
                      <span>选项框内缩比例</span>
                      <span>{Math.round(selectedBlock.cell_padding * 100)}%</span>
                    </label>
                    <input
                      type="range"
                      min={0.04}
                      max={0.32}
                      step={0.02}
                      value={selectedBlock.cell_padding}
                      onChange={(e) =>
                        setBlocks((prev) =>
                          prev.map((b) =>
                            b.id === selectedBlock.id ? { ...b, cell_padding: Number(e.target.value) } : b,
                          ),
                        )
                      }
                      className="w-full"
                    />
                  </div>

                  <div className="flex gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => duplicateBlock(selectedBlock)}
                      className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-800 border border-emerald-200 font-medium"
                    >
                      <Copy className="w-3.5 h-3.5" />
                      一键复制区块 (+顺延题号)
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setBlocks((prev) => prev.filter((b) => b.id !== selectedBlock.id))
                        setSelectedId(null)
                      }}
                      className="px-3 py-2 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 font-medium"
                    >
                      删除
                    </button>
                  </div>
                </div>
              ) : selectedNameReg ? (
                <div className="space-y-3 text-xs">
                  <div>
                    <label className="block text-slate-600 mb-1">区域标签</label>
                    <input
                      type="text"
                      value={selectedNameReg.label}
                      onChange={(e) =>
                        setNameRegions((prev) =>
                          prev.map((r) => (r.id === selectedNameReg.id ? { ...r, label: e.target.value } : r)),
                        )
                      }
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setNameRegions((prev) => prev.filter((r) => r.id !== selectedNameReg.id))
                      setSelectedId(null)
                    }}
                    className="px-3 py-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 font-medium"
                  >
                    删除此姓名区
                  </button>
                </div>
              ) : (
                <p className="text-xs text-slate-400">
                  在左侧空白卷上拖拽框选「涂卡区块」和「姓名/学号区」，或点击已有方框调整参数。
                </p>
              )}
            </div>

            {/* Answer Key Panel */}
            <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900">标准答案与分值</h3>
                <span className="text-xs font-semibold text-emerald-700">
                  {answerKey.length} 题 · 总分 {totalKeyScore} 分
                </span>
              </div>

              <div className="space-y-2 text-xs">
                <div className="flex gap-2 items-center">
                  <span className="text-slate-600 shrink-0">默认每题分值：</span>
                  <input
                    type="number"
                    step="0.5"
                    min="0.5"
                    value={defaultScore}
                    onChange={(e) => setDefaultScore(e.target.value)}
                    className="w-20 rounded-lg border border-slate-300 px-2 py-1"
                  />
                  <button
                    type="button"
                    onClick={applyUniformScore}
                    className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700"
                  >
                    应用到全部
                  </button>
                  <button
                    type="button"
                    onClick={syncAnswerKeyFromBlocks}
                    className="px-2.5 py-1 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-800 border border-emerald-200"
                  >
                    同步题号
                  </button>
                </div>

                <div className="flex gap-2">
                  <input
                    type="text"
                    value={quickAnswerStr}
                    onChange={(e) => setQuickAnswerStr(e.target.value)}
                    placeholder="连敲或粘贴答案串，如 ABCD ACBD..."
                    className="flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5 font-mono uppercase"
                  />
                  <button
                    type="button"
                    onClick={applyQuickAnswers}
                    className="px-3 py-1.5 rounded-lg bg-slate-900 text-white font-medium hover:bg-slate-800 shrink-0"
                  >
                    一键填入
                  </button>
                </div>
              </div>

              {answerKey.length === 0 ? (
                <div className="text-xs text-slate-400 py-4 text-center">
                  框选完涂卡区块后，点击「同步题号」或在上方输入答案串即可自动生成题目列表
                </div>
              ) : (
                <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 border border-slate-100 rounded-lg">
                  {answerKey.map((item) => {
                    const optCount = blockQuestionMeta.find(([q]) => q === item.question_no)?.[1] || 4
                    const opts = LETTERS.slice(0, optCount).split('')
                    return (
                      <div key={item.question_no} className="flex items-center justify-between px-3 py-1.5 text-xs">
                        <span className="font-semibold text-slate-700 w-10">Q{item.question_no}</span>
                        <div className="flex gap-1">
                          {opts.map((opt) => (
                            <button
                              key={opt}
                              type="button"
                              onClick={() =>
                                setAnswerKey((prev) =>
                                  prev.map((k) => (k.question_no === item.question_no ? { ...k, answer: opt } : k)),
                                )
                              }
                              className={`w-6 h-6 rounded font-bold transition ${
                                item.answer === opt
                                  ? 'bg-emerald-600 text-white'
                                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                              }`}
                            >
                              {opt}
                            </button>
                          ))}
                        </div>
                        <div className="flex items-center gap-1">
                          <input
                            type="number"
                            step="0.5"
                            min="0.5"
                            value={item.score}
                            onChange={(e) =>
                              setAnswerKey((prev) =>
                                prev.map((k) =>
                                  k.question_no === item.question_no
                                    ? { ...k, score: Math.max(0.5, Number(e.target.value) || 1) }
                                    : k,
                                ),
                              )
                            }
                            className="w-12 rounded border border-slate-200 px-1.5 py-0.5 text-center"
                          />
                          <span className="text-slate-400">分</span>
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
