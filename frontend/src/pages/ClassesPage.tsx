import React, { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, ClipboardPaste, FileSpreadsheet, Plus, Trash2, UserPlus, Users } from 'lucide-react'
import { api } from '../api'
import type { ClassItem, StudentItem } from '../types'
import { getDuplicateNameMap } from '../utils/rosterWarnings'

export const ClassesPage: React.FC = () => {
  const [classes, setClasses] = useState<ClassItem[]>([])
  const [activeClassId, setActiveClassId] = useState<number | null>(null)
  const [students, setStudents] = useState<StudentItem[]>([])
  const [newClassName, setNewClassName] = useState('')
  const [newClassGrade, setNewClassGrade] = useState('')
  const [newStuNo, setNewStuNo] = useState('')
  const [newStuName, setNewStuName] = useState('')
  const [showPasteModal, setShowPasteModal] = useState(false)
  const [pasteText, setPasteText] = useState('')
  const [notice, setNotice] = useState('')

  const loadClasses = async (selectId?: number) => {
    const list = await api.listClasses()
    setClasses(list)
    if (selectId) {
      setActiveClassId(selectId)
    } else if (list.length > 0 && !activeClassId) {
      setActiveClassId(list[0].id)
    } else if (list.length === 0) {
      setActiveClassId(null)
    }
  }

  const loadStudents = async (cid: number): Promise<StudentItem[]> => {
    const list = await api.listStudents(cid)
    setStudents(list)
    return list
  }

  useEffect(() => {
    loadClasses()
  }, [])

  useEffect(() => {
    if (activeClassId !== null) {
      loadStudents(activeClassId)
    } else {
      setStudents([])
    }
  }, [activeClassId])

  const handleCreateClass = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newClassName.trim()) return
    const created = await api.createClass(newClassName.trim(), newClassGrade.trim())
    setNewClassName('')
    setNewClassGrade('')
    await loadClasses(created.id)
  }

  const handleDeleteClass = async (id: number) => {
    if (!window.confirm('删除班级会同步移除该班级的花名册及关联批阅批次，确认删除？')) return
    await api.deleteClass(id)
    if (activeClassId === id) setActiveClassId(null)
    await loadClasses()
  }

  const handleAddStudent = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activeClassId || !newStuName.trim()) return
    await api.addStudent(activeClassId, newStuNo.trim(), newStuName.trim())
    setNewStuNo('')
    setNewStuName('')
    await Promise.all([loadStudents(activeClassId), loadClasses(activeClassId)])
  }

  const handleDeleteStudent = async (sid: number) => {
    if (!activeClassId) return
    await api.deleteStudent(sid)
    await Promise.all([loadStudents(activeClassId), loadClasses(activeClassId)])
  }

  const dupNameMap = useMemo(() => getDuplicateNameMap(students), [students])

  const formatImportNotice = (prefix: string, list: StudentItem[]) => {
    const dups = getDuplicateNameMap(list)
    if (dups.size === 0) return prefix
    const names = Array.from(dups.keys()).slice(0, 5).join('、')
    return `${prefix}（检测到同班重名：${names}，建议补全区分学号）`
  }

  const handlePasteImport = async () => {
    if (!activeClassId || !pasteText.trim()) return
    const res = await api.importStudentsText(activeClassId, pasteText)
    setShowPasteModal(false)
    setPasteText('')
    const [updatedList] = await Promise.all([loadStudents(activeClassId), loadClasses(activeClassId)])
    setNotice(formatImportNotice(`成功导入 ${res.imported} 名学生`, updatedList))
  }

  const handleFileImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !activeClassId) return
    try {
      const res = await api.importStudentsFile(activeClassId, file)
      const [updatedList] = await Promise.all([loadStudents(activeClassId), loadClasses(activeClassId)])
      setNotice(formatImportNotice(`从文件成功导入 ${res.imported} 名学生`, updatedList))
    } catch (err: any) {
      setNotice(err.message || '导入失败')
    } finally {
      e.target.value = ''
    }
  }

  const activeClass = classes.find((c) => c.id === activeClassId) || null

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-900">班级与花名册管理</h1>
          <p className="text-xs text-slate-500 mt-0.5">一次导入班级名单，每次新建测验批阅可无限次复用并自动核对缺交名单。</p>
        </div>
        {notice && (
          <div className="px-3 py-1.5 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-medium">
            {notice}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left: Class List */}
        <div className="lg:col-span-4 space-y-4">
          <form onSubmit={handleCreateClass} className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
            <div className="text-sm font-semibold text-slate-800">新建班级</div>
            <input
              type="text"
              value={newClassName}
              onChange={(e) => setNewClassName(e.target.value)}
              placeholder="班级名称（如：高一1班）"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <div className="flex gap-2">
              <input
                type="text"
                value={newClassGrade}
                onChange={(e) => setNewClassGrade(e.target.value)}
                placeholder="年级/备注（可选）"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <button
                type="submit"
                className="inline-flex items-center gap-1 px-4 py-2 rounded-lg bg-emerald-600 text-white text-sm font-medium hover:bg-emerald-700"
              >
                <Plus className="w-4 h-4" />
                添加
              </button>
            </div>
          </form>

          <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
            <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 text-xs font-semibold text-slate-600">
              全部班级（{classes.length}）
            </div>
            {classes.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-400">暂无班级，请先在上方创建一个班级</div>
            ) : (
              <div className="divide-y divide-slate-100">
                {classes.map((c) => (
                  <div
                    key={c.id}
                    onClick={() => setActiveClassId(c.id)}
                    className={`flex items-center justify-between px-4 py-3 cursor-pointer transition ${
                      c.id === activeClassId ? 'bg-emerald-50 text-emerald-900' : 'hover:bg-slate-50'
                    }`}
                  >
                    <div>
                      <div className="font-medium text-sm">{c.name}</div>
                      <div className="text-xs text-slate-500">
                        {c.grade ? `${c.grade} · ` : ''}
                        {c.student_count} 名学生
                      </div>
                    </div>
                    <button
                      onClick={(e) => {
                        e.stopPropagation()
                        handleDeleteClass(c.id)
                      }}
                      className="p-1.5 rounded text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                      title="删除班级"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Right: Student Roster */}
        <div className="lg:col-span-8">
          {!activeClass ? (
            <div className="bg-white rounded-xl border border-slate-200 p-12 text-center text-slate-400 text-sm">
              <Users className="w-10 h-10 mx-auto mb-2 text-slate-300" />
              请在左侧选择或创建一个班级以管理学生花名册
            </div>
          ) : (
            <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 border-b border-slate-200 bg-slate-50">
                <div>
                  <h2 className="font-bold text-slate-900">{activeClass.name} · 花名册</h2>
                  <div className="text-xs text-slate-500">共 {students.length} 名学生</div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={() => setShowPasteModal(true)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-slate-300 hover:bg-slate-100 text-xs font-medium text-slate-700"
                  >
                    <ClipboardPaste className="w-3.5 h-3.5" />
                    粘贴名单导入
                  </button>
                  <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-xs font-medium text-white cursor-pointer">
                    <FileSpreadsheet className="w-3.5 h-3.5" />
                    Excel / CSV 导入
                    <input type="file" accept=".xlsx,.xlsm,.csv" onChange={handleFileImport} className="hidden" />
                  </label>
                </div>
              </div>

              {/* Quick Single Add */}
              <form onSubmit={handleAddStudent} className="flex flex-wrap gap-2 px-5 py-3 border-b border-slate-100 bg-white">
                <input
                  type="text"
                  value={newStuNo}
                  onChange={(e) => setNewStuNo(e.target.value)}
                  placeholder="学号 / 座位号（可选）"
                  className="w-40 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                />
                <input
                  type="text"
                  value={newStuName}
                  onChange={(e) => setNewStuName(e.target.value)}
                  placeholder="学生姓名"
                  className="flex-1 min-w-[140px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
                />
                <button
                  type="submit"
                  className="inline-flex items-center gap-1 px-4 py-1.5 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800"
                >
                  <UserPlus className="w-4 h-4" />
                  添加学生
                </button>
              </form>

              {dupNameMap.size > 0 && (
                <div className="mx-5 mt-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900 flex items-start gap-2.5">
                  <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                  <div className="space-y-1">
                    <div className="font-semibold">
                      检测到同班重名学生（{Array.from(dupNameMap.entries()).map(([nm, list]) => `${nm} ${list.length}人`).join('、')}）
                    </div>
                    <div className="text-amber-800">
                      批阅时若卷面未写学号/座位号，系统会强制拦截并要求人工核对；建议为重名学生补全唯一学号以便自动区分。
                    </div>
                  </div>
                </div>
              )}

              {students.length === 0 ? (
                <div className="p-10 text-center text-sm text-slate-400">
                  暂无学生名单，可直接点击右上角「粘贴名单导入」或「Excel / CSV 导入」
                </div>
              ) : (
                <div className="overflow-x-auto max-h-[56vh] overflow-y-auto">
                  <table className="w-full text-sm text-left">
                    <thead className="bg-slate-50 text-xs text-slate-600 border-b border-slate-200 sticky top-0">
                      <tr>
                        <th className="px-5 py-2.5 w-16">序号</th>
                        <th className="px-5 py-2.5">学号 / 考号</th>
                        <th className="px-5 py-2.5">姓名</th>
                        <th className="px-5 py-2.5 text-right">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {students.map((stu, idx) => {
                        const samePeers = dupNameMap.get(stu.name.trim()) || []
                        const isDupName = samePeers.length > 1
                        const stuNoClean = (stu.student_no || '').trim()
                        const hasDupNo =
                          isDupName &&
                          Boolean(stuNoClean) &&
                          samePeers.filter((p) => (p.student_no || '').trim() === stuNoClean).length > 1
                        return (
                          <tr key={stu.id} className="hover:bg-slate-50">
                            <td className="px-5 py-2 text-slate-400 text-xs">{idx + 1}</td>
                            <td className="px-5 py-2 font-mono text-slate-700">
                              <span>{stu.student_no || '-'}</span>
                              {isDupName && !stuNoClean && (
                                <span className="ml-2 px-1.5 py-0.5 rounded bg-rose-100 text-rose-700 font-sans text-[11px] font-medium">
                                  缺学号
                                </span>
                              )}
                              {hasDupNo && (
                                <span className="ml-2 px-1.5 py-0.5 rounded bg-rose-100 text-rose-700 font-sans text-[11px] font-medium">
                                  学号重复
                                </span>
                              )}
                            </td>
                            <td className="px-5 py-2 font-medium text-slate-900">
                              <span>{stu.name}</span>
                              {isDupName && (
                                <span className="ml-2 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 border border-amber-200 text-[11px] font-medium">
                                  重名 ({samePeers.length}人)
                                </span>
                              )}
                            </td>
                            <td className="px-5 py-2 text-right">
                              <button
                                onClick={() => handleDeleteStudent(stu.id)}
                                className="text-xs text-rose-600 hover:underline"
                              >
                                删除
                              </button>
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Paste Modal */}
      {showPasteModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl border border-slate-200 space-y-4">
            <h3 className="font-bold text-slate-900">粘贴名单批量导入</h3>
            <p className="text-xs text-slate-500">
              每行一位学生，支持直接从 Excel 复制两列（学号 + 姓名），或每行仅填姓名：
            </p>
            <textarea
              rows={8}
              value={pasteText}
              onChange={(e) => setPasteText(e.target.value)}
              placeholder={'202601 张三\n202602 李四\n202603 王五'}
              className="w-full rounded-xl border border-slate-300 p-3 text-sm font-mono"
            />
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setShowPasteModal(false)}
                className="px-4 py-2 rounded-lg text-sm text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                onClick={handlePasteImport}
                className="px-4 py-2 rounded-lg bg-emerald-600 text-white text-sm font-medium hover:bg-emerald-700"
              >
                确认导入
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
