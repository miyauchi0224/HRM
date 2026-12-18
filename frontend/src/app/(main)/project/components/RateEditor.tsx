'use client'
/**
 * 時間単価の設定ダイアログ（経理・人事・システム管理者のみ）
 *
 * 時間単価 = その社員が 1 時間働いたときのコスト（円）。プロジェクトの人件費の計算に使う。
 * 昇給などで変わるので「適用開始日」つきで登録し、作業した日の時点で有効な単価が使われる。
 *
 * 単価テーブルに登録が無い社員は、給与等級の基本給 ÷ 160 時間 の概算が使われる（「等級から概算」）。
 * 等級マスタにも無ければ「未設定」となり、人件費は 0 円で集計される。
 */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { AlertTriangle, Trash2, X } from 'lucide-react'

interface CurrentRate {
  employee_id: string
  employee_number: string
  full_name: string
  department: string
  grade: number
  hourly_rate: number
  rate_source: 'table' | 'grade' | 'none'
}

interface RateHistory {
  id: string
  employee: string
  hourly_rate: number
  valid_from: string
  note: string
}

const SOURCE_BADGE: Record<CurrentRate['rate_source'], { label: string; cls: string }> = {
  table: { label: '登録済み',     cls: 'bg-green-100 text-green-800' },
  grade: { label: '等級から概算', cls: 'bg-gray-100 text-gray-700' },
  none:  { label: '未設定',       cls: 'bg-orange-100 text-orange-800' },
}

