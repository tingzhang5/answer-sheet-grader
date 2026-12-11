import React, { useCallback, useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  ArrowLeft,
  Download,
  FileSpreadsheet,
  FolderArchive,
  QrCode,
  Sparkles,
  Upload,
} from 'lucide-react'
import { api } from '../api'
import { AnalyticsPanel } from '../components/AnalyticsPanel'
import { QRUploadModal } from '../components/QRUploadModal'
import { ReviewQueue } from '../components/ReviewQueue'
import { SheetViewerModal } from '../components/SheetViewerModal'
import type { SessionAnalytics, SessionDetailResponse, SubmissionItem } from '../types'
import {
  getDuplicateNameMap,
  getDuplicateSubmissionGroups,
  getStudentSubmissionMap,
  getSubmissionDuplicateInfo,
} from '../utils/rosterWarnings'

interface Props {
  sessionId: number
  navigate: (path: string) => void
}

type TabKey = 'review' | 'all' | 'missing' | 'analytics'

export const SessionPage: React.FC<Props> = ({ sessionId, navigate }) => {
  const [detail, setDetail] = useState<SessionDetailResponse | null>(null)
  const [analytics, setAnalytics] = useState<SessionAnalytics | null>(null)
  const [tab, setTab] = useState<TabKey>('review')
  const [uploading, setUploading] = useState(false)
  const [uploadInfo, setUploadInfo] = useState('')
  const [showQr, setShowQr] = useState(false)
  const [viewerSub, setViewerSub] = useState<SubmissionItem | null>(null)
  const [aiBusy, setAiBusy] = useState(false)

  const loadData = useCallback(async () => {
    const [d, a] = await Promise.all([api.getSessionDetail(sessionId), api.getSessionAnalytics(sessionId)])
    setDetail(d)
    setAnalytics(a)
  }, [sessionId])

  useEffect(() => {
    loadData()
  }, [loadData])

  const handleUploadFiles = async (files: FileList | File[] | null) => {
    if (!files || files.length === 0) return
    const list = Array.from(files)
    setUploading(true)
    setUploadInfo(`正在识别批阅 ${list.length} 个文件...`)
    try {
      const res = await api.uploadSubmissions(sessionId, list)
      await loadData()
      const errMsg = res.errors?.length ? `（部分失败：${res.errors.join('；')}）` : ''
      setUploadInfo(`已完成 ${res.count} 张答题卡识别${errMsg}`)
    } catch (err: any) {
      setUploadInfo(`上传失败：${err.message}`)
    } finally {
      setUploading(false)
    }
  }

  const handleBatchAiReverify = async () => {
    setAiBusy(true)
    setUploadInfo('正在调用视觉大模型对全部试卷进行交叉校验...')
    try {
      const res = await api.reverifySessionAi(sessionId, 'full_cross_check')
      await loadData()
      setUploadInfo(`AI 交叉校验完成，共复核 ${res.count} 份试卷`)
    } catch (err: any) {
      setUploadInfo(`AI 校验失败：${err.message}`)
    } finally {
      setAiBusy(false)
    }
  }

  const handleSubUpdated = (updated: SubmissionItem) => {
    setDetail((prev) =>
      prev
        ? {
            ...prev,
            submissions: prev.submissions.map((s) => (s.id === updated.id ? updated : s)),
          }
        : prev,
    )
    if (viewerSub?.id === updated.id) {
      setViewerSub(updated)
    }
    api.getSessionAnalytics(sessionId).then(setAnalytics)
  }

  const handleSubDeleted = (subId: number) => {
    setDetail((prev) =>
      prev
        ? {
            ...prev,
            submissions: prev.submissions.filter((s) => s.id !== subId),
          }
        : prev,
    )
    api.getSessionAnalytics(sessionId).then(setAnalytics)
  }

  const dupNameMap = useMemo(() => getDuplicateNameMap(detail?.roster || []), [detail?.roster])
  const subMap = useMemo(() => getStudentSubmissionMap(detail?.submissions || []), [detail?.submissions])
  const dupSubGroups = useMemo(
    () => getDuplicateSubmissionGroups(detail?.roster || [], detail?.submissions || []),
    [detail?.roster, detail?.submissions],
  )
  const subById = useMemo(
    () => new Map((detail?.submissions || []).map((s) => [s.id, s])),
    [detail?.submissions],
  )

  if (!detail || !analytics) {
    return <div className="p-10 text-center text-slate-400 text-sm">正在加载批阅工作台...</div>
  }

  const reviewCount = detail.submissions.filter((s) => s.status === 'needs_review').length

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <button
              onClick={() => navigate('/')}
              className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-900 mb-1"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              返回工作台首页
            </button>
            <h1 className="text-xl font-bold text-slate-900">{detail.session.title}</h1>
            <div className="text-xs text-slate-500 mt-1 flex flex-wrap items-center gap-2">
              <span>
                班级：{detail.session.class_name}（{analytics.total_students}人） · 模板：{detail.session.exam_title}（满分{' '}
                {detail.session.total_score} 分）
              </span>
              {detail.session.exam_mode === 'homework_ai' && (
                <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-purple-100 text-purple-800">
                  练习册 / 手写试卷 AI 直批
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-medium cursor-pointer shadow-xs">
              <Upload className="w-4 h-4" />
              {uploading ? '正在识别...' : '上传图片 / 多页 PDF'}
              <input
                type="file"
                multiple
                accept="image/*,.pdf"
                disabled={uploading}
                onChange={(e) => {
                  handleUploadFiles(e.target.files)
                  e.target.value = ''
                }}
                className="hidden"
              />
            </label>

            <button
              onClick={() => setShowQr(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-sm font-medium"
            >
              <QrCode className="w-4 h-4" />
              手机扫码拍照
            </button>

            <button
              onClick={handleBatchAiReverify}
              disabled={aiBusy || detail.submissions.length === 0}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-purple-50 hover:bg-purple-100 text-purple-800 border border-purple-200 text-sm font-medium disabled:opacity-40"
            >
              <Sparkles className="w-4 h-4" />
              {aiBusy ? 'AI 校验中...' : detail.session.exam_mode === 'homework_ai' ? '全部重新 AI 判分' : '全卷 AI 交叉校验'}
            </button>

            <a
              href={`/api/sessions/${sessionId}/export/excel`}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white border border-slate-300 hover:bg-slate-50 text-slate-800 text-sm font-medium"
            >
              <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
              导出 Excel
            </a>

            <a
              href={`/api/sessions/${sessionId}/export/zip`}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white border border-slate-300 hover:bg-slate-50 text-slate-800 text-sm font-medium"
            >
              <FolderArchive className="w-4 h-4 text-rose-600" />
              导出批改卷 ZIP
            </a>
          </div>
        </div>

        {/* Drag & Drop Dropzone hint */}
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            handleUploadFiles(e.dataTransfer.files)
          }}
          className="border border-dashed border-slate-300 rounded-xl bg-slate-50/70 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600"
        >
          <span>可将多张学生拍照图、扫描件或多页 PDF 直接拖拽到此处批量批阅（PDF 自动按每页 1 名学生拆页）</span>
          {uploadInfo && <span className="font-semibold text-emerald-700">{uploadInfo}</span>}
        </div>
      </div>

      {dupSubGroups.length > 0 && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-900 flex flex-wrap items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
          <span className="font-semibold">检测到 {dupSubGroups.length} 名学生存在重复提交：</span>
          {dupSubGroups.map((grp) => (
            <button
              key={grp.student_id}
              type="button"
              onClick={() => {
                const target = subById.get(grp.subIds[0])
                if (target) setViewerSub(target)
              }}
              className="px-2 py-0.5 rounded-md bg-white border border-rose-200 text-rose-800 hover:bg-rose-100 font-medium"
            >
              {grp.student_no ? `${grp.student_no} ` : ''}
              {grp.name}（{grp.subIds.length}份）
            </button>
          ))}
        </div>
      )}

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-1">
        <button
          onClick={() => setTab('review')}
          className={`px-4 py-2 rounded-t-xl text-sm font-semibold transition ${
            tab === 'review' ? 'bg-white text-emerald-700 border border-b-0 border-slate-200' : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          待复核队列
          {reviewCount > 0 && (
            <span className="ml-2 px-2 py-0.5 rounded-full text-xs bg-amber-100 text-amber-800">{reviewCount}</span>
          )}
        </button>

        <button
          onClick={() => setTab('all')}
          className={`px-4 py-2 rounded-t-xl text-sm font-semibold transition ${
            tab === 'all' ? 'bg-white text-emerald-700 border border-b-0 border-slate-200' : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          全部已批试卷 ({detail.submissions.length})
        </button>

        <button
          onClick={() => setTab('missing')}
          className={`px-4 py-2 rounded-t-xl text-sm font-semibold transition ${
            tab === 'missing' ? 'bg-white text-emerald-700 border border-b-0 border-slate-200' : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          缺交名单 ({analytics.missing_students.length})
        </button>

        <button
          onClick={() => setTab('analytics')}
          className={`px-4 py-2 rounded-t-xl text-sm font-semibold transition ${
            tab === 'analytics' ? 'bg-white text-emerald-700 border border-b-0 border-slate-200' : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          班级学情与错题分析
        </button>
      </div>

      {/* Tab Content */}
      {tab === 'review' && (
        <ReviewQueue
          submissions={detail.submissions}
          roster={detail.roster}
          onUpdated={handleSubUpdated}
          onOpenSheet={setViewerSub}
        />
      )}

      {tab === 'all' && (
        <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
          {detail.submissions.length === 0 ? (
            <div className="p-12 text-center text-sm text-slate-400">
              尚未上传学生答卷，请点击右上角「上传图片 / 多页 PDF」或使用「手机扫码拍照」
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50 text-xs text-slate-600 border-b border-slate-200">
                  <tr>
                    <th className="px-4 py-3">学号</th>
                    <th className="px-4 py-3">姓名</th>
                    <th className="px-4 py-3">得分</th>
                    <th className="px-4 py-3">正确题数</th>
                    <th className="px-4 py-3">状态</th>
                    <th className="px-4 py-3 text-right">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {detail.submissions.map((sub) => {
                    const dupInfo = getSubmissionDuplicateInfo(sub, detail.roster, detail.submissions, dupNameMap, subMap)
                    return (
                      <tr
                        key={sub.id}
                        onClick={() => setViewerSub(sub)}
                        className="hover:bg-slate-50 cursor-pointer transition"
                      >
                        <td className="px-4 py-3 font-mono text-slate-600">{sub.student_no || '-'}</td>
                        <td className="px-4 py-3 font-semibold text-slate-900">
                          <span>{sub.student_name || <span className="text-amber-600">未匹配 (#{sub.id})</span>}</span>
                          {dupInfo.isDupName && (
                            <span className="ml-2 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 border border-amber-200 text-[11px] font-medium">
                              重名
                            </span>
                          )}
                          {dupInfo.isDupSubmission && (
                            <span className="ml-1.5 px-1.5 py-0.5 rounded bg-rose-100 text-rose-800 border border-rose-200 text-[11px] font-medium">
                              重复交卷 ({dupInfo.dupSubIds.length}份)
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 font-bold text-rose-600">
                          {sub.score} <span className="text-xs font-normal text-slate-400">/ {sub.max_score}</span>
                        </td>
                        <td className="px-4 py-3 text-slate-600">
                          {sub.correct_count} / {sub.total_questions}
                        </td>
                        <td className="px-4 py-3">
                          {sub.status === 'needs_review' ? (
                            <span className="px-2 py-0.5 rounded-full text-xs bg-amber-100 text-amber-800 font-medium">
                              待复核 ({sub.needs_review_count})
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 rounded-full text-xs bg-emerald-100 text-emerald-800 font-medium">
                              已确认
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <a
                            href={sub.annotated_image_url}
                            download={`${sub.student_name || sub.id}_批改.jpg`}
                            onClick={(e) => e.stopPropagation()}
                            className="inline-flex items-center gap-1 text-xs text-slate-600 hover:text-emerald-700 mr-3"
                          >
                            <Download className="w-3.5 h-3.5" />
                            下载批改图
                          </a>
                          <span className="text-xs font-medium text-emerald-600">查看 / 改判</span>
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

      {tab === 'missing' && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5">
          <div className="flex items-center justify-between mb-4">
            <h3 className="font-semibold text-slate-900 text-sm">
              未提交 / 尚未匹配的学生名单（{analytics.missing_students.length} 人）
            </h3>
            <span className="text-xs text-slate-500">若学生已拍照但姓名未认出，请到「待复核队列」指派归属</span>
          </div>
          {analytics.missing_students.length === 0 ? (
            <div className="text-center py-8 text-sm text-emerald-700 font-medium">全班同学均已提交并匹配完成！</div>
          ) : (
            <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-2.5">
              {analytics.missing_students.map((stu) => (
                <div key={stu.id} className="px-3 py-2 rounded-lg bg-slate-50 border border-slate-200 text-xs">
                  <div className="font-semibold text-slate-800">{stu.name}</div>
                  <div className="text-slate-400 font-mono">{stu.student_no || '无学号'}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === 'analytics' && <AnalyticsPanel analytics={analytics} />}

      {showQr && (
        <QRUploadModal
          sessionId={sessionId}
          currentCount={detail.submissions.length}
          onClose={() => setShowQr(false)}
          onRefresh={loadData}
        />
      )}

      {viewerSub && (
        <SheetViewerModal
          submission={viewerSub}
          roster={detail.roster}
          submissions={detail.submissions}
          onClose={() => setViewerSub(null)}
          onUpdated={handleSubUpdated}
          onDeleted={handleSubDeleted}
        />
      )}
    </div>
  )
}
