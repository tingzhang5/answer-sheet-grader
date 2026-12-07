import React, { useEffect, useState } from 'react'
import { FileCheck2, LayoutDashboard, Settings, Users } from 'lucide-react'
import { ClassesPage } from './pages/ClassesPage'
import { DashboardPage } from './pages/DashboardPage'
import { ExamsPage } from './pages/ExamsPage'
import { MobileCapturePage } from './pages/MobileCapturePage'
import { SessionPage } from './pages/SessionPage'
import { SettingsPage } from './pages/SettingsPage'

export function App() {
  const [pathname, setPathname] = useState<string>(() => window.location.pathname)

  useEffect(() => {
    const onPop = () => setPathname(window.location.pathname)
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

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
