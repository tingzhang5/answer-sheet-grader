import React, { useEffect, useState } from 'react'
import { CheckCircle2, RotateCcw, Save, ShieldCheck, Sparkles, XCircle } from 'lucide-react'
import { api } from '../api'
import type { SettingsPayload, TestAiResponse } from '../types'

const DEFAULT_CFG: SettingsPayload = {
  ai_provider: 'disabled',
  ai_mode: 'smart',
  ai_api_key: '',
  ai_base_url: 'https://generativelanguage.googleapis.com/v1beta',
  ai_model: 'gemini-3.5-flash-lite',
  omr_fill_threshold: 0.22,
  omr_low_threshold: 0.11,
  omr_margin_threshold: 0.09,
  homework_refine_bbox: true,
}

interface AiPresetItem {
  id: string
  label: string
  tag?: string
  provider: SettingsPayload['ai_provider']
  baseUrl: string
  model: string
}

const AI_PRESETS: AiPresetItem[] = [
  {
    id: 'gemini',
    label: 'Gemini 3.5 Flash Lite',
    provider: 'gemini',
    baseUrl: 'https://generativelanguage.googleapis.com/v1beta',
    model: 'gemini-3.5-flash-lite',
  },
  {
    id: 'qwen3',
    label: '通义千问 Qwen3-VL-Plus',
    tag: '国内推荐',
    provider: 'openai_compatible',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen3-vl-plus',
  },
  {
    id: 'qwen_max',
    label: '通义千问 Qwen-VL-Max',
    tag: '国内直连',
    provider: 'openai_compatible',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen-vl-max',
  },
  {
    id: 'doubao',
    label: '豆包视觉（火山方舟）',
    tag: '国内高性价比',
    provider: 'openai_compatible',
    baseUrl: 'https://ark.cn-beijing.volces.com/api/v3',
    model: 'doubao-1-5-vision-pro-32k',
  },
  {
    id: 'glm45',
    label: '智谱 GLM-4.5V',
    tag: '国内直连',
    provider: 'openai_compatible',
    baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
    model: 'glm-4.5v',
  },
  {
    id: 'glm_flash',
    label: '智谱 GLM-4V-Flash',
    tag: '免费档',
    provider: 'openai_compatible',
    baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
    model: 'glm-4v-flash',
  },
  {
    id: 'siliconflow',
    label: '硅基流动 Qwen2.5-VL-72B',
    tag: '国内聚合',
    provider: 'openai_compatible',
    baseUrl: 'https://api.siliconflow.cn/v1',
    model: 'Qwen/Qwen2.5-VL-72B-Instruct',
  },
  {
    id: 'kimi',
    label: '月之暗面 Kimi 视觉',
    tag: '国内直连',
    provider: 'openai_compatible',
    baseUrl: 'https://api.moonshot.cn/v1',
    model: 'moonshot-v1-8k-vision-preview',
  },
  {
    id: 'openai',
    label: 'OpenAI GPT-4o-mini',
    provider: 'openai_compatible',
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
  },
]

