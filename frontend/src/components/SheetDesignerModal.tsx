import React, { useEffect, useMemo, useState } from 'react'
import { Download, Plus, Printer, Save, Sparkles, Trash2, X } from 'lucide-react'
import { api } from '../api'
import type { ExamItem, SheetDesignerConfig } from '../types'
import { DESIGNER_PRESETS, renderCustomAnswerSheet } from '../utils/sheetDesigner'

interface Props {
  targetExam?: ExamItem | null
  initialConfig?: SheetDesignerConfig | null
  onClose: () => void
  onSaved: (exam: ExamItem) => void
}

export const SheetDesignerModal: React.FC<Props> = ({ targetExam, initialConfig, onClose, onSaved }) => {
  const [cfg, setCfg] = useState<SheetDesignerConfig>(() =>
    JSON.parse(JSON.stringify(initialConfig || DESIGNER_PRESETS[0].config)),
  )
  const [parsing, setParsing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    if (initialConfig) {
      setCfg(JSON.parse(JSON.stringify(initialConfig)))
    }
  }, [initialConfig])

  const rendered = useMemo(() => renderCustomAnswerSheet(cfg), [cfg])

  const handleCloneFromPhoto = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setParsing(true)
    setNotice('')
    try {
      const res = await api.parseSheetDesign(file)
      if (res.config) {
        setCfg(res.config)
        setNotice(res.message || '已根据上传答题卡生成可自定义版面')
      }
    } catch (err: any) {
      setNotice(`照图解析失败：${err.message}`)
    } finally {
      setParsing(false)
      e.target.value = ''
    }
  }

  const handleDownloadPng = () => {
    rendered.canvas.toBlob((blob) => {
      if (!blob) return
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${(cfg.title || '自定义答题卡').trim()}.png`
      a.click()
      URL.revokeObjectURL(url)
    }, 'image/png')
  }

  const handlePrint = () => {
    const win = window.open('', '_blank', 'width=900,height=1100')
    if (!win) return
    win.document.write(`
      <!doctype html>
      <html>
        <head>
          <meta charset="utf-8" />
          <title>${cfg.title || '打印答题卡'}</title>
          <style>
            @page { size: A4 portrait; margin: 0; }
            body { margin: 0; display: flex; justify-content: center; background: #fff; }
            img { width: 100%; max-width: 210mm; height: auto; display: block; }
          </style>
        </head>
        <body>
          <img src="${rendered.dataUrl}" onload="setTimeout(() => { window.print(); }, 150);" />
        </body>
      </html>
    `)
    win.document.close()
  }

  const handleSaveAsTemplate = async () => {
    setSaving(true)
    setNotice('')
    try {
      const blob = await new Promise<Blob | null>((resolve) => rendered.canvas.toBlob(resolve, 'image/png'))
      if (!blob) throw new Error('生成答题卡图片失败')
      const pngFile = new File([blob], `${(cfg.title || 'custom_sheet').trim()}.png`, { type: 'image/png' })

      let examId = targetExam?.id
      if (!examId) {
        const created = await api.createExam(cfg.title.trim() || '自定义答题卡', cfg.subject.trim(), 'omr')
        examId = created.id
      }

      await api.uploadBlankSheet(examId, pngFile)
      const updated = await api.updateExam(examId, {
        title: cfg.title.trim() || '自定义答题卡',
        subject: cfg.subject.trim(),
        exam_mode: 'omr',
        blocks: rendered.blocks,
        id_blocks: rendered.id_blocks,
        name_regions: rendered.name_regions,
        subjective_regions: rendered.subjective_regions,
        answer_key: rendered.answer_key,
      })
      onSaved(updated)
    } catch (err: any) {
      setNotice(`保存失败：${err.message}`)
    } finally {
      setSaving(false)
    }
  }

  const addChoiceGroup = () => {
    const last = cfg.choice_groups[cfg.choice_groups.length - 1]
    const nextQ = last ? last.start_q + last.question_count : 1
    setCfg((prev) => ({
      ...prev,
      choice_groups: [
        ...prev.choice_groups,
        { start_q: nextQ, question_count: 5, option_count: 4, score_per_q: 2 },
      ],
    }))
  }

  const addSubjectiveItem = () => {
    const maxChoiceQ = cfg.choice_groups.reduce((m, g) => Math.max(m, g.start_q + g.question_count - 1), 0)
    const maxSubjQ = cfg.subjective_items.reduce((m, s) => Math.max(m, s.question_no), maxChoiceQ)
    const nextQ = maxSubjQ + 1
    setCfg((prev) => ({
      ...prev,
      subjective_items: [
        ...prev.subjective_items,
        {
          question_no: nextQ,
          question_label: String(nextQ),
          question_type: 'subjective',
          max_score: 6,
          lines: 4,
          box_height: 0,
          prompt_hint: '答：',
        },
      ],
    }))
  }

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-6xl max-h-[92vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3 bg-slate-50">
          <div>
            <h2 className="text-base font-bold text-slate-900">自定义答题卡设计器（自动标定 · 可打印 · 支持照图生成）</h2>
            <p className="text-xs text-slate-500">支持任意分栏选择题、圆圈/方框样式、考号涂卡区与非选择题作答区，保存即完成框选标定</p>
          </div>
          <div className="flex items-center gap-2">
            <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-purple-600 hover:bg-purple-700 text-white text-xs font-semibold cursor-pointer shadow-xs">
              <Sparkles className="w-3.5 h-3.5" />
              {parsing ? '正在分析样卷排版...' : '📷 照图生成（上传旧答题卡）'}
              <input type="file" accept="image/*,.pdf" disabled={parsing} onChange={handleCloneFromPhoto} className="hidden" />
            </label>
            <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200">
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-hidden grid grid-cols-1 lg:grid-cols-12">
          {/* Left Controls */}
          <div className="lg:col-span-5 overflow-y-auto p-4 space-y-4 border-r border-slate-200 bg-white text-xs">
            {notice && (
              <div className="p-2.5 rounded-lg bg-purple-50 border border-purple-200 text-purple-900 font-medium">
                {notice}
              </div>
            )}

            {/* Presets */}
            <div>
              <div className="font-semibold text-slate-700 mb-1.5">快速模板预设</div>
              <div className="flex flex-wrap gap-1.5">
                {DESIGNER_PRESETS.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => setCfg(JSON.parse(JSON.stringify(p.config)))}
                    className="px-2.5 py-1 rounded-lg border border-slate-200 hover:border-emerald-500 hover:bg-emerald-50 text-slate-700 transition"
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Basic Settings */}
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-2.5">
              <div className="font-semibold text-slate-800">1. 卡面样式与表头信息</div>
              <div className="grid grid-cols-3 gap-2">
                <div className="col-span-2">
                  <label className="block text-slate-600 mb-1">试卷标题</label>
                  <input
                    value={cfg.title}
                    onChange={(e) => setCfg((p) => ({ ...p, title: e.target.value }))}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">学科</label>
                  <input
                    value={cfg.subject}
                    onChange={(e) => setCfg((p) => ({ ...p, subject: e.target.value }))}
                    placeholder="历史"
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white"
                  />
                </div>
              </div>
              <div>
                <label className="block text-slate-600 mb-1">填涂提示语</label>
                <input
                  value={cfg.subtitle}
                  onChange={(e) => setCfg((p) => ({ ...p, subtitle: e.target.value }))}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white"
                />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="block text-slate-600 mb-1">配色主题</label>
                  <select
                    value={cfg.theme}
                    onChange={(e) => setCfg((p) => ({ ...p, theme: e.target.value as 'red' | 'bw' }))}
                    className="w-full rounded-lg border border-slate-300 px-2 py-1.5 bg-white"
                  >
                    <option value="bw">黑白简洁风</option>
                    <option value="red">红卡抗蓝笔</option>
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">涂卡形状</label>
                  <select
                    value={cfg.bubble_shape}
                    onChange={(e) => setCfg((p) => ({ ...p, bubble_shape: e.target.value as 'circle' | 'rect' }))}
                    className="w-full rounded-lg border border-slate-300 px-2 py-1.5 bg-white"
                  >
                    <option value="circle">圆圈 ○</option>
                    <option value="rect">方框 [ ]</option>
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">考号涂卡位数</label>
                  <input
                    type="number"
                    min={0}
                    max={12}
                    value={cfg.id_digits}
                    onChange={(e) => setCfg((p) => ({ ...p, id_digits: Math.max(0, Math.min(12, Number(e.target.value) || 0)) }))}
                    className="w-full rounded-lg border border-slate-300 px-2 py-1.5 bg-white"
                  />
                </div>
              </div>
              <div className="flex items-center justify-between gap-2 pt-0.5">
                <div className="flex-1">
                  <label className="block text-slate-600 mb-1">表头手写字段（逗号分隔）</label>
                  <input
                    value={cfg.header_fields.join('，')}
                    onChange={(e) =>
                      setCfg((p) => ({
                        ...p,
                        header_fields: e.target.value
                          .split(/[,，\s]+/)
                          .map((s) => s.trim())
                          .filter(Boolean),
                      }))
                    }
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1 bg-white"
                  />
                </div>
                <label className="flex items-center gap-1.5 pt-4 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={cfg.show_fiducials}
                    onChange={(e) => setCfg((p) => ({ ...p, show_fiducials: e.target.checked }))}
                  />
                  <span>四角定位黑标</span>
                </label>
              </div>
            </div>

            {/* Choice Groups */}
            <div className="p-3 rounded-xl bg-emerald-50/50 border border-emerald-200 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-emerald-950">2. 选择题分栏区块</span>
                <button
                  type="button"
                  onClick={addChoiceGroup}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-600 text-white font-medium hover:bg-emerald-700"
                >
                  <Plus className="w-3.5 h-3.5" />
                  新增一栏
                </button>
              </div>
              {cfg.choice_groups.map((grp, idx) => (
                <div key={idx} className="grid grid-cols-5 gap-1.5 items-end bg-white p-2 rounded-lg border border-emerald-100">
                  <div>
                    <label className="block text-[10px] text-slate-500">起始题号</label>
                    <input
                      type="number"
                      min={1}
                      value={grp.start_q}
                      onChange={(e) =>
                        setCfg((p) => ({
                          ...p,
                          choice_groups: p.choice_groups.map((g, i) =>
                            i === idx ? { ...g, start_q: Math.max(1, Number(e.target.value) || 1) } : g,
                          ),
                        }))
                      }
                      className="w-full rounded border border-slate-300 px-1.5 py-1"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] text-slate-500">题数</label>
                    <input
                      type="number"
                      min={1}
                      max={60}
                      value={grp.question_count}
                      onChange={(e) =>
                        setCfg((p) => ({
                          ...p,
                          choice_groups: p.choice_groups.map((g, i) =>
                            i === idx ? { ...g, question_count: Math.max(1, Number(e.target.value) || 1) } : g,
                          ),
                        }))
                      }
                      className="w-full rounded border border-slate-300 px-1.5 py-1"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] text-slate-500">选项数</label>
                    <input
                      type="number"
                      min={2}
                      max={8}
                      value={grp.option_count}
                      onChange={(e) =>
                        setCfg((p) => ({
                          ...p,
                          choice_groups: p.choice_groups.map((g, i) =>
                            i === idx ? { ...g, option_count: Math.max(2, Math.min(8, Number(e.target.value) || 4)) } : g,
                          ),
                        }))
                      }
                      className="w-full rounded border border-slate-300 px-1.5 py-1"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] text-slate-500">每题分值</label>
                    <input
                      type="number"
                      step={0.5}
                      min={0}
                      value={grp.score_per_q}
                      onChange={(e) =>
                        setCfg((p) => ({
                          ...p,
                          choice_groups: p.choice_groups.map((g, i) =>
                            i === idx ? { ...g, score_per_q: Math.max(0, Number(e.target.value) || 0) } : g,
                          ),
                        }))
                      }
                      className="w-full rounded border border-slate-300 px-1.5 py-1"
                    />
                  </div>
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={cfg.choice_groups.length <= 1}
                      onClick={() =>
                        setCfg((p) => ({
                          ...p,
                          choice_groups: p.choice_groups.filter((_, i) => i !== idx),
                        }))
                      }
                      className="p-1.5 text-slate-400 hover:text-rose-600 disabled:opacity-30"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Subjective Section */}
            <div className="p-3 rounded-xl bg-purple-50/50 border border-purple-200 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-purple-950">3. 第Ⅱ卷 · 非选择题作答区（可选）</span>
                <button
                  type="button"
                  onClick={addSubjectiveItem}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-purple-600 text-white font-medium hover:bg-purple-700"
                >
                  <Plus className="w-3.5 h-3.5" />
                  添加主观题区
                </button>
              </div>
              {cfg.subjective_items.length === 0 ? (
                <div className="text-slate-400 text-center py-2">无非选择题区域，仅生成纯机读卡</div>
              ) : (
                cfg.subjective_items.map((item, idx) => (
                  <div key={idx} className="space-y-1.5 bg-white p-2.5 rounded-lg border border-purple-100">
                    <div className="grid grid-cols-5 gap-1.5 items-end">
                      <div>
                        <label className="block text-[10px] text-slate-500">序号</label>
                        <input
                          type="number"
                          min={1}
                          value={item.question_no}
                          onChange={(e) =>
                            setCfg((p) => ({
                              ...p,
                              subjective_items: p.subjective_items.map((s, i) =>
                                i === idx ? { ...s, question_no: Math.max(1, Number(e.target.value) || 1) } : s,
                              ),
                            }))
                          }
                          className="w-full rounded border border-slate-300 px-1.5 py-1"
                        />
                      </div>
                      <div>
                        <label className="block text-[10px] text-slate-500">显示题号</label>
                        <input
                          value={item.question_label}
                          onChange={(e) =>
                            setCfg((p) => ({
                              ...p,
                              subjective_items: p.subjective_items.map((s, i) =>
                                i === idx ? { ...s, question_label: e.target.value } : s,
                              ),
                            }))
                          }
                          className="w-full rounded border border-slate-300 px-1.5 py-1"
                        />
                      </div>
                      <div>
                        <label className="block text-[10px] text-slate-500">满分</label>
                        <input
                          type="number"
                          step={0.5}
                          min={0}
                          value={item.max_score}
                          onChange={(e) =>
                            setCfg((p) => ({
                              ...p,
                              subjective_items: p.subjective_items.map((s, i) =>
                                i === idx ? { ...s, max_score: Math.max(0, Number(e.target.value) || 0) } : s,
                              ),
                            }))
                          }
                          className="w-full rounded border border-slate-300 px-1.5 py-1"
                        />
                      </div>
                      <div>
                        <label className="block text-[10px] text-slate-500">横线数</label>
                        <input
                          type="number"
                          min={0}
                          max={16}
                          value={item.lines}
                          onChange={(e) =>
                            setCfg((p) => ({
                              ...p,
                              subjective_items: p.subjective_items.map((s, i) =>
                                i === idx ? { ...s, lines: Math.max(0, Number(e.target.value) || 0) } : s,
                              ),
                            }))
                          }
                          className="w-full rounded border border-slate-300 px-1.5 py-1"
                        />
                      </div>
                      <div className="flex justify-end">
                        <button
                          type="button"
                          onClick={() =>
                            setCfg((p) => ({
                              ...p,
                              subjective_items: p.subjective_items.filter((_, i) => i !== idx),
                            }))
                          }
                          className="p-1.5 text-slate-400 hover:text-rose-600"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                    <div className="grid grid-cols-3 gap-1.5">
                      <div>
                        <label className="block text-[10px] text-slate-500">空白/作图框高度(px)</label>
                        <input
                          type="number"
                          min={0}
                          max={420}
                          step={20}
                          value={item.box_height}
                          onChange={(e) =>
                            setCfg((p) => ({
                              ...p,
                              subjective_items: p.subjective_items.map((s, i) =>
                                i === idx ? { ...s, box_height: Math.max(0, Number(e.target.value) || 0) } : s,
                              ),
                            }))
                          }
                          className="w-full rounded border border-slate-300 px-1.5 py-1"
                        />
                      </div>
                      <div className="col-span-2">
                        <label className="block text-[10px] text-slate-500">提示前缀（如“答：”或“作图区”）</label>
                        <input
                          value={item.prompt_hint}
                          onChange={(e) =>
                            setCfg((p) => ({
                              ...p,
                              subjective_items: p.subjective_items.map((s, i) =>
                                i === idx ? { ...s, prompt_hint: e.target.value } : s,
                              ),
                            }))
                          }
                          className="w-full rounded border border-slate-300 px-1.5 py-1"
                        />
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Right Live Preview */}
          <div className="lg:col-span-7 bg-slate-200/80 overflow-y-auto p-5 flex flex-col items-center">
            <img
              src={rendered.dataUrl}
              alt="自定义答题卡预览"
              className="w-full max-w-[540px] rounded-lg shadow-lg bg-white"
            />
          </div>
        </div>

        {/* Footer */}
        <div className="px-5 py-3 border-t border-slate-200 bg-slate-50 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleDownloadPng}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-slate-300 hover:bg-slate-100 text-xs font-medium text-slate-700"
            >
              <Download className="w-4 h-4" />
              下载 PNG
            </button>
            <button
              type="button"
              onClick={handlePrint}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-slate-300 hover:bg-slate-100 text-xs font-medium text-slate-700"
            >
              <Printer className="w-4 h-4" />
              直接打印 / 存 PDF
            </button>
          </div>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-medium text-slate-700">
              取消
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={handleSaveAsTemplate}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-xs"
            >
              <Save className="w-4 h-4" />
              {saving ? '正在保存...' : targetExam ? '应用到当前模板' : '保存为新模板并去设答案'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
