import React, { useEffect, useMemo, useState } from 'react'
import { ArrowLeft, Check, Copy, Eye, FileUp, Palette, Plus, Save, Sparkles, Trash2, Wand2, X } from 'lucide-react'
import { api } from '../api'
import { SheetDesignerModal } from '../components/SheetDesignerModal'
import { TemplateCanvas } from '../components/TemplateCanvas'
import type { AnswerKeyItem, BubbleBlock, ExamItem, IdBubbleBlock, NameRegion, SubjectiveRegion } from '../types'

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
  const [newMode, setNewMode] = useState<'omr' | 'homework_ai'>('omr')
  const [creating, setCreating] = useState(false)
  const [extractingKey, setExtractingKey] = useState(false)
  const [hwPasteText, setHwPasteText] = useState('')

  // Editor state
  const [title, setTitle] = useState('')
  const [subject, setSubject] = useState('')
  const [blocks, setBlocks] = useState<BubbleBlock[]>([])
  const [idBlocks, setIdBlocks] = useState<IdBubbleBlock[]>([])
  const [nameRegions, setNameRegions] = useState<NameRegion[]>([])
  const [subjectiveRegions, setSubjectiveRegions] = useState<SubjectiveRegion[]>([])
  const [answerKey, setAnswerKey] = useState<AnswerKeyItem[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [quickAnswerStr, setQuickAnswerStr] = useState('')
  const [defaultScore, setDefaultScore] = useState('2')
  const [saving, setSaving] = useState(false)
  const [saveNotice, setSaveNotice] = useState('')
  const [designerOpen, setDesignerOpen] = useState(false)
  const [autoDetecting, setAutoDetecting] = useState(false)
  const [creatingFromPhoto, setCreatingFromPhoto] = useState(false)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewResult, setPreviewResult] = useState<{
    answers: Array<{ question_no: number; selected: string; standard_answer: string; status: string; is_correct: boolean }>
    id_read_result: { student_no: string; confidence: number; needs_review: boolean }
    preview_image_data_url: string
  } | null>(null)

  const nudgeSelectedBox = (axis: 'x' | 'y', sign: 1 | -1) => {
    if (!selectedId) return
    const blk = blocks.find((b) => b.id === selectedId)
    if (blk) {
      const rows = blk.direction === 'horizontal' ? blk.question_count : blk.option_count
      const cols = blk.direction === 'horizontal' ? blk.option_count : blk.question_count
      const step = axis === 'y' ? (blk.h / Math.max(1, rows)) * 0.5 : (blk.w / Math.max(1, cols)) * 0.5
      setBlocks((prev) =>
        prev.map((b) => {
          if (b.id !== blk.id) return b
          const nx = axis === 'x' ? Math.max(0, Math.min(1 - b.w, b.x + sign * step)) : b.x
          const ny = axis === 'y' ? Math.max(0, Math.min(1 - b.h, b.y + sign * step)) : b.y
          return { ...b, x: Number(nx.toFixed(4)), y: Number(ny.toFixed(4)) }
        }),
      )
      return
    }
    const idb = idBlocks.find((b) => b.id === selectedId)
    if (idb) {
      const rows = idb.direction === 'vertical' ? 10 : idb.digits
      const cols = idb.direction === 'vertical' ? idb.digits : 10
      const step = axis === 'y' ? (idb.h / Math.max(1, rows)) * 0.5 : (idb.w / Math.max(1, cols)) * 0.5
      setIdBlocks((prev) =>
        prev.map((b) => {
          if (b.id !== idb.id) return b
          const nx = axis === 'x' ? Math.max(0, Math.min(1 - b.w, b.x + sign * step)) : b.x
          const ny = axis === 'y' ? Math.max(0, Math.min(1 - b.h, b.y + sign * step)) : b.y
          return { ...b, x: Number(nx.toFixed(4)), y: Number(ny.toFixed(4)) }
        }),
      )
    }
  }

  const handlePreviewDetect = async () => {
    if (!activeExam || !activeExam.blank_image_url) return
    setPreviewLoading(true)
    try {
      const res = await api.previewExamDetect(activeExam.id, {
        blocks,
        id_blocks: idBlocks,
        answer_key: answerKey,
      })
      setPreviewResult(res)
    } catch (err: any) {
      setSaveNotice(`试判预览失败：${err.message}`)
    } finally {
      setPreviewLoading(false)
    }
  }

  const loadList = async () => {
    const list = await api.listExams()
    setExams(list)
  }

  const loadOne = async (id: number) => {
    const ex = await api.getExam(id)
    setActiveExam(ex)
    setTitle(ex.title)
    setSubject(ex.subject)
    setBlocks(ex.blocks || [])
    setIdBlocks(ex.id_blocks || [])
    setNameRegions(ex.name_regions || [])
    setSubjectiveRegions(ex.subjective_regions || [])
    setAnswerKey(ex.answer_key || [])
    setSelectedId(
      ex.blocks?.[0]?.id || ex.id_blocks?.[0]?.id || ex.name_regions?.[0]?.id || ex.subjective_regions?.[0]?.id || null,
    )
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
      const created = await api.createExam(newTitle.trim(), newSubject.trim(), newMode)
      setNewTitle('')
      setNewSubject('')
      navigate(`/exams/${created.id}`)
    } finally {
      setCreating(false)
    }
  }

  const handleExtractAnswerKey = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !activeExam) return
    setExtractingKey(true)
    setSaveNotice('')
    try {
      const res = await api.extractAnswerKey(activeExam.id, file)
      if (res.questions?.length) {
        setAnswerKey(res.questions)
        setSaveNotice(`AI 已从参考答案页提取 ${res.questions.length} 道题，请核对后保存`)
      } else {
        setSaveNotice('未在图片中识别到题目，请换清晰照片或手动录入')
      }
    } catch (err: any) {
      setSaveNotice(`提取失败：${err.message}`)
    } finally {
      setExtractingKey(false)
      e.target.value = ''
    }
  }

  const parseHomeworkQuickText = () => {
    const raw = hwPasteText.trim()
    if (!raw) return
    const lines = raw.split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
    const parsed: AnswerKeyItem[] = []
    if (lines.length === 1 && /^[A-Ha-h\s,，]+$/.test(lines[0])) {
      const tokens = lines[0].includes(' ') || lines[0].includes(',') || lines[0].includes('，')
        ? lines[0].toUpperCase().split(/[\s,，]+/).filter(Boolean)
        : lines[0].toUpperCase().replace(/[^A-H]/g, '').split('')
      tokens.forEach((ans, idx) => {
        parsed.push({
          question_no: idx + 1,
          question_label: String(idx + 1),
          question_type: 'choice',
          answer: ans,
          score: Number(defaultScore) || 2,
          rubric: '',
        })
      })
    } else {
      lines.forEach((line, idx) => {
        let qNo = idx + 1
        let qLabel = String(qNo)
        let qType: 'choice' | 'blank' | 'subjective' = 'choice'
        let score = Number(defaultScore) || 2
        let rest = line
        const prefixMatch = line.match(/^(\d+(?:\([^)]+\))?)[.、:：\s]+(.*)$/)
        if (prefixMatch) {
          qLabel = prefixMatch[1]
          qNo = Number(prefixMatch[1].match(/^\d+/)?.[0]) || idx + 1
          rest = prefixMatch[2].trim()
        }
        const typeMatch = rest.match(/^\[(选择|填空|简答|主观)(?:\s+(\d+(?:\.\d+)?)分?)?\]\s*(.*)$/)
        if (typeMatch) {
          if (typeMatch[1] === '填空') qType = 'blank'
          else if (typeMatch[1] === '简答' || typeMatch[1] === '主观') qType = 'subjective'
          if (typeMatch[2]) score = Number(typeMatch[2]) || score
          rest = typeMatch[3].trim()
        } else if (!/^[A-H*]{1,8}$/i.test(rest)) {
          qType = rest.length > 18 ? 'subjective' : 'blank'
          if (qType === 'subjective' && !line.includes('分')) score = 4
        }
        const parts = rest.split('|').map((p) => p.trim())
        parsed.push({
          question_no: qNo,
          question_label: qLabel,
          question_type: qType,
          answer: qType === 'choice' ? parts[0].toUpperCase() : parts[0],
          score,
          rubric: parts[1] || '',
        })
      })
    }
    if (parsed.length > 0) {
      setAnswerKey(parsed)
      setSaveNotice(`已解析导入 ${parsed.length} 道题，请核对后保存`)
    }
  }

  const handleUploadBlank = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !activeExam) return
    const updated = await api.uploadBlankSheet(activeExam.id, file)
    setActiveExam(updated)
    e.target.value = ''
  }

  const handleCreateFromPhoto = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setCreatingFromPhoto(true)
    try {
      const baseName = file.name.replace(/\.[^.]+$/, '') || '自动识别答题卡模板'
      const created = await api.createExam(baseName, '', 'omr')
      const detected = await api.autoDetectLayout(created.id, file)
      await api.updateExam(created.id, {
        title: detected.title_guess || baseName,
        subject: detected.subject_guess || '',
        blocks: detected.blocks || [],
        id_blocks: detected.id_blocks || [],
        name_regions: detected.name_regions || [],
        subjective_regions: detected.subjective_regions || [],
        answer_key: detected.answer_key || [],
      })
      navigate(`/exams/${created.id}`)
    } catch (err: any) {
      window.alert(`自动建模板失败：${err.message}`)
    } finally {
      setCreatingFromPhoto(false)
      e.target.value = ''
    }
  }

  const handleAutoDetectInEditor = async () => {
    if (!activeExam || !activeExam.blank_image_url) return
    setAutoDetecting(true)
    setSaveNotice('')
    try {
      const detected = await api.autoDetectLayout(activeExam.id)
      setBlocks(detected.blocks || [])
      setIdBlocks(detected.id_blocks || [])
      setNameRegions(detected.name_regions || [])
      setSubjectiveRegions(detected.subjective_regions || [])
      if (detected.answer_key?.length) {
        setAnswerKey(detected.answer_key)
      }
      if (!title.trim() && detected.title_guess) setTitle(detected.title_guess)
      if (!subject.trim() && detected.subject_guess) setSubject(detected.subject_guess)
      setSelectedId(
        detected.blocks?.[0]?.id ||
          detected.id_blocks?.[0]?.id ||
          detected.name_regions?.[0]?.id ||
          detected.subjective_regions?.[0]?.id ||
          null,
      )
      setSaveNotice(detected.message || '已完成自动识别，请微调核对后点击保存')
    } catch (err: any) {
      setSaveNotice(`识别失败：${err.message}`)
    } finally {
      setAutoDetecting(false)
    }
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
    const nextChoice: AnswerKeyItem[] = blockQuestionMeta.map(([qNo]) => {
      const prev = existingMap.get(qNo)
      return prev
        ? { ...prev, question_type: 'choice', question_label: prev.question_label || String(qNo) }
        : { question_no: qNo, question_label: String(qNo), question_type: 'choice', answer: 'A', score: perQScore, rubric: '' }
    })
    const choiceSet = new Set(nextChoice.map((c) => c.question_no))
    const nextSubj: AnswerKeyItem[] = subjectiveRegions
      .filter((sr) => !choiceSet.has(sr.question_no))
      .map((sr) => {
        const prev = existingMap.get(sr.question_no)
        return {
          question_no: sr.question_no,
          question_label: sr.question_label || prev?.question_label || String(sr.question_no),
          question_type: sr.question_type || 'subjective',
          answer: sr.answer || prev?.answer || '',
          score: sr.max_score ?? prev?.score ?? 4,
          rubric: sr.rubric || prev?.rubric || '',
        }
      })
    setAnswerKey([...nextChoice, ...nextSubj].sort((a, b) => a.question_no - b.question_no))
  }

  const applyQuickAnswers = () => {
    const letters = quickAnswerStr.toUpperCase().replace(/[^A-H]/g, '').split('')
    if (letters.length === 0) return
    const perQScore = Math.max(0.5, Number(defaultScore) || 2)
    const qList = blockQuestionMeta.length > 0 ? blockQuestionMeta.map(([q]) => q) : letters.map((_, idx) => idx + 1)
    const existingMap = new Map(answerKey.map((a) => [a.question_no, a]))
    const qSet = new Set(qList)
    const keptSubj = answerKey.filter((a) => a.question_type && a.question_type !== 'choice' && !qSet.has(a.question_no))

    const nextChoice: AnswerKeyItem[] = qList.map((qNo, idx) => {
      const prev = existingMap.get(qNo)
      return {
        question_no: qNo,
        question_label: prev?.question_label || String(qNo),
        question_type: 'choice',
        answer: letters[idx] || prev?.answer || 'A',
        score: prev?.score || perQScore,
        rubric: '',
      }
    })
    setAnswerKey([...nextChoice, ...keptSubj].sort((a, b) => a.question_no - b.question_no))
  }

  const applyUniformScore = () => {
    const perQScore = Math.max(0.5, Number(defaultScore) || 2)
    setAnswerKey((prev) => prev.map((k) => (!k.question_type || k.question_type === 'choice' ? { ...k, score: perQScore } : k)))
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
      const keyMap = new Map(answerKey.map((a) => [a.question_no, a]))
      let keyToSave = [...answerKey]
      if (keyToSave.length === 0 && (blockQuestionMeta.length > 0 || subjectiveRegions.length > 0)) {
        const perQScore = Math.max(0.5, Number(defaultScore) || 2)
        keyToSave = blockQuestionMeta.map(([qNo]) => ({
          question_no: qNo,
          question_label: String(qNo),
          question_type: 'choice' as const,
          answer: 'A',
          score: perQScore,
          rubric: '',
        }))
      }
      // Ensure subjective regions exist in answer_key and match latest properties
      const syncedSubjRegions = subjectiveRegions.map((sr) => {
        const k = keyMap.get(sr.question_no)
        if (!k) {
          keyToSave.push({
            question_no: sr.question_no,
            question_label: sr.question_label || String(sr.question_no),
            question_type: sr.question_type,
            answer: sr.answer,
            score: sr.max_score,
            rubric: sr.rubric,
          })
          return sr
        }
        return {
          ...sr,
          question_label: k.question_label || sr.question_label,
          question_type: k.question_type === 'blank' ? ('blank' as const) : ('subjective' as const),
          max_score: Number(k.score ?? sr.max_score),
          answer: k.answer || sr.answer,
          rubric: k.rubric || sr.rubric,
        }
      })
      keyToSave.sort((a, b) => a.question_no - b.question_no)
      setAnswerKey(keyToSave)
      setSubjectiveRegions(syncedSubjRegions)

      const updated = await api.updateExam(activeExam.id, {
        title,
        subject,
        blocks,
        id_blocks: idBlocks,
        name_regions: nameRegions,
        subjective_regions: syncedSubjRegions,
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
  const selectedIdBlock = idBlocks.find((b) => b.id === selectedId) || null
  const selectedNameReg = nameRegions.find((r) => r.id === selectedId) || null
  const selectedSubj = subjectiveRegions.find((s) => s.id === selectedId) || null

  // List View
  if (!examIdParam) {
    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-900">测验模板与标准答案</h1>
            <p className="text-xs text-slate-500 mt-0.5">支持上传答题卡一键自动建模板、混批考号/主观题，以及自定义答题卡设计打印。</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-semibold cursor-pointer shadow-xs">
              <Wand2 className="w-4 h-4" />
              {creatingFromPhoto ? '正在识别答题卡版面...' : '📤 上传答题卡 · 一键自动建模板'}
              <input type="file" accept="image/*,.pdf" disabled={creatingFromPhoto} onChange={handleCreateFromPhoto} className="hidden" />
            </label>
            <button
              type="button"
              onClick={() => setDesignerOpen(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold shadow-xs"
            >
              <Palette className="w-4 h-4" />
              🎨 自定义答题卡设计器
            </button>
          </div>
        </div>

        <form onSubmit={handleCreateExam} className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <button
              type="button"
              onClick={() => setNewMode('omr')}
              className={`p-3 rounded-xl border text-left transition ${
                newMode === 'omr'
                  ? 'border-emerald-600 bg-emerald-50/70 ring-1 ring-emerald-500'
                  : 'border-slate-200 hover:bg-slate-50'
              }`}
            >
              <div className="text-sm font-semibold text-slate-900">涂卡答题卡模式（OMR）</div>
              <div className="text-xs text-slate-500 mt-0.5">适用于标准红卡/黑白涂卡卷，框选一次后离线毫秒级批量判分</div>
            </button>
            <button
              type="button"
              onClick={() => setNewMode('homework_ai')}
              className={`p-3 rounded-xl border text-left transition ${
                newMode === 'homework_ai'
                  ? 'border-purple-600 bg-purple-50/70 ring-1 ring-purple-500'
                  : 'border-slate-200 hover:bg-slate-50'
              }`}
            >
              <div className="text-sm font-semibold text-slate-900 flex items-center gap-1.5">
                <Sparkles className="w-4 h-4 text-purple-600" />
                练习册 / 手写试卷 AI 直批（免画框）
              </div>
              <div className="text-xs text-slate-500 mt-0.5">支持括号手写字母、涂改划改识别、填空题与材料简答题（需配置 AI Key）</div>
            </button>
          </div>
          <div className="flex flex-wrap gap-3 items-end">
            <div className="flex-1 min-w-[200px]">
              <label className="block text-xs font-medium text-slate-600 mb-1">测验/作业名称</label>
              <input
                type="text"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder={newMode === 'homework_ai' ? '例如：九年级历史 同步练习P108' : '例如：2026 高二历史第一次小测'}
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
              {newMode === 'homework_ai' ? '新建作业模板' : '新建模板并标定'}
            </button>
          </div>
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
                <div className="h-40 bg-slate-100 flex items-center justify-center overflow-hidden border-b border-slate-100 relative">
                  <span
                    className={`absolute top-2 left-2 px-2 py-0.5 rounded-full text-[11px] font-semibold shadow-xs ${
                      ex.exam_mode === 'homework_ai'
                        ? 'bg-purple-600 text-white'
                        : 'bg-emerald-600 text-white'
                    }`}
                  >
                    {ex.exam_mode === 'homework_ai' ? 'AI 作业直批' : '涂卡 OMR'}
                  </span>
                  {ex.blank_image_url ? (
                    <img src={ex.blank_image_url} alt={ex.title} className="w-full h-full object-cover object-top" />
                  ) : ex.exam_mode === 'homework_ai' ? (
                    <span className="text-xs text-purple-700 font-medium">免画框直批模板（按题号答案判分）</span>
                  ) : (
                    <span className="text-xs text-slate-400">尚未上传空白基准卷</span>
                  )}
                </div>
                <div className="p-4 flex items-start justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-900">{ex.title}</div>
                    <div className="text-xs text-slate-500 mt-1">
                      {ex.subject ? `${ex.subject} · ` : ''}
                      {ex.exam_mode === 'homework_ai'
                        ? '全题型直批 · '
                        : `${ex.blocks.length} 涂卡区${ex.id_blocks?.length ? ` · ${ex.id_blocks.length} 考号区` : ''}${ex.subjective_regions?.length ? ` · ${ex.subjective_regions.length} 主观区` : ''} · `}
                      {ex.answer_key.length} 题（满分 {ex.total_score} 分）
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
        {designerOpen && (
          <SheetDesignerModal
            onClose={() => setDesignerOpen(false)}
            onSaved={(saved) => {
              setDesignerOpen(false)
              navigate(`/exams/${saved.id}`)
            }}
          />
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
          {activeExam.exam_mode !== 'homework_ai' && (
            <>
              <button
                type="button"
                onClick={() => setDesignerOpen(true)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-medium"
              >
                <Palette className="w-3.5 h-3.5" />
                自定义设计器
              </button>
              {activeExam.blank_image_url && (
                <>
                  <button
                    type="button"
                    disabled={previewLoading}
                    onClick={handlePreviewDetect}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-sky-600 hover:bg-sky-700 text-white text-xs font-medium"
                  >
                    <Eye className="w-3.5 h-3.5" />
                    {previewLoading ? '试判中...' : '试判预览'}
                  </button>
                  <button
                    type="button"
                    disabled={autoDetecting}
                    onClick={handleAutoDetectInEditor}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-purple-600 hover:bg-purple-700 text-white text-xs font-medium"
                  >
                    <Wand2 className="w-3.5 h-3.5" />
                    {autoDetecting ? '正在识别...' : '自动识别布局并画框'}
                  </button>
                </>
              )}
              <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-slate-300 hover:bg-slate-50 text-xs font-medium text-slate-700 cursor-pointer">
                <FileUp className="w-4 h-4" />
                {activeExam.blank_image_url ? '更换空白基准卷' : '上传空白基准卷'}
                <input type="file" accept="image/*,.pdf" onChange={handleUploadBlank} className="hidden" />
              </label>
            </>
          )}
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

      {activeExam.exam_mode === 'homework_ai' ? (
        <div className="space-y-5">
          <div className="bg-purple-50/70 border border-purple-200 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="font-semibold text-purple-950 text-sm">练习册 / 手写试卷 AI 全题型直批模板（无需框选）</div>
              <div className="text-xs text-purple-800 mt-0.5">
                支持识别括号手写选择、涂改划改、填空与材料简答题。若不提前录答案，AI 也可直接结合学生作业上的印刷题干判分（建议录好答案以保证 100% 一致）。
              </div>
            </div>
            <label className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-semibold cursor-pointer shadow-xs">
              <Sparkles className="w-4 h-4" />
              {extractingKey ? 'AI 正在提取答案...' : '拍参考答案页 · AI 一键提取'}
              <input type="file" accept="image/*,.pdf" disabled={extractingKey} onChange={handleExtractAnswerKey} className="hidden" />
            </label>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="text-sm font-bold text-slate-900">
                全题型标准答案与采分点（共 {answerKey.length} 题 · 满分 {totalKeyScore} 分）
              </h3>
              <button
                type="button"
                onClick={() => {
                  const nextNo = answerKey.length > 0 ? Math.max(...answerKey.map((k) => k.question_no)) + 1 : 1
                  setAnswerKey((prev) => [
                    ...prev,
                    {
                      question_no: nextNo,
                      question_label: String(nextNo),
                      question_type: 'choice',
                      answer: 'A',
                      score: Number(defaultScore) || 2,
                      rubric: '',
                    },
                  ])
                }}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium"
              >
                <Plus className="w-3.5 h-3.5" />
                添加一题
              </button>
            </div>

            <div className="bg-slate-50 rounded-xl border border-slate-200 p-3 space-y-2">
              <div className="text-xs text-slate-600">
                快捷粘贴导入（单选可直接输入如 <code className="px-1 bg-white rounded border">ADADD</code>；或每行一题，支持 <code className="px-1 bg-white rounded border">6(1). [简答 4分] 参考答案 | 采分点</code>）：
              </div>
              <div className="flex gap-2">
                <textarea
                  rows={2}
                  value={hwPasteText}
                  onChange={(e) => setHwPasteText(e.target.value)}
                  placeholder="例：&#10;1. A&#10;2. D&#10;6(1). [简答 4分] 反对封建专制制度，倡导理性 | 答出两点得满分"
                  className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs bg-white font-mono"
                />
                <button
                  type="button"
                  onClick={parseHomeworkQuickText}
                  className="px-4 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-medium self-end"
                >
                  解析填入
                </button>
              </div>
            </div>

            {answerKey.length === 0 ? (
              <div className="text-center py-10 text-xs text-slate-400">
                暂无预设题目。你可以点击「添加一题」「解析填入」或直接「拍参考答案页 · AI 一键提取」（也可留空让 AI 自动识题判分）。
              </div>
            ) : (
              <div className="overflow-x-auto border border-slate-200 rounded-xl">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                    <tr>
                      <th className="px-3 py-2 w-20">序号</th>
                      <th className="px-3 py-2 w-24">显示题号</th>
                      <th className="px-3 py-2 w-28">题型</th>
                      <th className="px-3 py-2">标准答案 / 参考要点</th>
                      <th className="px-3 py-2">采分点说明（主观题可选）</th>
                      <th className="px-3 py-2 w-20">分值</th>
                      <th className="px-3 py-2 w-14">删</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {answerKey.map((item, idx) => (
                      <tr key={`${item.question_no}-${idx}`}>
                        <td className="px-3 py-2 font-mono font-bold">#{item.question_no}</td>
                        <td className="px-3 py-2">
                          <input
                            value={item.question_label ?? String(item.question_no)}
                            onChange={(e) =>
                              setAnswerKey((prev) =>
                                prev.map((k, i) => (i === idx ? { ...k, question_label: e.target.value } : k)),
                              )
                            }
                            className="w-20 rounded border border-slate-300 px-2 py-1"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <select
                            value={item.question_type || 'choice'}
                            onChange={(e) =>
                              setAnswerKey((prev) =>
                                prev.map((k, i) =>
                                  i === idx ? { ...k, question_type: e.target.value as AnswerKeyItem['question_type'] } : k,
                                ),
                              )
                            }
                            className="rounded border border-slate-300 px-2 py-1 bg-white"
                          >
                            <option value="choice">选择题</option>
                            <option value="blank">填空题</option>
                            <option value="subjective">材料简答</option>
                          </select>
                        </td>
                        <td className="px-3 py-2">
                          <input
                            value={item.answer}
                            onChange={(e) =>
                              setAnswerKey((prev) =>
                                prev.map((k, i) => (i === idx ? { ...k, answer: e.target.value } : k)),
                              )
                            }
                            placeholder={item.question_type === 'choice' ? 'A / AC' : '输入标准答案'}
                            className="w-full min-w-[140px] rounded border border-slate-300 px-2 py-1"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <input
                            value={item.rubric || ''}
                            onChange={(e) =>
                              setAnswerKey((prev) =>
                                prev.map((k, i) => (i === idx ? { ...k, rubric: e.target.value } : k)),
                              )
                            }
                            placeholder="例：每点2分"
                            className="w-full min-w-[130px] rounded border border-slate-300 px-2 py-1"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <input
                            type="number"
                            step="0.5"
                            min="0"
                            value={item.score}
                            onChange={(e) =>
                              setAnswerKey((prev) =>
                                prev.map((k, i) => (i === idx ? { ...k, score: Math.max(0, Number(e.target.value) || 0) } : k)),
                              )
                            }
                            className="w-16 rounded border border-slate-300 px-2 py-1 text-center"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <button
                            type="button"
                            onClick={() => setAnswerKey((prev) => prev.filter((_, i) => i !== idx))}
                            className="p-1 text-slate-400 hover:text-rose-600"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      ) : !activeExam.blank_image_url ? (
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
              idBlocks={idBlocks}
              nameRegions={nameRegions}
              subjectiveRegions={subjectiveRegions}
              selectedId={selectedId}
              onSelect={setSelectedId}
              onChangeBlocks={setBlocks}
              onChangeIdBlocks={setIdBlocks}
              onChangeNameRegions={setNameRegions}
              onChangeSubjectiveRegions={setSubjectiveRegions}
            />
          </div>

          {/* Right Controls & Answer Key */}
          <div className="xl:col-span-4 space-y-4">
            {/* Block / Region Property Panel */}
            <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900">选中区域参数</h3>
                <span className="text-xs text-slate-400">
                  {blocks.length} 涂卡 / {idBlocks.length} 考号 / {subjectiveRegions.length} 主观 / {nameRegions.length} 姓名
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

                  <div>
                    <label className="block text-slate-600 mb-1">快捷微调（1秒对齐气泡中心）</label>
                    <div className="grid grid-cols-4 gap-1.5">
                      <button type="button" onClick={() => nudgeSelectedBox('y', -1)} className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-100">↑ 半行</button>
                      <button type="button" onClick={() => nudgeSelectedBox('y', 1)} className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-100">↓ 半行</button>
                      <button type="button" onClick={() => nudgeSelectedBox('x', -1)} className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-100">← 半格</button>
                      <button type="button" onClick={() => nudgeSelectedBox('x', 1)} className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-100">→ 半格</button>
                    </div>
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
              ) : selectedIdBlock ? (
                <div className="space-y-3 text-xs">
                  <div>
                    <label className="block text-slate-600 mb-1">考号区标签</label>
                    <input
                      type="text"
                      value={selectedIdBlock.label}
                      onChange={(e) =>
                        setIdBlocks((prev) =>
                          prev.map((b) => (b.id === selectedIdBlock.id ? { ...b, label: e.target.value } : b)),
                        )
                      }
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2.5">
                    <div>
                      <label className="block text-slate-600 mb-1">考号位数</label>
                      <input
                        type="number"
                        min={1}
                        max={16}
                        value={selectedIdBlock.digits}
                        onChange={(e) =>
                          setIdBlocks((prev) =>
                            prev.map((b) =>
                              b.id === selectedIdBlock.id
                                ? { ...b, digits: Math.max(1, Math.min(16, Number(e.target.value) || 4)) }
                                : b,
                            ),
                          )
                        }
                        className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block text-slate-600 mb-1">排列方向</label>
                      <select
                        value={selectedIdBlock.direction}
                        onChange={(e) =>
                          setIdBlocks((prev) =>
                            prev.map((b) =>
                              b.id === selectedIdBlock.id
                                ? { ...b, direction: e.target.value as 'vertical' | 'horizontal' }
                                : b,
                            ),
                          )
                        }
                        className="w-full rounded-lg border border-slate-300 px-2 py-1.5 bg-white"
                      >
                        <option value="vertical">竖列（每列一位 0-9）</option>
                        <option value="horizontal">横行（每行一位 0-9）</option>
                      </select>
                    </div>
                  </div>
                  <label className="flex items-center gap-2 text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={selectedIdBlock.zero_first}
                      onChange={(e) =>
                        setIdBlocks((prev) =>
                          prev.map((b) =>
                            b.id === selectedIdBlock.id ? { ...b, zero_first: e.target.checked } : b,
                          ),
                        )
                      }
                    />
                    <span>数字从 0 开始（0-9；不勾则为 1-9,0）</span>
                  </label>
                  <div className="grid grid-cols-4 gap-1.5">
                    <button type="button" onClick={() => nudgeSelectedBox('y', -1)} className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-100">↑ 半行</button>
                    <button type="button" onClick={() => nudgeSelectedBox('y', 1)} className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-100">↓ 半行</button>
                    <button type="button" onClick={() => nudgeSelectedBox('x', -1)} className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-100">← 半格</button>
                    <button type="button" onClick={() => nudgeSelectedBox('x', 1)} className="px-2 py-1 rounded border border-slate-200 hover:bg-slate-100">→ 半格</button>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setIdBlocks((prev) => prev.filter((b) => b.id !== selectedIdBlock.id))
                      setSelectedId(null)
                    }}
                    className="px-3 py-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 font-medium"
                  >
                    删除此考号区
                  </button>
                </div>
              ) : selectedSubj ? (
                <div className="space-y-2.5 text-xs">
                  <div className="grid grid-cols-3 gap-2">
                    <div>
                      <label className="block text-slate-600 mb-1">数字题号</label>
                      <input
                        type="number"
                        min={1}
                        value={selectedSubj.question_no}
                        onChange={(e) => {
                          const qNo = Math.max(1, Number(e.target.value) || 1)
                          setSubjectiveRegions((prev) =>
                            prev.map((s) => (s.id === selectedSubj.id ? { ...s, question_no: qNo } : s)),
                          )
                        }}
                        className="w-full rounded-lg border border-slate-300 px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block text-slate-600 mb-1">显示题号</label>
                      <input
                        value={selectedSubj.question_label}
                        onChange={(e) =>
                          setSubjectiveRegions((prev) =>
                            prev.map((s) => (s.id === selectedSubj.id ? { ...s, question_label: e.target.value } : s)),
                          )
                        }
                        className="w-full rounded-lg border border-slate-300 px-2 py-1.5"
                      />
                    </div>
                    <div>
                      <label className="block text-slate-600 mb-1">满分</label>
                      <input
                        type="number"
                        step={0.5}
                        min={0}
                        value={selectedSubj.max_score}
                        onChange={(e) => {
                          const sc = Math.max(0, Number(e.target.value) || 0)
                          setSubjectiveRegions((prev) =>
                            prev.map((s) => (s.id === selectedSubj.id ? { ...s, max_score: sc } : s)),
                          )
                          setAnswerKey((prev) =>
                            prev.map((k) => (k.question_no === selectedSubj.question_no ? { ...k, score: sc } : k)),
                          )
                        }}
                        className="w-full rounded-lg border border-slate-300 px-2 py-1.5"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="block text-slate-600 mb-1">题型</label>
                    <select
                      value={selectedSubj.question_type}
                      onChange={(e) => {
                        const qt = e.target.value as 'blank' | 'subjective'
                        setSubjectiveRegions((prev) =>
                          prev.map((s) => (s.id === selectedSubj.id ? { ...s, question_type: qt } : s)),
                        )
                      }}
                      className="w-full rounded-lg border border-slate-300 px-2 py-1.5 bg-white"
                    >
                      <option value="subjective">材料简答 / 读图作答</option>
                      <option value="blank">填空题</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-slate-600 mb-1">标准答案 / 参考要点</label>
                    <textarea
                      rows={2}
                      value={selectedSubj.answer}
                      onChange={(e) => {
                        const val = e.target.value
                        setSubjectiveRegions((prev) =>
                          prev.map((s) => (s.id === selectedSubj.id ? { ...s, answer: val } : s)),
                        )
                        setAnswerKey((prev) =>
                          prev.map((k) => (k.question_no === selectedSubj.question_no ? { ...k, answer: val } : k)),
                        )
                      }}
                      placeholder="输入采分参考答案（留空则由AI结合题干评估）"
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                    />
                  </div>
                  <div>
                    <label className="block text-slate-600 mb-1">评分采分点说明（可选）</label>
                    <input
                      value={selectedSubj.rubric}
                      onChange={(e) => {
                        const val = e.target.value
                        setSubjectiveRegions((prev) =>
                          prev.map((s) => (s.id === selectedSubj.id ? { ...s, rubric: val } : s)),
                        )
                        setAnswerKey((prev) =>
                          prev.map((k) => (k.question_no === selectedSubj.question_no ? { ...k, rubric: val } : k)),
                        )
                      }}
                      placeholder="例：核心思想6分，意义8分"
                      className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setSubjectiveRegions((prev) => prev.filter((s) => s.id !== selectedSubj.id))
                      setSelectedId(null)
                    }}
                    className="px-3 py-1.5 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 border border-rose-200 font-medium"
                  >
                    删除此非选择题区
                  </button>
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
                  在左侧空白卷上拖拽框选「涂卡题块」「考号涂卡区」「姓名手写区」「非选择题区」，或点击已有方框调整参数。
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
                    const isChoice = !item.question_type || item.question_type === 'choice'
                    if (!isChoice) {
                      return (
                        <div key={item.question_no} className="px-3 py-2 text-xs space-y-1 bg-purple-50/40">
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-purple-900">
                              Q{item.question_label || item.question_no}（非选择）
                            </span>
                            <div className="flex items-center gap-1">
                              <input
                                type="number"
                                step="0.5"
                                min="0"
                                value={item.score}
                                onChange={(e) => {
                                  const sc = Math.max(0, Number(e.target.value) || 0)
                                  setAnswerKey((prev) =>
                                    prev.map((k) => (k.question_no === item.question_no ? { ...k, score: sc } : k)),
                                  )
                                  setSubjectiveRegions((prev) =>
                                    prev.map((s) => (s.question_no === item.question_no ? { ...s, max_score: sc } : s)),
                                  )
                                }}
                                className="w-12 rounded border border-slate-200 px-1.5 py-0.5 text-center bg-white"
                              />
                              <span className="text-slate-400">分</span>
                            </div>
                          </div>
                          <input
                            value={item.answer}
                            onChange={(e) => {
                              const val = e.target.value
                              setAnswerKey((prev) =>
                                prev.map((k) => (k.question_no === item.question_no ? { ...k, answer: val } : k)),
                              )
                              setSubjectiveRegions((prev) =>
                                prev.map((s) => (s.question_no === item.question_no ? { ...s, answer: val } : s)),
                              )
                            }}
                            placeholder="参考答案 / 采分点..."
                            className="w-full rounded border border-purple-200 px-2 py-1 bg-white"
                          />
                        </div>
                      )
                    }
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
      {designerOpen && (
        <SheetDesignerModal
          targetExam={activeExam}
          onClose={() => setDesignerOpen(false)}
          onSaved={(saved) => {
            setDesignerOpen(false)
            setActiveExam(saved)
            setTitle(saved.title)
            setSubject(saved.subject)
            setBlocks(saved.blocks || [])
            setIdBlocks(saved.id_blocks || [])
            setNameRegions(saved.name_regions || [])
            setSubjectiveRegions(saved.subjective_regions || [])
            setAnswerKey(saved.answer_key || [])
            setSelectedId(saved.blocks?.[0]?.id || saved.id_blocks?.[0]?.id || null)
            setSaveNotice('自定义答题卡已应用并完成自动标定')
          }}
        />
      )}
      {previewResult && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setPreviewResult(null)
          }}
        >
          <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden">
            <div className="px-5 py-3 border-b border-slate-200 flex items-center justify-between bg-slate-50">
              <div>
                <h3 className="text-sm font-bold text-slate-900">当前框选试判预览（去红通道 + 内掩码自校准）</h3>
                <p className="text-xs text-slate-500">
                  {previewResult.id_read_result?.student_no
                    ? `识别考号：${previewResult.id_read_result.student_no} · `
                    : ''}
                  共读取 {previewResult.answers.length} 道客观题，请检查框体是否准确对齐第 1 题及各选项中心
                </p>
              </div>
              <button onClick={() => setPreviewResult(null)} className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200">
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="flex-1 overflow-hidden grid grid-cols-1 lg:grid-cols-12">
              <div className="lg:col-span-8 bg-slate-200/70 overflow-auto p-4 flex justify-center">
                <img src={previewResult.preview_image_data_url} alt="试判预览图" className="max-w-full h-auto rounded-lg shadow bg-white" />
              </div>
              <div className="lg:col-span-4 overflow-y-auto p-4 space-y-2 border-l border-slate-200 text-xs">
                {previewResult.id_read_result?.student_no && (
                  <div className="p-2.5 rounded-lg bg-sky-50 border border-sky-200 text-sky-900 font-semibold">
                    考号涂卡识别：{previewResult.id_read_result.student_no}
                  </div>
                )}
                <div className="divide-y divide-slate-100 border border-slate-200 rounded-lg">
                  {previewResult.answers.map((a) => (
                    <div key={a.question_no} className="px-3 py-1.5 flex items-center justify-between">
                      <span className="font-bold text-slate-700">第 {a.question_no} 题</span>
                      <span className={`font-mono font-bold ${a.selected ? 'text-emerald-700' : 'text-amber-600'}`}>
                        识别: {a.selected || '未涂'}
                      </span>
                      <span className="text-slate-400">标答: {a.standard_answer || '-'}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
