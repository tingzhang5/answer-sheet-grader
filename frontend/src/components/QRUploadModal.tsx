import React, { useEffect, useState } from 'react'
import { Copy, Check, RefreshCw, Smartphone, X } from 'lucide-react'
import { api } from '../api'

interface Props {
  sessionId: number
  currentCount: number
  onClose: () => void
  onRefresh: () => void
}

export const QRUploadModal: React.FC<Props> = ({ sessionId, currentCount, onClose, onRefresh }) => {
  const [qrData, setQrData] = useState<{ url: string; lan_ip: string; port: number; qr_data_uri: string } | null>(
    null,
  )
  const [copied, setCopied] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    api
      .getSessionQr(sessionId)
      .then(setQrData)
      .catch((err) => setError(err.message))
  }, [sessionId])

  useEffect(() => {
    const timer = window.setInterval(() => {
      onRefresh()
    }, 3000)
    return () => window.clearInterval(timer)
  }, [onRefresh])

  const handleCopy = () => {
    if (!qrData) return
    navigator.clipboard?.writeText(qrData.url)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-md w-full shadow-xl border border-slate-200 overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100">
          <div className="flex items-center gap-2 font-semibold text-slate-900">
            <Smartphone className="w-5 h-5 text-emerald-600" />
            手机扫码连拍传图
          </div>
          <button onClick={onClose} className="p-1 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 flex flex-col items-center text-center">
          {error ? (
            <div className="text-red-600 text-sm py-6">{error}</div>
          ) : !qrData ? (
            <div className="py-12 text-slate-400 text-sm">正在生成局域网二维码...</div>
          ) : (
            <>
              <div className="p-3 bg-white border border-slate-200 rounded-xl shadow-xs mb-4">
                <img src={qrData.qr_data_uri} alt="扫码拍照" className="w-52 h-52" />
              </div>

              <p className="text-sm text-slate-700 font-medium mb-1">请确保手机与电脑连接在同一 Wi-Fi / 局域网</p>
              <p className="text-xs text-slate-500 mb-3">手机微信或系统相机扫码后，即可直接调用相机连拍并自动批阅</p>

              <div className="w-full flex items-center gap-2 bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-xs text-slate-600 mb-4">
                <span className="truncate flex-1 text-left font-mono">{qrData.url}</span>
                <button
                  onClick={handleCopy}
                  className="inline-flex items-center gap-1 px-2 py-1 rounded bg-white border border-slate-200 hover:bg-slate-100 text-slate-700 shrink-0"
                >
                  {copied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                  {copied ? '已复制' : '复制'}
                </button>
              </div>

              <div className="w-full flex items-center justify-between px-4 py-2.5 bg-emerald-50 border border-emerald-200 rounded-xl text-sm">
                <span className="text-emerald-800">
                  当前批次已收卷：<strong className="text-lg ml-1">{currentCount}</strong> 份
                </span>
                <button
                  onClick={onRefresh}
                  className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700 hover:text-emerald-900"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  立即刷新
                </button>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
