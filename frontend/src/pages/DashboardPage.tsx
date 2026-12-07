import React, { useEffect, useState } from 'react'
import { ArrowRight, BookOpenCheck, FilePlus2, Plus, Trash2, Users } from 'lucide-react'
import { api } from '../api'
import type { ClassItem, ExamItem, SessionItem } from '../types'

interface Props {
  navigate: (path: string) => void
}

export const DashboardPage: React.FC<Props> = ({ navigate }) => {
  const [sessions, setSessions] = useState<SessionItem[]>([])
  const [exams, setExams] = useState<ExamItem[]>([])
  const [classes, setClasses] = useState<ClassItem[]>([])
  const [showNewModal, setShowNewModal] = useState(false)
  const [selectedExamId, setSelectedExamId] = useState<string>('')
  const [selectedClassId, setSelectedClassId] = useState<string>('')
  const [sessionTitle, setSessionTitle] = useState('')
  const [aiMode, setAiMode] = useState('inherit')
  const [loading, setLoading] = useState(true)
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState('')

  const loadAll = async () => {
    setLoading(true)
    try {
      const [s, e, c] = await Promise.all([api.listSessions(), api.listExams(), api.listClasses()])
      setSessions(s)
      setExams(e)
      setClasses(c)
      if (e.length > 0 && !selectedExamId) setSelectedExamId(String(e[0].id))
      if (c.length > 0 && !selectedClassId) setSelectedClassId(String(c[0].id))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  const handleCreateSession = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedExamId || !selectedClassId) {
      setError('请先选择测验模板和目标班级')
      return
    }
    setCreating(true)
    setError('')
    try {
      const created = await api.createSession(
        Number(selectedExamId),
        Number(selectedClassId),
        sessionTitle.trim() || undefined,
        aiMode,
      )
      setShowNewModal(false)
      navigate(`/sessions/${created.id}`)
    } catch (err: any) {
      setError(err.message || '创建失败')
    } finally {
      setCreating(false)
    }
  }

  const handleDeleteSession = async (e: React.MouseEvent, id: number) => {
    e.stopPropagation()
    if (!window.confirm('确定删除这次批阅批次及其所有已批阅试卷吗？')) return
    await api.deleteSession(id)
    setSessions((prev) => prev.filter((s) => s.id !== id))
  }

  return (
    <div className="space-y-8">
      {/* Welcome / Quick Actions */}
      <div className="bg-gradient-to-br from-emerald-700 via-emerald-800 to-slate-900 rounded-2xl p-6 sm:p-8 text-white shadow-md">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">答题卡自动批阅工作台</h1>
            <p className="text-emerald-100 text-sm mt-1.5 max-w-2xl">
              上传空白卷快速框选涂卡区与姓名区，支持电脑批量导入图片 / 多页 PDF，或同一 Wi-Fi 下手机扫码连拍传图自动判分。
            </p>
          </div>
          <button
            onClick={() => setShowNewModal(true)}
            className="inline-flex items-center justify-center gap-2 px-5 py-3 rounded-xl bg-white text-emerald-900 font-semibold text-sm hover:bg-emerald-50 shadow-sm shrink-0 transition"
          >
            <Plus className="w-4 h-4" />
            开始新一批阅卷
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-6">
          <button
            onClick={() => navigate('/classes')}
            className="flex items-center justify-between bg-white/10 hover:bg-white/15 rounded-xl px-4 py-3 text-left transition"
          >
            <div className="flex items-center gap-3">
              <Users className="w-5 h-5 text-emerald-200" />
              <div>
                <div className="text-sm font-semibold">1. 班级与花名册</div>
                <div className="text-xs text-emerald-200">已有 {classes.length} 个班级</div>
              </div>
            </div>
            <ArrowRight className="w-4 h-4 text-emerald-200" />
          </button>

          <button
            onClick={() => navigate('/exams')}
            className="flex items-center justify-between bg-white/10 hover:bg-white/15 rounded-xl px-4 py-3 text-left transition"
          >
            <div className="flex items-center gap-3">
              <FilePlus2 className="w-5 h-5 text-emerald-200" />
              <div>
                <div className="text-sm font-semibold">2. 测验模板与答案</div>
                <div className="text-xs text-emerald-200">已有 {exams.length} 套模板</div>
              </div>
            </div>
            <ArrowRight className="w-4 h-4 text-emerald-200" />
          </button>

          <button
            onClick={() => setShowNewModal(true)}
            className="flex items-center justify-between bg-white/10 hover:bg-white/15 rounded-xl px-4 py-3 text-left transition"
          >
            <div className="flex items-center gap-3">
              <BookOpenCheck className="w-5 h-5 text-emerald-200" />
              <div>
                <div className="text-sm font-semibold">3. 上传批阅与分析</div>
                <div className="text-xs text-emerald-200">累计 {sessions.length} 次批阅</div>
              </div>
            </div>
            <ArrowRight className="w-4 h-4 text-emerald-200" />
          </button>
        </div>
      </div>

      {/* Recent Sessions */}
      <div>
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-bold text-slate-900">历史批阅记录</h2>
          <button
            onClick={() => setShowNewModal(true)}
            className="text-sm font-medium text-emerald-700 hover:text-emerald-900"
          >
            + 新建批阅批次
          </button>
        </div>

        {loading ? (
          <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-400">
            加载中...
          </div>
        ) : sessions.length === 0 ? (
          <div className="bg-white rounded-xl border border-slate-200 p-10 text-center space-y-3">
            <p className="text-slate-600 font-medium">还没有任何批阅记录</p>
            <p className="text-xs text-slate-400">
              建议先去「班级管理」导入学生名单，再去「测验模板」框选一份空白答题卡，然后即可开始批阅。
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {sessions.map((s) => (
              <div
                key={s.id}
                onClick={() => navigate(`/sessions/${s.id}`)}
                className="bg-white rounded-xl border border-slate-200 hover:border-emerald-400 hover:shadow-md p-5 cursor-pointer transition flex flex-col justify-between"
              >
                <div>
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="font-semibold text-slate-900 line-clamp-1">{s.title}</h3>
                    <button
                      onClick={(e) => handleDeleteSession(e, s.id)}
                      className="p-1 rounded text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                      title="删除批次"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                  <div className="text-xs text-slate-500 mt-1">
                    {s.class_name} · {s.exam_title}
                  </div>
                </div>

                <div className="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between text-xs">
                  <div className="flex items-center gap-3">
                    <span className="text-slate-600">
                      已批 <strong className="text-slate-900">{s.submission_count}</strong> 份
                    </span>
                    <span className="text-slate-600">
                      均分 <strong className="text-emerald-700">{s.avg_score}</strong>
                    </span>
                  </div>
                  {s.needs_review_count > 0 ? (
                    <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 font-medium">
                      待复核 {s.needs_review_count}
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-medium">
                      全部已确认
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Create Session Modal */}
      {showNewModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl border border-slate-200">
            <h3 className="text-lg font-bold text-slate-900 mb-4">新建批阅批次</h3>
            <form onSubmit={handleCreateSession} className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">选择测验模板</label>
                {exams.length === 0 ? (
                  <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2.5">
                    暂无测验模板，请先前往「测验模板」创建并框选空白卷。
                  </div>
                ) : (
                  <select
                    value={selectedExamId}
                    onChange={(e) => setSelectedExamId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    {exams.map((ex) => (
                      <option key={ex.id} value={ex.id}>
                        {ex.title}（{ex.answer_key.length} 题 / {ex.total_score} 分）
                      </option>
                    ))}
                  </select>
                )}
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">选择批阅班级</label>
                {classes.length === 0 ? (
                  <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2.5">
                    暂无班级，请先前往「班级管理」创建班级并导入花名册。
                  </div>
                ) : (
                  <select
                    value={selectedClassId}
                    onChange={(e) => setSelectedClassId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  >
                    {classes.map((cl) => (
                      <option key={cl.id} value={cl.id}>
                        {cl.name}（{cl.student_count} 人）
                      </option>
                    ))}
                  </select>
                )}
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">批次名称（可选，留空自动生成）</label>
                <input
                  type="text"
                  value={sessionTitle}
                  onChange={(e) => setSessionTitle(e.target.value)}
                  placeholder="例如：高一1班 第3周历史小测"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">AI 辅助校验策略</label>
                <select
                  value={aiMode}
                  onChange={(e) => setAiMode(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="inherit">跟随系统设置（推荐）</option>
                  <option value="smart">智能省流（AI 识姓名 + 疑难题仲裁）</option>
                  <option value="full_cross_check">全卷双引擎交叉校验（需已配 API Key）</option>
                </select>
              </div>

              {error && <div className="text-xs text-rose-600">{error}</div>}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNewModal(false)}
                  className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={creating || exams.length === 0 || classes.length === 0}
                  className="px-4 py-2 rounded-lg bg-emerald-600 text-white text-sm font-medium hover:bg-emerald-700 disabled:opacity-40"
                >
                  {creating ? '创建中...' : '创建并进入批阅'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