export const SettingsPage: React.FC = () => {
  const [cfg, setCfg] = useState<SettingsPayload>(DEFAULT_CFG)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [saveMsg, setSaveMsg] = useState('')
  const [testResult, setTestResult] = useState<TestAiResponse | null>(null)

  useEffect(() => {
    api
      .getSettings()
      .then((loaded) => {
        const normalized: SettingsPayload = {
          ...loaded,
          ai_base_url:
            loaded.ai_provider === 'gemini' && !loaded.ai_base_url.trim()
              ? 'https://generativelanguage.googleapis.com/v1beta'
              : loaded.ai_base_url,
        }
        setCfg(normalized)
        if (normalized.ai_provider !== 'disabled' && normalized.ai_api_key.trim()) {
          setTesting(true)
          api
            .testAiConnection(normalized)
            .then(setTestResult)
            .catch((err: any) =>
              setTestResult({
                ok: false,
                provider: normalized.ai_provider,
                model: normalized.ai_model,
                latency_ms: 0,
                message: err?.message || '自动测试连接异常',
                raw_reply: '',
              }),
            )
            .finally(() => setTesting(false))
        }
      })
      .finally(() => setLoading(false))
  }, [])

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    setSaveMsg('')
    try {
      const updated = await api.updateSettings(cfg)
      setCfg(updated)
      window.dispatchEvent(new Event('asg-settings-updated'))
      setSaveMsg('设置已保存')
      setTimeout(() => setSaveMsg(''), 2500)
    } finally {
      setSaving(false)
    }
  }

  const handleTest = async () => {
    setTesting(true)
    setTestResult(null)
    try {
      const res = await api.testAiConnection(cfg)
      setTestResult(res)
    } catch (err: any) {
      setTestResult({
        ok: false,
        provider: cfg.ai_provider,
        model: cfg.ai_model,
        latency_ms: 0,
        message: err.message || '测试请求异常',
        raw_reply: '',
      })
    } finally {
      setTesting(false)
    }
  }

  const applyPreset = (preset: AiPresetItem) => {
    setCfg((prev) => ({
      ...prev,
      ai_provider: preset.provider,
      ai_base_url: preset.baseUrl,
      ai_model: preset.model,
    }))
  }

  if (loading) {
    return <div className="p-10 text-center text-slate-400 text-sm">正在加载设置...</div>
  }

  return (
    <form onSubmit={handleSave} className="max-w-3xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">系统与 AI 校验设置</h1>
        <p className="text-xs text-slate-500 mt-0.5">
          默认 100% 本地离线免费运行；如需大幅提升潦草手写姓名识别率及涂卡双重校验，可选配视觉大模型 API。
        </p>
      </div>

      {/* Vision AI Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-5">
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <Sparkles className="w-5 h-5 text-purple-600" />
            <div>
              <h2 className="font-bold text-slate-900 text-base">视觉大模型双引擎配置</h2>
              <p className="text-xs text-slate-500">
                支持 Gemini 原生与国内直连 OpenAI 兼容视觉接口（通义千问 / 豆包 / 智谱 / 硅基流动 / Kimi / GPT-4o）。注：纯文本模型（如 DeepSeek 对话版）不支持直接看图。
              </p>
            </div>
          </div>
        </div>

        {/* Provider Selector */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          {[
            { id: 'disabled', title: '关闭（纯本地离线）', desc: 'OpenCV + 本地免费 OCR，零费用' },
            { id: 'gemini', title: 'Gemini 原生接口', desc: '推荐 gemini-3.5-flash-lite，手写与识图强' },
            { id: 'openai_compatible', title: '国内 / OpenAI 兼容接口', desc: '通义千问 / 豆包 / 智谱 / 硅基流动 / Kimi / GPT-4o' },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() =>
                setCfg((prev) => {
                  const nextProv = opt.id as SettingsPayload['ai_provider']
                  return {
                    ...prev,
                    ai_provider: nextProv,
                    ai_base_url:
                      nextProv === 'gemini' && !prev.ai_base_url.trim()
                        ? 'https://generativelanguage.googleapis.com/v1beta'
                        : prev.ai_base_url,
                  }
                })
              }
              className={`p-3.5 rounded-xl border text-left transition ${
                cfg.ai_provider === opt.id
                  ? 'border-emerald-600 bg-emerald-50/70 ring-1 ring-emerald-500'
                  : 'border-slate-200 hover:bg-slate-50'
              }`}
            >
              <div className="text-sm font-semibold text-slate-900">{opt.title}</div>
              <div className="text-xs text-slate-500 mt-1">{opt.desc}</div>
            </button>
          ))}
        </div>

        {cfg.ai_provider !== 'disabled' && (
          <div className="space-y-4 pt-2 border-t border-slate-100">
            {/* Presets */}
            <div className="space-y-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-slate-500">一键填入常用视觉模型：</span>
                {AI_PRESETS.map((preset) => {
                  const isActive =
                    cfg.ai_provider === preset.provider &&
                    cfg.ai_model.trim() === preset.model &&
                    cfg.ai_base_url.trim().replace(/\/+$/, '') === preset.baseUrl
                  return (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => applyPreset(preset)}
                      className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border transition ${
                        isActive
                          ? 'bg-emerald-50 border-emerald-500 text-emerald-900 font-semibold'
                          : 'bg-slate-100 border-transparent hover:bg-slate-200 text-slate-700'
                      }`}
                    >
                      <span>{preset.label}</span>
                      {preset.tag && (
                        <span className="px-1 py-0.5 rounded text-[10px] bg-white/80 text-emerald-700 border border-emerald-200">
                          {preset.tag}
                        </span>
                      )}
                    </button>
                  )
                })}
              </div>
              {cfg.ai_base_url.includes('volces.com') && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-amber-900">
                  火山方舟提示：模型名称请填你在方舟控制台开通的视觉模型 ID（或自建推理接入点 ID <code className="font-mono">ep-xxxx</code>）。
                </div>
              )}
              {cfg.ai_provider === 'openai_compatible' && !cfg.ai_model.toLowerCase().includes('gemini') && (
                <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-slate-600">
                  已自动启用国产 / OpenAI 视觉模型兼容：使用 <code className="font-mono">bbox_2d [xmin, ymin, xmax, ymax]</code> 定位坐标与 JSON 自动降级重试，避免切换模型后红绿框偏位或参数报错。
                </div>
              )}
            </div>

            {/* Dual-engine mode */}
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">双引擎校验策略</label>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <button
                  type="button"
                  onClick={() => setCfg((prev) => ({ ...prev, ai_mode: 'smart' }))}
                  className={`p-3 rounded-xl border text-left text-xs ${
                    cfg.ai_mode === 'smart'
                      ? 'border-purple-500 bg-purple-50/70 text-purple-950'
                      : 'border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  <div className="font-semibold">智能省流模式（推荐）</div>
                  <div className="text-slate-500 mt-0.5">AI 识别手写姓名 + 仅对浅涂/多涂/模糊题仲裁</div>
                </button>
                <button
                  type="button"
                  onClick={() => setCfg((prev) => ({ ...prev, ai_mode: 'full_cross_check' }))}
                  className={`p-3 rounded-xl border text-left text-xs ${
                    cfg.ai_mode === 'full_cross_check'
                      ? 'border-purple-500 bg-purple-50/70 text-purple-950'
                      : 'border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  <div className="font-semibold">全卷双引擎交叉校验</div>
                  <div className="text-slate-500 mt-0.5">AI 复核全卷每一题，与 OpenCV 不一致立即标红复核</div>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">模型名称 (Model)</label>
                <input
                  type="text"
                  value={cfg.ai_model}
                  onChange={(e) => setCfg((prev) => ({ ...prev, ai_model: e.target.value }))}
                  placeholder="gemini-3.5-flash-lite"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">API Key（仅保存在本地 SQLite）</label>
                <input
                  type="password"
                  value={cfg.ai_api_key}
                  onChange={(e) => setCfg((prev) => ({ ...prev, ai_api_key: e.target.value }))}
                  placeholder="输入你的 API Key"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">
                Base URL {cfg.ai_provider === 'gemini' ? '（留空默认使用 Google 官方接口，或填中转站地址）' : '（必填，如 https://dashscope.aliyuncs.com/compatible-mode/v1）'}
              </label>
              <input
                type="text"
                value={cfg.ai_base_url}
                onChange={(e) => setCfg((prev) => ({ ...prev, ai_base_url: e.target.value }))}
                placeholder={
                  cfg.ai_provider === 'gemini'
                    ? 'https://generativelanguage.googleapis.com/v1beta'
                    : 'https://dashscope.aliyuncs.com/compatible-mode/v1'
                }
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
              />
            </div>

            <label className="flex items-start gap-2 text-xs text-slate-700 cursor-pointer bg-purple-50/60 border border-purple-200 rounded-xl p-3">
              <input
                type="checkbox"
                checked={cfg.homework_refine_bbox}
                onChange={(e) => setCfg((prev) => ({ ...prev, homework_refine_bbox: e.target.checked }))}
                className="mt-0.5 rounded border-slate-300 text-purple-600"
              />
              <span>
                <strong className="text-purple-900">练习册 AI 直批启用「二次纯定位校准」</strong>
                <span className="block text-slate-500 mt-0.5">
                  先完成判分，再用一次轻量级纯坐标识别精准校准每道题的红绿框位置，大幅改善密集书页和弯曲边缘偏移（约增加 2~3 秒/页）。
                </span>
              </span>
            </label>

            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={handleTest}
                disabled={testing}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-medium disabled:opacity-40"
              >
                <ShieldCheck className="w-4 h-4" />
                {testing ? '正在发送测试图...' : '测试视觉接口连接'}
              </button>

              {testResult && (
                <div
                  className={`flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg border ${
                    testResult.ok
                      ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                      : 'bg-rose-50 border-rose-200 text-rose-800'
                  }`}
                >
                  {testResult.ok ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <XCircle className="w-4 h-4 shrink-0" />}
                  <span>{testResult.message}</span>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* OMR Threshold Card */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="font-bold text-slate-900 text-base">本地涂卡识别灵敏度</h2>
            <p className="text-xs text-slate-500">一般保持默认即可；若学生普遍用极浅铅笔可适当调低判定阈值。</p>
          </div>
          <button
            type="button"
            onClick={() =>
              setCfg((prev) => ({
                ...prev,
                omr_fill_threshold: 0.22,
                omr_low_threshold: 0.11,
                omr_margin_threshold: 0.09,
              }))
            }
            className="inline-flex items-center gap-1 text-xs text-slate-600 hover:text-slate-900 px-2.5 py-1 rounded-lg border border-slate-200"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            恢复默认
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
          <div>
            <label className="flex justify-between font-medium text-slate-700 mb-1">
              <span>正常涂黑判定线</span>
              <span className="font-mono">{Math.round(cfg.omr_fill_threshold * 100)}%</span>
            </label>
            <input
              type="range"
              min={0.1}
              max={0.5}
              step={0.01}
              value={cfg.omr_fill_threshold}
              onChange={(e) => setCfg((prev) => ({ ...prev, omr_fill_threshold: Number(e.target.value) }))}
              className="w-full"
            />
          </div>
          <div>
            <label className="flex justify-between font-medium text-slate-700 mb-1">
              <span>空白 / 极浅分界线</span>
              <span className="font-mono">{Math.round(cfg.omr_low_threshold * 100)}%</span>
            </label>
            <input
              type="range"
              min={0.04}
              max={0.3}
              step={0.01}
              value={cfg.omr_low_threshold}
              onChange={(e) => setCfg((prev) => ({ ...prev, omr_low_threshold: Number(e.target.value) }))}
              className="w-full"
            />
          </div>
          <div>
            <label className="flex justify-between font-medium text-slate-700 mb-1">
              <span>次高选项最小差值</span>
              <span className="font-mono">{Math.round(cfg.omr_margin_threshold * 100)}%</span>
            </label>
            <input
              type="range"
              min={0.03}
              max={0.25}
              step={0.01}
              value={cfg.omr_margin_threshold}
              onChange={(e) => setCfg((prev) => ({ ...prev, omr_margin_threshold: Number(e.target.value) }))}
              className="w-full"
            />
          </div>
        </div>
      </div>

      {/* Save Action */}
      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={saving}
          className="inline-flex items-center gap-2 px-6 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-semibold shadow-xs"
        >
          <Save className="w-4 h-4" />
          {saving ? '保存中...' : '保存全部设置'}
        </button>
        {saveMsg && <span className="text-sm text-emerald-700 font-medium">{saveMsg}</span>}
      </div>
    </form>
  )
}
