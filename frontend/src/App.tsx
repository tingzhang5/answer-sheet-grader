import React, { useEffect, useState } from 'react'
import { FileCheck2, LayoutDashboard, Settings, Sparkles, Users } from 'lucide-react'
import { api } from './api'
import { ClassesPage } from './pages/ClassesPage'
import { DashboardPage } from './pages/DashboardPage'
import { ExamsPage } from './pages/ExamsPage'
import { MobileCapturePage } from './pages/MobileCapturePage'
import { SessionPage } from './pages/SessionPage'
import { SettingsPage } from './pages/SettingsPage'

type AiBadgeState = {
  state: 'idle' | 'testing' | 'ok' | 'error' | 'disabled'
  label: string
  title: string
}

export function App() {
  const [pathname, setPathname] = useState<string>(() => window.location.pathname)
  const [aiBadge, setAiBadge] = useState<AiBadgeState>({
    state: 'idle',
    label: '检查 AI 中...',
    title: '正在检查视觉 AI 配置与连通性',
  })

  useEffect(() => {
    const onPop = () => setPathname(window.location.pathname)
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  useEffect(() => {
    if (/^\/mobile\/\d+\/?$/.test(pathname)) return
    let cancelled = false
    const checkAi = async () => {
      try {
        const cfg = await api.getSettings()
        if (cancelled) return
        if (cfg.ai_provider === 'disabled' || !cfg.ai_api_key.trim()) {
          setAiBadge({
            state: 'disabled',
            label: '纯本地模式',
            title: '点击前往设置启用 Gemini 或其他视觉大模型',
          })
          return
        }
        setAiBadge({
          state: 'testing',
          label: `AI 检测中 · ${cfg.ai_model}`,
          title: '正在自动测试视觉大模型连通性...',
        })
        const res = await api.testAiConnection(cfg)
        if (cancelled) return
        if (res.ok) {
          setAiBadge({
            state: 'ok',
            label: `AI 已就绪 · ${res.latency_ms}ms`,
            title: `${cfg.ai_model} 连接正常：${res.message}`,
          })
        } else {
          setAiBadge({
            state: 'error',
            label: 'AI 连接异常',
            title: res.message,
          })
        }
      } catch (err: any) {
        if (!cancelled) {
          setAiBadge({
            state: 'error',
            label: 'AI 检测失败',
            title: err?.message || '无法检查 AI 连接',
          })
        }
      }
    }
    checkAi()
    window.addEventListener('asg-settings-updated', checkAi)
    return () => {
      cancelled = true
      window.removeEventListener('asg-settings-updated', checkAi)
    }
  }, [pathname.startsWith('/mobile/')])

  const navigate = (path: string) => {
    if (path === pathname) return
    window.history.pushState({}, '', path)
    setPathname(path)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  // Dedicated mobile capture layout
  const mobileMatch = pathname.match(/^\/mobile\/(\d+)\/?$/)
  if (mobileMatch) {
    return <MobileCapturePage sessionId={Number(mobileMatch[1])} />
  }

  const sessionMatch = pathname.match(/^\/sessions\/(\d+)\/?$/)
  const examMatch = pathname.match(/^\/exams\/(\d+)\/?$/)

  const navItems = [
    { path: '/', label: '工作台首页', icon: LayoutDashboard, active: pathname === '/' || Boolean(sessionMatch) },
    { path: '/exams', label: '测验模板', icon: FileCheck2, active: pathname.startsWith('/exams') },
    { path: '/classes', label: '班级花名册', icon: Users, active: pathname.startsWith('/classes') },
    { path: '/settings', label: 'AI 与系统设置', icon: Settings, active: pathname.startsWith('/settings') },
  ]

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col">
      {/* Top Navbar */}
      <header className="bg-white border-b border-slate-200 sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-14 flex items-center justify-between gap-4">
          <div
            onClick={() => navigate('/')}
            className="flex items-center gap-2.5 cursor-pointer select-none"
          >
            <div className="w-8 h-8 rounded-lg bg-emerald-600 text-white flex items-center justify-center font-bold text-sm shadow-xs">
              智
            </div>
            <div>
              <span className="font-bold text-slate-900 text-base">智阅卡</span>
              <span className="hidden sm:inline text-xs text-slate-400 ml-2">教师端答题卡自动批阅</span>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {aiBadge.state !== 'idle' && (
              <button
                type="button"
                onClick={() => navigate('/settings')}
                title={aiBadge.title}
                className={`hidden md:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border transition ${
                  aiBadge.state === 'ok'
                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-100'
                    : aiBadge.state === 'error'
                      ? 'bg-rose-50 text-rose-700 border-rose-200 hover:bg-rose-100'
                      : 'bg-slate-100 text-slate-600 border-slate-200 hover:bg-slate-200'
                }`}
              >
                <Sparkles className="w-3.5 h-3.5" />
                <span>{aiBadge.label}</span>
              </button>
            )}
            <nav className="flex items-center gap-1">
              {navItems.map((item) => {
                const Icon = item.icon
                return (
                  <button
                    key={item.path}
                    onClick={() => navigate(item.path)}
                    className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium transition ${
                      item.active
                        ? 'bg-emerald-50 text-emerald-800'
                        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                    }`}
                  >
                    <Icon className="w-4 h-4" />
                    <span className="hidden sm:inline">{item.label}</span>
                  </button>
                )
              })}
            </nav>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-6">
        {sessionMatch ? (
          <SessionPage sessionId={Number(sessionMatch[1])} navigate={navigate} />
        ) : examMatch ? (
          <ExamsPage examIdParam={Number(examMatch[1])} navigate={navigate} />
        ) : pathname.startsWith('/exams') ? (
          <ExamsPage navigate={navigate} />
        ) : pathname.startsWith('/classes') ? (
          <ClassesPage />
        ) : pathname.startsWith('/settings') ? (
          <SettingsPage />
        ) : (
          <DashboardPage navigate={navigate} />
        )}
      </main>
    </div>
  )
}

export default App