/** 今月の 1 日（適用開始日の初期値） */
function firstDayOfThisMonth(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`
}

export default function RateEditor({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const [targetId, setTargetId]   = useState<string | null>(null)   // 単価を編集中の社員
  const [rate, setRate]           = useState('')
  const [validFrom, setValidFrom] = useState(firstDayOfThisMonth)
  const [note, setNote]           = useState('')
  const [error, setError]         = useState('')

  // 全社員の「今日時点の単価」
  const { data: current = [], isLoading } = useQuery<CurrentRate[]>({
    queryKey: ['hourly-rates', 'current'],
    queryFn: () => api.get('/api/v1/attendance/hourly-rates/current/').then((r) => r.data),
  })

  // 選択中の社員の単価の履歴
  const { data: history = [] } = useQuery<RateHistory[]>({
    queryKey: ['hourly-rates', 'history', targetId],
    queryFn: () => api.get(`/api/v1/attendance/hourly-rates/?employee_id=${targetId}`).then((r) => r.data.results ?? r.data),
    enabled: !!targetId,
  })

  const refresh = () => qc.invalidateQueries({ queryKey: ['hourly-rates'] })

  const createMut = useMutation({
    mutationFn: () => api.post('/api/v1/attendance/hourly-rates/', {
      employee: targetId, hourly_rate: Number(rate), valid_from: validFrom, note,
    }),
    onSuccess: () => { setRate(''); setNote(''); setError(''); refresh() },
    onError: (e: any) => {
      const data = e.response?.data
      // 同じ適用開始日がすでにある場合など、サーバーの検証メッセージをそのまま見せる
      setError(data?.error ?? data?.detail ?? (data ? Object.values(data).flat().join(' ') : '登録に失敗しました'))
    },
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/attendance/hourly-rates/${id}/`),
    onSuccess: refresh,
  })

  const target = current.find((c) => c.employee_id === targetId)
  const missingCount = current.filter((c) => c.rate_source === 'none').length

  const openEditor = (c: CurrentRate) => {
    setTargetId(c.employee_id)
    setRate(c.rate_source === 'none' ? '' : String(c.hourly_rate))
    setValidFrom(firstDayOfThisMonth())
    setNote('')
    setError('')
  }

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-4xl max-h-[90vh] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between p-5 border-b border-gray-200">
          <div>
            <h3 className="font-semibold text-gray-800">時間単価の設定</h3>
            <p className="text-xs text-gray-500 mt-0.5">
              プロジェクトの人件費（作業時間 × 時間単価）の計算に使います。給与に近い情報のため、経理・人事だけが見られます。
            </p>
          </div>
          <button onClick={onClose} aria-label="閉じる" className="p-1 text-gray-400 hover:bg-gray-100 rounded">
            <X size={18} />
          </button>
        </div>

        <div className="flex-1 overflow-auto p-5 space-y-4">
          {missingCount > 0 && (
            <p className="flex items-center gap-2 text-sm text-orange-900 bg-orange-50 border border-orange-200 rounded-lg px-3 py-2">
              <AlertTriangle size={16} className="flex-shrink-0" />
              単価が未設定の社員が {missingCount} 人います（この人たちの作業は人件費 0 円で集計されます）。
            </p>
          )}

          {/* ── 選択した社員の単価登録フォームと履歴 ── */}
          {target && (
            <div className="border border-blue-200 bg-blue-50 rounded-lg p-4">
              <p className="text-sm font-medium text-gray-800 mb-3">
                [{target.employee_number}] {target.full_name} の単価を登録
              </p>
              <div className="flex flex-wrap items-end gap-3">
                <label className="text-xs text-gray-700">
                  <span className="block mb-1">時間単価（円）</span>
                  <input type="number" min={0} step={100} value={rate} onChange={(e) => setRate(e.target.value)}
                         className="w-32 px-2 py-1.5 border border-gray-300 rounded-lg text-sm bg-white" />
                </label>
                <label className="text-xs text-gray-700">
                  <span className="block mb-1">適用開始日</span>
                  <input type="date" value={validFrom} onChange={(e) => setValidFrom(e.target.value)}
                         className="px-2 py-1.5 border border-gray-300 rounded-lg text-sm bg-white" />
                </label>
                <label className="text-xs text-gray-700 flex-1 min-w-[160px]">
                  <span className="block mb-1">備考（任意）</span>
                  <input type="text" value={note} onChange={(e) => setNote(e.target.value)} maxLength={200}
                         placeholder="例: 2026 年度の昇給を反映"
                         className="w-full px-2 py-1.5 border border-gray-300 rounded-lg text-sm bg-white" />
                </label>
                <button
                  onClick={() => createMut.mutate()}
                  disabled={!rate || !validFrom || createMut.isPending}
                  data-help="入力した単価を、適用開始日以降の作業に使う単価として登録します。それより前の作業の人件費は変わりません。"
                  className="px-4 py-1.5 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 rounded-lg"
                >
                  登録
                </button>
                <button onClick={() => setTargetId(null)} className="px-3 py-1.5 text-sm text-gray-600 hover:bg-white rounded-lg">
                  閉じる
                </button>
              </div>
              {error && <p className="mt-2 text-sm text-red-600">{error}</p>}

              {history.length > 0 && (
                <table className="mt-4 text-xs w-full bg-white rounded-lg overflow-hidden">
                  <thead>
                    <tr className="text-gray-500 border-b">
                      <th className="text-left px-3 py-1.5 font-medium">適用開始日</th>
                      <th className="text-right px-3 py-1.5 font-medium">時間単価</th>
                      <th className="text-left px-3 py-1.5 font-medium">備考</th>
                      <th className="px-3 py-1.5" />
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((h) => (
                      <tr key={h.id} className="border-b border-gray-100">
                        <td className="px-3 py-1.5 text-gray-700">{h.valid_from}</td>
                        <td className="px-3 py-1.5 text-right font-mono">¥{h.hourly_rate.toLocaleString('ja-JP')}</td>
                        <td className="px-3 py-1.5 text-gray-600">{h.note || '—'}</td>
                        <td className="px-3 py-1.5 text-right">
                          <button
                            onClick={() => { if (confirm(`${h.valid_from} からの単価を削除しますか？`)) deleteMut.mutate(h.id) }}
                            aria-label={`${h.valid_from} からの単価を削除`}
                            className="p-1 text-gray-400 hover:text-red-600"
                          >
                            <Trash2 size={13} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {/* ── 全社員の現在の単価 ── */}
          {isLoading ? (
            <p className="text-sm text-gray-400">読み込み中...</p>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-gray-50">
                <tr className="text-gray-500 text-xs">
                  <th className="text-left px-3 py-2 font-medium">社員番号</th>
                  <th className="text-left px-3 py-2 font-medium">氏名</th>
                  <th className="text-left px-3 py-2 font-medium">部署</th>
                  <th className="text-right px-3 py-2 font-medium">等級</th>
                  <th className="text-right px-3 py-2 font-medium">現在の時間単価</th>
                  <th className="text-left px-3 py-2 font-medium">状態</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {current.map((c) => {
                  const badge = SOURCE_BADGE[c.rate_source]
                  return (
                    <tr key={c.employee_id} className={targetId === c.employee_id ? 'bg-blue-50' : ''}>
                      <td className="px-3 py-2 text-gray-500">{c.employee_number}</td>
                      <td className="px-3 py-2 text-gray-800">{c.full_name}</td>
                      <td className="px-3 py-2 text-gray-600">{c.department}</td>
                      <td className="px-3 py-2 text-right text-gray-600">{c.grade}</td>
                      <td className="px-3 py-2 text-right font-mono">
                        {c.rate_source === 'none' ? '—' : `¥${c.hourly_rate.toLocaleString('ja-JP')}`}
                      </td>
                      <td className="px-3 py-2">
                        <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${badge.cls}`}>{badge.label}</span>
                      </td>
                      <td className="px-3 py-2 text-right">
                        <button onClick={() => openEditor(c)} className="text-xs text-blue-600 hover:underline">
                          単価を登録・履歴
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  )
}
