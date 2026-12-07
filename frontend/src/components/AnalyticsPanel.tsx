import React from 'react'
import { AlertCircle, Award, BarChart3, Users } from 'lucide-react'
import type { SessionAnalytics } from '../types'

interface Props {
  analytics: SessionAnalytics
}

export const AnalyticsPanel: React.FC<Props> = ({ analytics }) => {
  const maxBucket = Math.max(1, ...analytics.score_buckets.map((b) => b.count))

  return (
    <div className="space-y-6">
      {/* KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-xs text-slate-500 mb-1">
            <span>实交 / 应交人数</span>
            <Users className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900">
            {analytics.submitted_count}
            <span className="text-sm font-normal text-slate-400 ml-1">/ {analytics.total_students}</span>
          </div>
          <div className="text-xs text-slate-500 mt-1">缺交 {analytics.missing_students.length} 人</div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-xs text-slate-500 mb-1">
            <span>班级平均分</span>
            <BarChart3 className="w-4 h-4 text-indigo-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900">
            {analytics.avg_score}
            <span className="text-sm font-normal text-slate-400 ml-1">/ {analytics.exam_total_score}</span>
          </div>
          <div className="text-xs text-slate-500 mt-1">
            最高 {analytics.max_score_achieved} · 最低 {analytics.min_score_achieved}
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-xs text-slate-500 mb-1">
            <span>及格率 (≥60%)</span>
            <Award className="w-4 h-4 text-amber-500" />
          </div>
          <div className="text-2xl font-bold text-slate-900">{analytics.pass_rate}%</div>
          <div className="text-xs text-slate-500 mt-1">待复核试卷 {analytics.needs_review_submissions} 份</div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-xs text-slate-500 mb-1">
            <span>最高频错题</span>
            <AlertCircle className="w-4 h-4 text-rose-500" />
          </div>
          {analytics.hardest_questions.length > 0 ? (
            <>
              <div className="text-2xl font-bold text-rose-600">
                第 {analytics.hardest_questions[0].question_no} 题
              </div>
              <div className="text-xs text-slate-500 mt-1">
                正确率仅 {analytics.hardest_questions[0].accuracy}%
              </div>
            </>
          ) : (
            <div className="text-sm text-slate-400 mt-2">暂无数据</div>
          )}
        </div>
      </div>

      {/* Score Distribution + Hardest Questions */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h4 className="font-semibold text-slate-900 mb-4 text-sm">分数段分布</h4>
          <div className="space-y-3">
            {analytics.score_buckets.map((b) => (
              <div key={b.label} className="flex items-center gap-3 text-xs">
                <span className="w-20 text-slate-600 font-medium">{b.label}</span>
                <div className="flex-1 h-5 bg-slate-100 rounded-md overflow-hidden">
                  <div
                    className="h-full bg-emerald-500 rounded-md transition-all"
                    style={{ width: `${(b.count / maxBucket) * 100}%` }}
                  />
                </div>
                <span className="w-10 text-right font-semibold text-slate-800">{b.count} 人</span>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5">
          <h4 className="font-semibold text-slate-900 mb-4 text-sm">高频错题排行（建议重点讲评）</h4>
          {analytics.hardest_questions.length === 0 ? (
            <div className="text-sm text-slate-400 py-8 text-center">上传试卷后显示错题统计</div>
          ) : (
            <div className="space-y-2.5">
              {analytics.hardest_questions.map((hq) => {
                const wrongOpts = Object.entries(hq.option_counts)
                  .filter(([opt, cnt]) => opt !== hq.standard_answer && cnt > 0)
                  .sort((a, b) => b[1] - a[1])
                const topTrap = wrongOpts[0]
                return (
                  <div
                    key={hq.question_no}
                    className="flex items-center justify-between px-3 py-2 rounded-lg bg-rose-50/70 border border-rose-100 text-xs"
                  >
                    <div className="flex items-center gap-2.5">
                      <span className="font-bold text-rose-700">第 {hq.question_no} 题</span>
                      <span className="text-slate-600">标准答案：{hq.standard_answer}</span>
                      {topTrap && (
                        <span className="text-slate-500">
                          最多误选：<strong>{topTrap[0]}</strong> ({topTrap[1]}人)
                        </span>
                      )}
                    </div>
                    <span className="font-semibold text-rose-600">正确率 {hq.accuracy}%</span>
                  </div>
                )
              })}
            </div>
          )}
        </div>
      </div>

      {/* Per-Question Breakdown Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 font-semibold text-sm text-slate-900">
          逐题正确率与选项分布明细
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-xs text-slate-600 border-b border-slate-200">
              <tr>
                <th className="px-4 py-2.5">题号</th>
                <th className="px-4 py-2.5">标准答案</th>
                <th className="px-4 py-2.5">正确人数</th>
                <th className="px-4 py-2.5 w-44">正确率</th>
                <th className="px-4 py-2.5">各选项分布</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {analytics.question_stats.map((q) => (
                <tr key={q.question_no} className="hover:bg-slate-50/70">
                  <td className="px-4 py-2.5 font-semibold text-slate-800">第 {q.question_no} 题</td>
                  <td className="px-4 py-2.5 font-mono font-bold text-emerald-700">{q.standard_answer}</td>
                  <td className="px-4 py-2.5 text-slate-600">
                    {q.correct_count} / {q.answered_count}
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="flex items-center gap-2">
                      <div className="flex-1 h-2 bg-slate-100 rounded-full overflow-hidden">
                        <div
                          className={`h-full rounded-full ${q.accuracy < 60 ? 'bg-rose-500' : 'bg-emerald-500'}`}
                          style={{ width: `${q.accuracy}%` }}
                        />
                      </div>
                      <span className={`text-xs font-semibold w-12 ${q.accuracy < 60 ? 'text-rose-600' : 'text-slate-700'}`}>
                        {q.accuracy}%
                      </span>
                    </div>
                  </td>
                  <td className="px-4 py-2.5">
                    <div className="flex flex-wrap gap-1.5 text-xs">
                      {Object.entries(q.option_counts).map(([opt, cnt]) => {
                        const isAns = opt === q.standard_answer
                        return (
                          <span
                            key={opt}
                            className={`px-2 py-0.5 rounded border ${
                              isAns
                                ? 'bg-emerald-50 border-emerald-200 text-emerald-800 font-semibold'
                                : 'bg-slate-50 border-slate-200 text-slate-600'
                            }`}
                          >
                            {opt}: {cnt} ({q.option_ratios[opt] ?? 0}%)
                          </span>
                        )
                      })}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
