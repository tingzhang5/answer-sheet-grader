import React, { useEffect, useState } from 'react'
import { Camera, CheckCircle2, Images, Loader2, AlertTriangle } from 'lucide-react'
import { api, compressImageFile } from '../api'
import type { SessionDetailResponse, SubmissionItem } from '../types'

interface Props {
  sessionId: number
}

export const MobileCapturePage: React.FC<Props> = ({ sessionId }) => {
  const [detail, setDetail] = useState<SessionDetailResponse | null>(null)
  const [uploading, setUploading] = useState(false)
  const [statusText, setStatusText] = useState('')
  const [recentResults, setRecentResults] = useState<SubmissionItem[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    api
      .getSessionDetail(sessionId)
      .then((d) => {
        setDetail(d)
        setRecentResults(d.submissions.slice(0, 15))
      })
      .catch((err) => setError(err.message || '无法加载批阅批次'))
  }, [sessionId])

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return
    const rawList = Array.from(files)
    setUploading(true)
    setError('')
    setStatusText(`正在压缩并上传 ${rawList.length} 张照片...`)

    try {
      const compressed = await Promise.all(rawList.map((f) => compressImageFile(f, 2000, 0.88)))
      setStatusText(`正在识别判分 ${compressed.length} 张答题卡...`)
      const res = await api.uploadSubmissions(sessionId, compressed)
      setRecentResults((prev) => [...res.submissions, ...prev].slice(0, 20))
      setStatusText(`成功批阅 ${res.count} 张！可继续拍摄下一份`)
    } catch (err: any) {
      setError(err.message || '上传识别失败')
      setStatusText('')
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col max-w-md mx-auto">
      {/* Mobile Header */}
      <header className="bg-emerald-700 text-white px-5 py-4 shadow-sm">
        <div className="text-xs text-emerald-200">智阅卡 · 手机连拍传图</div>
        <h1 className="text-lg font-bold mt-0.5 truncate">{detail ? detail.session.title : '加载中...'}</h1>
        {detail && (
          <div className="text-xs text-emerald-100 mt-0.5">
            {detail.session.class_name} · {detail.session.exam_title}
          </div>
        )}
      </header>

      <main className="flex-1 p-4 space-y-5">
        {/* Tips */}
        <div className="bg-white rounded-xl border border-slate-200 p-3.5 text-xs text-slate-600 space-y-1">
          <div className="font-semibold text-slate-800">拍照小贴士</div>
          <div>1. 尽量将整张答题卡（含四角定位黑块）完整拍入画面；</div>
          <div>2. 避免手指遮挡姓名区和涂卡选项框。</div>
        </div>

        {/* Capture Actions */}
        <div className="space-y-3">
          <label className="w-full flex items-center justify-center gap-3 py-4 px-6 rounded-2xl bg-emerald-600 active:bg-emerald-700 text-white font-bold text-base shadow-md cursor-pointer">
            {uploading ? <Loader2 className="w-6 h-6 animate-spin" /> : <Camera className="w-6 h-6" />}
            {uploading ? '正在识别批阅...' : '立即拍照上传'}
            <input
              type="file"
              accept="image/*"
              capture="environment"
              disabled={uploading}
              onChange={(e) => {
                handleFiles(e.target.files)
                e.target.value = ''
              }}
              className="hidden"
            />
          </label>

          <label className="w-full flex items-center justify-center gap-2 py-3 px-5 rounded-xl bg-white border border-slate-300 active:bg-slate-100 text-slate-800 font-semibold text-sm cursor-pointer">
            <Images className="w-5 h-5 text-emerald-600" />
            从手机相册多选上传
            <input
              type="file"
              accept="image/*"
              multiple
              disabled={uploading}
              onChange={(e) => {
                handleFiles(e.target.files)
                e.target.value = ''
              }}
              className="hidden"
            />
          </label>
        </div>

        {statusText && (
          <div className="px-4 py-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-medium text-center">
            {statusText}
          </div>
        )}
        {error && (
          <div className="px-4 py-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-medium text-center">
            {error}
          </div>
        )}

        {/* Recent Uploads */}
        <div className="space-y-2.5">
          <div className="text-xs font-semibold text-slate-500">本批次已传试卷（最新在前）</div>
          {recentResults.length === 0 ? (
            <div className="bg-white rounded-xl border border-slate-200 p-6 text-center text-xs text-slate-400">
              暂未上传试卷，点击上方按钮开始拍照
            </div>
          ) : (
            recentResults.map((sub) => (
              <div key={sub.id} className="bg-white rounded-xl border border-slate-200 p-3.5 flex items-center justify-between">
                <div>
                  <div className="font-semibold text-slate-900 text-sm">
                    {sub.student_name || `未匹配学生 (#${sub.id})`}
                  </div>
                  <div className="text-xs text-slate-500 mt-0.5">
                    对 {sub.correct_count}/{sub.total_questions} 题 ·{' '}
                    {sub.status === 'needs_review' ? (
                      <span className="text-amber-600 inline-flex items-center gap-0.5">
                        <AlertTriangle className="w-3 h-3" /> 待电脑端复核 {sub.needs_review_count} 项
                      </span>
                    ) : (
                      <span className="text-emerald-600 inline-flex items-center gap-0.5">
                        <CheckCircle2 className="w-3 h-3" /> 识别正常
                      </span>
                    )}
                  </div>
                </div>
                <div className="text-right">
                  <div className="text-lg font-bold text-rose-600">{sub.score}分</div>
                  <div className="text-[11px] text-slate-400">满分 {sub.max_score}</div>
                </div>
              </div>
            ))
          )}
        </div>
      </main>
    </div>
  )
}
